"""
research/pipeline.py —— 搜索结果 → 事件事实的 17 步处理链（任务书 v0.4.1 §07/§08/§09）

每一步都必须留下可追溯状态（成功/跳过/失败 + 原因），任何一步失败都不能把
"文章已导入"当成"获得有效证据"。

步骤编号（对应任务书 §07）：
 01 DISCOVERED        搜索结果已记录（search_results 行）
 02 QUERY_LINKED      与查询记录关联
 03 PAGE_FETCHED      原始页面获取
 04 TEXT_EXTRACTED    正文提取
 05 PUBLISHED_AT      原始发布时间判断（不得用采集时间代替）
 06 PUBLISHER         发布者身份识别
 07 DEDUP_EXACT       精确去重
 08 IDENTITY          原始材料身份识别（DOI/arXiv/转载组）
 09 ANALYZED          L2 基础分析（标题中文化/摘要/标签）
 10 RELEVANCE         事件相关性判断
 11 NEW_INFO          新增信息判断
 12 CLAIMS            事实主张提取
 13 EVIDENCE_LINKED   证据与主张关联
 14 GAP_UPDATED       信息缺口状态更新
 15 TIMELINE          事件时间线更新
 16 SUMMARY           事件摘要更新
 17 ALERT             必要的用户提醒

证据分级（§08）：
 RELATED_MATERIAL / DUPLICATE_EVIDENCE / HISTORICAL_EVIDENCE / NEW_FACT_EVIDENCE /
 INDEPENDENT_CORROBORATION / CONTRADICTING_EVIDENCE / CORRECTION_EVIDENCE /
 INSUFFICIENT_EVIDENCE
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from ..db import raw_connect, session_scope
from ..event_models import EventClaim, EventHistory, EventUpdate
from ..models import Article
from ..research_models import EvidenceDiscovery, SearchResult
from . import budget as budget_mod
from . import ingest, quality
from . import tasks as tasks_mod

EVIDENCE_CLASSES = {
    "RELATED_MATERIAL": "与事件有关但没有提供新的可验证信息",
    "DUPLICATE_EVIDENCE": "已经存在的原始材料或其传播副本",
    "HISTORICAL_EVIDENCE": "新发现的历史材料，可补充已有事实",
    "NEW_FACT_EVIDENCE": "支持具体新增事实",
    "INDEPENDENT_CORROBORATION": "来自独立证据链的佐证",
    "CONTRADICTING_EVIDENCE": "反驳或挑战已有主张",
    "CORRECTION_EVIDENCE": "证明此前信息需要纠正",
    "INSUFFICIENT_EVIDENCE": "证据不足，无法形成可靠判断",
}
# 计入"有效新增证据"的口径（任务书 §08：主题相关/重复/无正文/无新事实都不算）
EFFECTIVE_CLASSES = {"NEW_FACT_EVIDENCE", "INDEPENDENT_CORROBORATION",
                     "CONTRADICTING_EVIDENCE", "CORRECTION_EVIDENCE"}
# 有效但"不是今天发生"的证据
HISTORICAL = "HISTORICAL_EVIDENCE"

ETYPES = ("PRODUCT_RELEASE", "POLICY", "RESEARCH", "BUSINESS", "MARKET", "TECHNOLOGY",
          "GEOPOLITICS", "SOCIAL", "OTHER")


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _sid(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:20]


class Steps:
    """17 步执行记录器（可部分失败，全部留痕）"""

    def __init__(self) -> None:
        self.items: list[dict] = []

    def add(self, step: str, status: str, note: str = "", **extra) -> None:
        self.items.append({"step": step, "status": status,
                           "note": (note or "")[:400], **extra})

    def failed_at(self) -> str | None:
        for it in self.items:
            if it["status"] == "FAILED":
                return it["step"]
        return None

    def ok(self, step: str) -> bool:
        return any(i["step"] == step and i["status"] == "OK" for i in self.items)

    def compact(self) -> str:
        return "; ".join("%s=%s" % (i["step"], i["status"]) for i in self.items)[:300]


# ---------------------------------------------------------------- 05 发布时间
_DATE_PATTERNS = [
    (re.compile(r'"datePublished"\s*:\s*"([0-9T:\-+Z\.]{10,30})"', re.I), "JSONLD"),
    (re.compile(r'property=["\']article:published_time["\']\s+content=["\']'
                r'([0-9T:\-+Z\.]{10,30})', re.I), "PAGE_META"),
    (re.compile(r'name=["\'](?:pubdate|publishdate|dc\.date|date)["\']\s+content=["\']'
                r'([0-9T:\-+Z\.]{10,30})', re.I), "PAGE_META"),
    (re.compile(r"<time[^>]*datetime=[\"']([0-9T:\-+Z\.]{10,30})", re.I), "PAGE_META"),
]


def detect_published_at(html: str | None, text: str | None,
                        feed_iso: str | None = None) -> tuple[datetime | None, str, str]:
    """返回 (发布时间, 来源, 说明)。**绝不**用采集时间代替发布时间。"""
    if feed_iso:
        try:
            return (datetime.fromisoformat(str(feed_iso)[:19].replace("/", "-")),
                    "FEED", "")
        except Exception:  # noqa: BLE001
            pass
    blob = (html or "")[:200000] + "\n" + (text or "")[:5000]
    for pat, kind in _DATE_PATTERNS:
        m = pat.search(blob)
        if m:
            raw = m.group(1)
            try:
                d = datetime.fromisoformat(raw.replace("Z", "+00:00").replace("/", "-"))
                return d.replace(tzinfo=None), kind, ""
            except Exception:  # noqa: BLE001
                continue
    return None, "UNKNOWN", "页面未提供可解析的发布日期（元数据/JSON-LD/feed 均无）"


# ---------------------------------------------------------------- 06 发布者
_ORG_SUFFIX = re.compile(r"(新闻办|办公厅|委员会|管理局|总局|研究院|研究所|大学|集团|公司|"
                         r"Inc\.?|Ltd\.?|LLC|GmbH|Corp\.?|University|Institute|"
                         r"Commission|Agency|Ministry|Department|Council|Foundation)$", re.I)


def detect_publisher(text: str | None, domain: str, title: str | None = None) -> tuple[str | None, str]:
    """发布者身份识别：优先页面里的机构名，其次域名推导。返回 (名称, 方法)"""
    t = (text or "")[:4000]
    m = re.search(r"(?:来源|发布|Source|Published by|Author)\s*[:：]\s*([^\n\r|]{2,60})", t)
    if m:
        cand = m.group(1).strip()
        if 2 <= len(cand) <= 60:
            return cand, "PAGE_TEXT"
    for line in t.split("\n")[:12]:
        line = line.strip()
        if 6 <= len(line) <= 60 and _ORG_SUFFIX.search(line):
            return line, "PAGE_HEADING"
    if domain:
        base = domain.split(".")
        name = base[-2] if len(base) >= 2 else base[0]
        if name.lower() in ("gov", "edu", "org", "com", "ac", "co"):
            name = base[0]
        return name.replace("-", " ").title(), "DOMAIN"
    return None, "UNKNOWN"


# ---------------------------------------------------------------- 判断（AI）
def judge(*, event_summary: dict, article_title: str, article_text: str,
          existing_claims: list[dict], open_gaps: list[dict], published_at: str | None,
          is_primary_domain: bool, task_id: str | None, model: str | None = None) -> dict:
    """一次 AI 调用产出：相关性 + 新增信息 + 证据分级 + 事实主张 + 缺口命中"""
    from ..analysis import prompts
    from ..analysis.client import (AiBudgetExceeded, AiCallError, AiNotConfigured,
                                   chat_json, redact)

    claim_lines = "\n".join("- %s（状态 %s）" % (c.get("text", "")[:160], c.get("status"))
                            for c in existing_claims[:8]) or "（暂无结构化主张）"
    gap_lines = "\n".join("- [%s] %s" % (g.get("gap_type"), g.get("description", "")[:120])
                          for g in open_gaps[:6]) or "（无）"
    user = prompts.EVIDENCE_CLASSIFY_USER.format(
        event_title=event_summary.get("title") or "-",
        event_summary=(event_summary.get("summary") or "")[:400],
        occurred=event_summary.get("occurred_at") or "未知",
        claims=claim_lines, gaps=gap_lines,
        a_title=(article_title or "")[:300],
        a_published=(published_at or "未知（页面未提供）"),
        a_domain="是" if is_primary_domain else "否",
        a_text=(article_text or "")[:1800])

    est = 0.25
    try:
        budget_mod.reserve(task_id, est, "AI", detail="evidence_classify")
    except budget_mod.BudgetExceeded as e:
        return {"ok": False, "error": "BUDGET", "message": str(e)[:200], "credits": 0.0}
    try:
        r = chat_json("evidence_classify", prompts.SYSTEM_EVIDENCE_CLASSIFY, user,
                      model=model, max_tokens=2400, stage=8)
        d = r.get("data") or {}
        credits = float(r.get("credits") or 0.0)
        budget_mod.settle(task_id, est, credits, "AI", ok=True, confirmed=True,
                          detail="evidence_classify")
    except (AiNotConfigured, AiBudgetExceeded) as e:
        budget_mod.settle(task_id, est, 0.0, "AI", ok=False, confirmed=False,
                          detail=("不可用：%s" % redact(str(e))[:120]))
        return {"ok": False, "error": "AI_UNAVAILABLE", "message": redact(str(e))[:200]}
    except (AiCallError, Exception) as e:  # noqa: BLE001
        budget_mod.settle(task_id, est, 0.0, "AI", ok=False, confirmed=False,
                          detail=("调用失败：%s" % redact(str(e))[:120]))
        return {"ok": False, "error": "AI_FAILED", "message": redact(str(e))[:300]}

    relation = str(d.get("relation") or "UNCERTAIN").upper()
    if relation not in ("SAME_EVENT", "RELATED_EVENT", "DIFFERENT", "UNCERTAIN"):
        relation = "UNCERTAIN"
    eclass = str(d.get("evidence_class") or "INSUFFICIENT_EVIDENCE").upper()
    if eclass not in EVIDENCE_CLASSES:
        eclass = "INSUFFICIENT_EVIDENCE"
    facts = []
    raw_facts = d.get("new_facts")
    if not isinstance(raw_facts, list):
        raw_facts = []
    for f in raw_facts[:5]:
        if isinstance(f, dict):
            txt = str(f.get("text") or "").strip()
            quote = str(f.get("quote") or "").strip()
        else:
            txt, quote = str(f).strip(), ""
        if txt:
            facts.append({"text": txt[:300], "quote": quote[:400]})
    def _as_list(v) -> list:
        """模型可能返回字符串/数字/None，统一成 list（防止 'int' object is not iterable）"""
        if isinstance(v, list):
            return v
        if isinstance(v, str):
            return [x.strip() for x in v.replace("；", ",").replace("、", ",").split(",") if x.strip()]
        return []

    try:
        conf = float(d.get("confidence") or 0.0)
    except Exception:  # noqa: BLE001
        conf = 0.0
    return {"ok": True, "relation": relation, "evidence_class": eclass,
            "is_primary_source": bool(d.get("is_primary_source")),
            "is_independent": bool(d.get("is_independent")),
            "new_facts": facts,
            "resolved_gaps": [str(x).upper() for x in _as_list(d.get("resolved_gaps"))][:4],
            "contradicts": [str(x)[:200] for x in _as_list(d.get("contradicts"))][:3],
            "still_missing": [str(x)[:200] for x in _as_list(d.get("still_missing"))][:4],
            "correction": str(d.get("correction") or "")[:300] or None,
            "reason": str(d.get("reason") or "")[:400],
            "confidence": max(0.0, min(1.0, conf)),
            "credits": credits}


# ---------------------------------------------------------------- 主流程
def process_material(*, task_id: str, event_id: str | None, result: dict,
                     router, model: str | None = None,
                     event_summary: dict | None = None,
                     existing_claims: list[dict] | None = None,
                     open_gaps: list[dict] | None = None) -> dict:
    """处理一条 ACCEPT 搜索结果，返回带 17 步状态的报告"""
    st = Steps()
    out: dict = {"ok": False, "steps": st, "article_id": None, "evidence_class": None,
                 "evidence_id": None, "effective": False, "credits": 0.0}
    rid = result.get("result_id")
    url = result.get("url") or ""
    st.add("01_DISCOVERED", "OK", "结果 %s" % rid, result_id=rid, url=url[:200])
    st.add("02_QUERY_LINKED", "OK" if result.get("query_id") else "SKIP",
           result.get("query_id") or "无查询关联（历史数据）")

    # 03/04 抓取 + 正文
    try:
        tasks_mod.checkpoint(task_id, "before_fetch")
    except tasks_mod.TaskStopped as e:
        st.add("03_PAGE_FETCHED", "FAILED", "任务已停止：%s" % e.status)
        out["stopped"] = e.status
        return out
    budget_mod.reserve(task_id, 0.0, "FETCH", detail="fetch_page")
    page = None
    try:
        page = router.fetch_page(url) if hasattr(router, "fetch_page") else None
        if page is None:
            from .providers import fetch_page as _fp
            page = _fp(url)
    except Exception as e:  # noqa: BLE001
        st.add("03_PAGE_FETCHED", "FAILED", "抓取异常：%s" % str(e)[:160])
    finally:
        budget_mod.settle(task_id, 0.0, 0.0, "FETCH", ok=bool(page and page.get("ok")),
                          confirmed=True, detail="fetch_page")
    if not page or not page.get("ok"):
        st.add("03_PAGE_FETCHED", "FAILED",
               "抓取失败：%s" % ((page or {}).get("error") or "无响应")[:150])
        _mark_result(rid, None, "FETCH_FAILED", ((page or {}).get("error") or "")[:280])
        return out
    text = page.get("text") or ""
    html = page.get("html") or ""
    st.add("03_PAGE_FETCHED", "OK", "%d 字符" % len(text))
    if len(text) < 200:
        st.add("04_TEXT_EXTRACTED", "FAILED", "正文不足 200 字符（%d）" % len(text))
        _mark_result(rid, None, "TEXT_TOO_SHORT", "正文不足")
        return out
    st.add("04_TEXT_EXTRACTED", "OK", "%d 字符" % len(text))

    # 05 发布时间
    pub, pub_src, pub_note = detect_published_at(html, text, result.get("published_at"))
    st.add("05_PUBLISHED_AT", "OK" if pub else "SKIP",
           ("%s（%s）" % (pub.date().isoformat() if pub else "未知", pub_src))
           + (("；" + pub_note) if pub_note else ""))

    # 06 发布者
    domain = quality.domain_of(url)
    publisher, pub_method = detect_publisher(text, domain, result.get("title"))
    st.add("06_PUBLISHER", "OK" if publisher else "SKIP",
           "%s（%s）" % (publisher or "未知", pub_method))

    # 07 精确去重
    dup = ingest.existing_article(page.get("final_url") or url)
    if dup:
        st.add("07_DEDUP_EXACT", "DUPLICATE", "已存在文章 #%s" % dup)
        _mark_result(rid, dup, "DUPLICATE", "canonical_url 命中已有文章")
        out.update({"ok": True, "article_id": dup, "duplicate": True,
                    "evidence_class": "DUPLICATE_EVIDENCE"})
        with session_scope() as s:
            s.add(EvidenceDiscovery(
                task_id=task_id, article_id=dup, event_id=event_id,
                discovery_type="DUPLICATE_EVIDENCE", is_independent=False,
                evidence_class="DUPLICATE_EVIDENCE",
                note="与已有文章 canonical_url 相同，不计为新增证据",
                judged_by="RULE", created_at=_now()))
        return out
    st.add("07_DEDUP_EXACT", "OK", "无重复")

    # 08 原始材料身份
    from ..events import source_identity as si
    ident, ikind = si.compute_identity(article_id=0, url=url, title=result.get("title"),
                                       body=text, canonical_url=page.get("final_url"))
    same_group = _identity_in_event(event_id, ident) if event_id else None
    st.add("08_IDENTITY", "OK", "%s" % ident[:60] + ("（事件内已存在同组材料）"
                                                     if same_group else ""))

    # 08b 入库（带完整溯源）
    ins = ingest.ingest_result(
        url=page.get("final_url") or url, title=result.get("title"), text=text,
        publisher=publisher, published_at=(pub.isoformat() if pub else None),
        task_id=task_id, query_id=result.get("query_id"), provider=result.get("provider"),
        reason=("主动研究命中：%s" % (result.get("query") or ""))[:200],
        target_event_id=event_id, gap_id=result.get("gap_id"),
        method="EVENT_SEARCH", source_identity=ident, identity_kind=ikind,
        search_result_id=rid, published_at_source=pub_src,
        published_at_note=pub_note)
    if not ins.get("ok"):
        st.add("08_IDENTITY", "FAILED", "入库失败：%s" % ins.get("error"))
        _mark_result(rid, None, "INGEST_FAILED", str(ins.get("error"))[:200])
        return out
    aid = ins["article_id"]
    out["article_id"] = aid
    _mark_result(rid, aid, "IMPORTED", st.compact())

    # 硬性规则：主题相关但没有正文/没有新增事实 → 不算证据
    if st.failed_at():
        return out

    # 09 L2 基础分析（用现有流水线，不重复实现）
    analyzed = _run_l2(aid)
    st.add("09_ANALYZED", "OK" if analyzed.get("ok") else "SKIP",
           analyzed.get("note", "")[:160])
    out["credits"] += float(analyzed.get("credits") or 0.0)

    # 10-13 相关性/新增信息/事实/证据关联（一次 AI 调用）
    try:
        tasks_mod.checkpoint(task_id, "before_judge")
    except tasks_mod.TaskStopped as e:
        st.add("10_RELEVANCE", "FAILED", "任务已停止：%s" % e.status)
        out["stopped"] = e.status
        return out
    j = judge(event_summary=event_summary or {},
              article_title=result.get("title") or "",
              article_text=text, existing_claims=existing_claims or [],
              open_gaps=open_gaps or [],
              published_at=(pub.isoformat() if pub else None),
              is_primary_domain=quality.is_official(domain),
              task_id=task_id, model=model)
    out["credits"] += float(j.get("credits") or 0.0)
    if not j.get("ok"):
        if j.get("error") == "BUDGET":
            st.add("10_RELEVANCE", "FAILED", "预算不足，停止判断：%s"
                   % (j.get("message") or "")[:120])
            out["stopped"] = "BUDGET"
            return out
        st.add("10_RELEVANCE", "FAILED", "判断不可用：%s" % (j.get("message") or "")[:120])
        st.add("11_NEW_INFO", "FAILED", "未判断")
        _mark_result(rid, aid, "JUDGE_FAILED", (j.get("error") or "")[:200])
        _write_insufficient(event_id, aid, task_id, "判断不可用：%s" %
                            (j.get("message") or "")[:200])
        return out

    relation = j["relation"]
    eclass = j["evidence_class"]
    # 发布时间未知 + 事件发生较早 → 无法确认是"新发生"，降级为历史材料，
    # 避免把旧材料当成今天的新进展（独立审查指出的残余风险）
    if eclass in ("NEW_FACT_EVIDENCE", "INDEPENDENT_CORROBORATION") and pub is None:
        occ = (event_summary or {}).get("occurred_at")
        try:
            from datetime import datetime as _dt
            far = bool(occ) and (datetime.now(timezone.utc).replace(tzinfo=None)
                                 - _dt.fromisoformat(str(occ)[:19])).days > 180
        except Exception:  # noqa: BLE001
            far = False
        if far:
            eclass = "HISTORICAL_EVIDENCE"
            st.add("05_PUBLISHED_AT", "SKIP",
                   "发布时间未知且事件较早（>180 天）→ 按历史材料处理，不计当日进展")
    st.add("10_RELEVANCE", "OK" if relation == "SAME_EVENT" else "SKIP",
           "%s（confidence %.2f）：%s" % (relation, j["confidence"], j["reason"][:120]),
           relation=relation)
    has_new = bool(j["new_facts"]) or eclass in ("NEW_FACT_EVIDENCE",
                                                 "INDEPENDENT_CORROBORATION",
                                                 "CONTRADICTING_EVIDENCE",
                                                 "CORRECTION_EVIDENCE")
    st.add("11_NEW_INFO", "OK" if has_new else "SKIP",
           "%d 条新事实；分级 %s" % (len(j["new_facts"]), eclass))

    # 硬性规则：不是同一事件 → 只入库，不挂事件、不写证据
    if relation != "SAME_EVENT" or not event_id:
        st.add("13_EVIDENCE_LINKED", "SKIP", "非同一事件，材料仅入库")
        if event_id and relation == "RELATED_EVENT":
            with session_scope() as s:
                s.add(EvidenceDiscovery(
                    task_id=task_id, article_id=aid, event_id=event_id,
                    discovery_type="RELATED_MATERIAL", is_independent=False,
                    evidence_class="RELATED_MATERIAL",
                    note="与事件相关但不提供新增可验证信息（未计入有效证据）",
                    judged_by="AI", created_at=_now()))
        out.update({"ok": True, "evidence_class": eclass, "effective": False,
                    "relation": relation})
        return out

    # 13 证据与主张关联（13~17 步各自独立失败：一步出错不能毁掉整条材料）
    claim_ids: list[str] = []
    try:
        claim_ids = _link_claims(event_id, j, aid, eclass)
        st.add("13_EVIDENCE_LINKED", "OK" if claim_ids else "SKIP",
               "关联主张 %d 条" % len(claim_ids))
    except Exception as e:  # noqa: BLE001
        st.add("13_EVIDENCE_LINKED", "FAILED", "主张关联失败：%s" % str(e)[:200])

    try:
        ev_id = _write_evidence(task_id, event_id, aid, j, claim_ids, text, ident, url)
        out["evidence_id"] = ev_id
        # 证据必须同时把文章挂到事件上，否则事件档案里看不到这份材料
        # （v0.4.1 早期版本只写 evidence_discoveries，导致 article_count 不增长）
        try:
            ingest.link_to_event(
                event_id, aid,
                relation=("PRIMARY" if j.get("is_primary_source") else "EVIDENCE"),
                confidence=float(j.get("confidence") or 0.6),
                reason=(j.get("reason") or "")[:280], contribution=eclass,
                is_manual=False)
            out["linked_to_event"] = True
            st.add("13_EVIDENCE_LINKED", "OK",
                   "已关联主张 %d 条并挂入事件" % len(claim_ids))
        except Exception as le:  # noqa: BLE001
            out["linked_to_event"] = False
            st.add("13_EVIDENCE_LINKED", "FAILED", "挂入事件失败：%s" % str(le)[:160])
        out["effective"] = eclass in EFFECTIVE_CLASSES
        out["evidence_class"] = eclass
        out["new_facts"] = len(j.get("new_facts") or [])
        out["new_fact_items"] = [f.get("text") or "" for f in (j.get("new_facts") or [])][:5]
    except Exception as e:  # noqa: BLE001
        st.add("13_EVIDENCE_LINKED", "FAILED", "证据写入失败：%s" % str(e)[:200])

    try:
        tl = _write_timeline(event_id, aid, j, pub, eclass)
        st.add("15_TIMELINE", "OK" if tl.get("written") else
               ("FAILED" if "失败" in (tl.get("note") or "") else "SKIP"),
               tl.get("note", "")[:160])
    except Exception as e:  # noqa: BLE001
        st.add("15_TIMELINE", "FAILED", "时间线失败：%s" % str(e)[:200])

    try:
        ug = _update_gaps(event_id, j, aid, open_gaps or [])
        st.add("14_GAP_UPDATED", "OK" if ug.get("resolved") else
               ("FAILED" if ug.get("error") else "SKIP"), ug.get("note", "")[:160])
    except Exception as e:  # noqa: BLE001
        st.add("14_GAP_UPDATED", "FAILED", "缺口更新失败：%s" % str(e)[:200])

    try:
        sm = _refresh_summary(event_id, j)
        st.add("16_SUMMARY", "OK" if sm.get("ok") else "FAILED", sm.get("note", "")[:160])
    except Exception as e:  # noqa: BLE001
        st.add("16_SUMMARY", "FAILED", "摘要刷新失败：%s" % str(e)[:200])

    try:
        al = _maybe_alert(event_id, j, eclass)
        st.add("17_ALERT", "OK" if al.get("ok") else
               ("FAILED" if al.get("error") else "SKIP"), al.get("note", "")[:160])
    except Exception as e:  # noqa: BLE001
        st.add("17_ALERT", "FAILED", "提醒标记失败：%s" % str(e)[:200])


    _mark_result(rid, aid, "DONE", st.compact())
    out["ok"] = True
    return out


# ---------------------------------------------------------------- 辅助写入
def _mark_result(rid: str | None, aid: int | None, status: str, reason: str) -> None:
    if not rid:
        return
    try:
        con = raw_connect()
        try:
            con.execute("UPDATE search_results SET article_id = ?, extraction_status = ?, "
                        "failure_reason = ? WHERE result_id = ?",
                        (aid, status, (reason or "")[:300], rid))
            con.commit()
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        pass


def _identity_in_event(event_id: str, ident: str) -> str | None:
    con = raw_connect()
    try:
        r = con.execute("""SELECT a.article_id FROM event_articles ea
                           JOIN articles a ON a.article_id = ea.article_id
                           WHERE ea.event_id = ? AND a.source_identity = ? LIMIT 1""",
                        (event_id, ident)).fetchone()
        return r[0] if r else None
    finally:
        con.close()


def _run_l2(article_id: int) -> dict:
    """调用现有 L2 分析（不重复实现），失败不影响后续保守判断"""
    try:
        from ..analysis import pipeline as an
        fn = getattr(an, "analyze_article", None) or getattr(an, "run_l2", None)
        if fn is None:
            return {"ok": False, "note": "L2 分析入口未找到（保持原文）"}
        r = fn(article_id, level=2) or {}
        return {"ok": bool(r.get("ok", True)), "credits": r.get("credits") or 0.0,
                "note": "L2 完成：%s" % (r.get("title_zh") or "")[:60]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "note": "L2 跳过：%s" % str(e)[:120]}


def _link_claims(event_id: str, j: dict, article_id: int, eclass: str) -> list[str]:
    """把新事实写成主张，或把证据挂到已有主张上；冲突时保留双方（真实列名：claim_text）"""
    ids: list[str] = []
    con = raw_connect()
    try:
        existing = [dict(r) for r in con.execute(
            "SELECT id, claim_text, status, support_article_ids, contradict_article_ids "
            "FROM event_claims WHERE event_id = ?", (event_id,)).fetchall()]
    finally:
        con.close()
    with session_scope() as s:
        for f in (j.get("new_facts") or []):
            txt = f.get("text") or ""
            if not txt:
                continue
            hit = next((c for c in existing if _similar(c.get("claim_text") or "", txt) >= 0.62),
                       None)
            if hit:
                cur = list(hit.get("support_article_ids") or [])
                if article_id not in cur:
                    cur.append(article_id)
                row = s.get(EventClaim, hit["id"])
                if row is not None:
                    row.support_article_ids = cur
                    row.independent_support_count = len(cur)
                    if len(cur) >= 2 and eclass in ("INDEPENDENT_CORROBORATION",
                                                    "NEW_FACT_EVIDENCE"):
                        row.status = "CORROBORATED"
                    row.updated_at = _now()
                ids.append(str(hit["id"]))
            else:
                status = {"CONTRADICTING_EVIDENCE": "DISPUTED",
                          "CORRECTION_EVIDENCE": "CORRECTED"}.get(eclass, "SOURCE_CLAIM")
                row = EventClaim(event_id=event_id, claim_text=txt[:600],
                                 claim_kind=("DISPUTE" if eclass ==
                                             "CONTRADICTING_EVIDENCE" else "FACT"),
                                 status=status, support_article_ids=[article_id],
                                 contradict_article_ids=[],
                                 independent_support_count=1,
                                 confidence=float(j.get("confidence") or 0.5),
                                 correction_note=(j.get("correction") or None),
                                 created_at=_now(), updated_at=_now())
                s.add(row)
                s.flush()
                ids.append(str(row.id))
        # 冲突：保留双方证据，只追加反驳关系，不覆盖原主张
        for c in (j.get("contradicts") or []):
            hit = next((x for x in existing if _similar(x.get("claim_text") or "", c) >= 0.5),
                       None)
            if hit:
                row = s.get(EventClaim, hit["id"])
                if row is not None:
                    row.status = "DISPUTED"
                    ca = list(row.contradict_article_ids or [])
                    if article_id not in ca:
                        ca.append(article_id)
                    row.contradict_article_ids = ca
                    row.updated_at = _now()
                    ids.append(str(hit["id"]))
    return ids


def _similar(a: str, b: str) -> float:
    ta = set(re.findall(r"[\u4e00-\u9fff]{2}|[A-Za-z]{3,}|\d+", (a or "").lower()))
    tb = set(re.findall(r"[\u4e00-\u9fff]{2}|[A-Za-z]{3,}|\d+", (b or "").lower()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _write_evidence(task_id: str, event_id: str, aid: int, j: dict,
                    claim_ids: list[str], text: str, ident: str, url: str) -> str:
    eid = "ED" + _sid(task_id, str(aid), j.get("evidence_class") or "")
    snippet = ""
    for f in (j.get("new_facts") or []):
        if f.get("quote"):
            snippet = f["quote"]
            break
    if not snippet:
        snippet = (text or "")[:400]
    with session_scope() as s:
        s.add(EvidenceDiscovery(
            task_id=task_id, article_id=aid, event_id=event_id,
            discovery_type=j.get("evidence_class") or "INSUFFICIENT_EVIDENCE",
            is_independent=bool(j.get("is_independent")),
            evidence_class=j.get("evidence_class"),
            claim_id=(claim_ids[0] if claim_ids else None),
            independent_group=ident, snippet=snippet[:2000],
            contribution_note=(j.get("reason") or "")[:580],
            note=(j.get("reason") or "")[:1000], judged_by="AI", created_at=_now()))
    return eid


def _write_insufficient(event_id: str | None, aid: int, task_id: str, note: str) -> None:
    with session_scope() as s:
        s.add(EvidenceDiscovery(task_id=task_id, article_id=aid, event_id=event_id,
                                discovery_type="INSUFFICIENT_EVIDENCE",
                                is_independent=False, evidence_class="INSUFFICIENT_EVIDENCE",
                                note=note[:1000], judged_by="RULE", created_at=_now()))


def _write_timeline(event_id: str, aid: int, j: dict, pub, eclass: str) -> dict:
    """历史证据不得写成今天发生的新事件；返回 {"written": bool} 供步骤状态判断

    注意：`events.cluster.add_update` 是 **keyword-only**，参数名是
    title/content/update_type/occurred_at/precision/reported_at/article_id/
    is_material/is_backfill。v0.4.1 之前这里传了 summary/reason，
    每次必然 TypeError，却被兜底吞掉并记成 OK —— 造成"时间线永远写不进去"。
    """
    if eclass == HISTORICAL:
        return {"written": False, "note": "历史材料，不写入当日时间线"}
    if eclass not in ("NEW_FACT_EVIDENCE", "CORRECTION_EVIDENCE", "CONTRADICTING_EVIDENCE"):
        return {"written": False, "note": "无实质进展，不写时间线"}
    facts = j.get("new_facts") or []
    body = (facts[0].get("text") if facts else "")[:400]
    title = ("纠正：%s" % body[:60]) if eclass == "CORRECTION_EVIDENCE" else body[:80]
    utype = ("CORRECTION" if eclass == "CORRECTION_EVIDENCE" else
             ("DISPUTE" if eclass == "CONTRADICTING_EVIDENCE" else "NEW_EVIDENCE"))
    try:
        from ..events import cluster as ev_cluster
        upd_id = ev_cluster.add_update(
            event_id, title=title or "新增证据", content=body or None,
            update_type=utype, occurred_at=pub, precision=("DAY" if pub else "UNKNOWN"),
            reported_at=_now(), article_id=aid, is_material=True, is_backfill=False,
            confidence=float(j.get("confidence") or 0.5),
            importance=float((j.get("confidence") or 0.5) * 100))
        return {"written": True, "update_id": upd_id, "note": "已写入实质进展（id=%s）" % upd_id}
    except Exception as e:  # noqa: BLE001
        return {"written": False, "note": "时间线写入失败：%s" % str(e)[:180]}


def _update_gaps(event_id: str, j: dict, aid: int, open_gaps: list[dict]) -> dict:
    """只有真的补上了具体缺口才改状态，并记录依据"""
    from . import gaps as gaps_mod

    hit = [g for g in open_gaps if g.get("gap_type") in (j.get("resolved_gaps") or [])]
    if not hit:
        return {"resolved": 0, "note": "无缺口命中"}
    done = 0
    for g in hit:
        detail = ("证据：文章 #%d；解决内容：%s；仍缺：%s" % (
            aid, (j.get("new_facts") or [{}])[0].get("text", "")[:200],
            "、".join(x for x in (j.get("still_missing") or []) if x)[:200] or "无（视为已解决）"))
        r = gaps_mod.mark(g["gap_id"], "RESOLVED",
                          note=detail, article_id=aid,
                          attempt={"task_id": "research", "evidence_class":
                                   j.get("evidence_class")})
        if r.get("ok"):
            done += 1
            try:
                con = raw_connect()
                con.execute("UPDATE research_gaps SET resolution_detail = ?, "
                            "status_reason = ?, evidence_article_ids = ? WHERE gap_id = ?",
                            (detail[:2000], ("AI 判定缺口已由新证据解决（%s）"
                                             % j.get("evidence_class"))[:380],
                             str([aid]), g["gap_id"]))
                con.commit()
                con.close()
            except Exception:  # noqa: BLE001
                pass
    return {"resolved": done, "note": "解决缺口 %d 个" % done}


def _refresh_summary(event_id: str, j: dict) -> dict:
    try:
        from ..events import cluster as ev_cluster
        ev_cluster.recompute_event_stats(event_id)
        return {"ok": True, "note": "事件统计与摘要已刷新"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "note": "摘要刷新失败：%s" % str(e)[:100]}


def _maybe_alert(event_id: str, j: dict, eclass: str) -> dict:
    """只有实质新增才提醒；重复/主题相关不打扰用户"""
    if eclass not in ("NEW_FACT_EVIDENCE", "CORRECTION_EVIDENCE", "CONTRADICTING_EVIDENCE"):
        return {"ok": False, "note": "非实质新增，不提醒"}
    try:
        con = raw_connect()
        try:
            con.execute("UPDATE events SET has_new_evidence = 1, "
                        "last_evidence_at = datetime('now') WHERE event_id = ?", (event_id,))
            con.commit()
            return {"ok": True, "note": "已标记新证据提醒"}
        finally:
            con.close()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:120], "note": "提醒标记失败：%s" % str(e)[:100]}


def stats() -> dict:
    """有效证据统计（口径严格，见 §08）"""
    con = raw_connect()
    try:
        rows = con.execute("SELECT COALESCE(evidence_class, discovery_type) AS c, "
                          "COUNT(*) FROM evidence_discoveries GROUP BY 1").fetchall()
        by_class = {r[0]: r[1] for r in rows}
        eff = sum(by_class.get(c, 0) for c in EFFECTIVE_CLASSES)
        total = sum(by_class.values())
        return {"total_rows": total, "by_class": by_class,
                "effective": eff, "historical": by_class.get(HISTORICAL, 0),
                "related_only": by_class.get("RELATED_MATERIAL", 0),
                "duplicates": by_class.get("DUPLICATE_EVIDENCE", 0),
                "insufficient": by_class.get("INSUFFICIENT_EVIDENCE", 0),
                "independent_effective": con.execute(
                    "SELECT COUNT(*) FROM evidence_discoveries WHERE is_independent=1 AND "
                    "COALESCE(evidence_class, discovery_type) IN (%s)"
                    % ",".join("?" * len(EFFECTIVE_CLASSES)),
                    tuple(EFFECTIVE_CLASSES)).fetchone()[0]}
    finally:
        con.close()
