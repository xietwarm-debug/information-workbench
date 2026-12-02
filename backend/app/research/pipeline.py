"""
research/pipeline.py —— 搜索结果 → 事件事实的 17 步处理链（v0.4.2 §7.1–§7.8）

每一步都必须留下可追溯状态（成功/跳过/失败 + 原因），任何一步失败都不能把
"文章已导入"当成"获得有效证据"。

核心不变量（v0.4.2）：
  1. 原文引文核验 (`quote_verifier.verify_quote`)：未核实引文不得升格为已证实主张，
     绝不退化截取 `text[:400]` 当作 `snippet`，每条已核实主张独立写一条 `EvidenceDiscovery`；
  2. 统一 `final_evidence_class`：在完成引文核验、同源材料组去重 (`same_group`)、>30 天历史材料降级、
     未知发布日期守卫之后统一锁定，写回 `j["evidence_class"]` 与 `j["final_evidence_class"]`；
  3. 信息缺口严格按唯一 `gap_id` 更新：必须具备有效且已核实证据；若 `still_missing` 非空或
     `resolution == "PARTIALLY_RESOLVED"`，状态封顶 `PARTIALLY_RESOLVED`；
  4. 任务检查点 (`before_fetch` / `before_l2` / `before_judge` / `before_write_facts` / `before_summary`)
     原样透传 `TaskStopped`；L2 与 Judge 调用级预算预留/结算闭环；
  5. 时间线 `EventUpdate` 幂等且禁止为无日期 (`UNKNOWN_DATE`) / 历史材料 / 未核实证据创建实质进展。
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import inspect
import json
import re

from sqlalchemy import select

from ..db import raw_connect, session_scope
from ..event_models import EventClaim, EventUpdate
from ..models import Article
from ..material_evidence import classify_material, reviewed_direct_claim
from ..research_models import EvidenceDiscovery, SearchTask
from . import budget as budget_mod
from . import date_extractor, ingest, quality, quote_verifier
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
EFFECTIVE_CLASSES = {
    "NEW_FACT_EVIDENCE",
    "INDEPENDENT_CORROBORATION",
    "CONTRADICTING_EVIDENCE",
    "CORRECTION_EVIDENCE",
}
HISTORICAL = "HISTORICAL_EVIDENCE"

ETYPES = ("PRODUCT_RELEASE", "POLICY", "RESEARCH", "BUSINESS", "MARKET", "TECHNOLOGY",
          "GEOPOLITICS", "SOCIAL", "OTHER")


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _sid(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:20]


def _budget_settle(task_id: str | None, rsv: dict | None, default_reserved: float,
                   actual: float, kind: str, *, provider: str | None = None,
                   ok: bool = True, confirmed: bool = True, detail: str | None = None) -> dict:
    """兼容 budget.settle 是否含 reservation_id 参数的统一结算包装。"""
    if not task_id:
        return {"ok": True}
    reserved_amt = float((rsv or {}).get("reserved", default_reserved) if isinstance(rsv, dict) else default_reserved)
    kwargs: dict = {
        "provider": provider,
        "ok": ok,
        "confirmed": confirmed,
        "detail": detail,
    }
    try:
        sig = inspect.signature(budget_mod.settle)
        if "reservation_id" in sig.parameters and isinstance(rsv, dict) and rsv.get("reservation_id"):
            kwargs["reservation_id"] = rsv.get("reservation_id")
    except Exception:  # noqa: BLE001
        pass
    return budget_mod.settle(task_id, reserved_amt, float(actual or 0.0), kind, **kwargs)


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
def detect_published_at(html: str | None, text: str | None,
                        feed_iso: str | None = None) -> tuple[datetime | None, str, str]:
    """兼容接口：内部委托 `date_extractor.extract_publication_date`，绝不用采集时间代替发布时间。"""
    res = date_extractor.extract_publication_date(
        html=html or "",
        text=text or "",
        hit_published_at=feed_iso,
        hit_date_confidence=("FEED" if feed_iso else None),
    )
    return res["published_at"], res["source"], res["note"]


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


def _normalize_resolved_gaps(raw_val) -> list[dict | str]:
    """保留结构化 `{gap_id, resolution, basis, quote}` 字典，同时兼容单字符串 `gap_id` 返回。"""
    if raw_val is None:
        return []
    if isinstance(raw_val, dict):
        raw_list = [raw_val]
    elif isinstance(raw_val, list):
        raw_list = raw_val
    elif isinstance(raw_val, str):
        raw_list = [x.strip() for x in raw_val.replace("；", ",").replace("、", ",").split(",") if x.strip()]
    else:
        return []

    out: list[dict | str] = []
    for item in raw_list[:8]:
        if isinstance(item, dict):
            gid = str(item.get("gap_id") or item.get("id") or "").strip()
            if not gid:
                continue
            res = str(item.get("resolution") or item.get("status") or "RESOLVED").strip().upper()
            still = item.get("still_missing")
            if isinstance(still, str):
                still_list = [x.strip() for x in still.replace("；", ",").split(",") if x.strip()]
            elif isinstance(still, list):
                still_list = [str(x).strip() for x in still if str(x).strip()]
            else:
                still_list = []
            out.append({
                "gap_id": gid,
                "resolution": res,
                "basis": str(item.get("basis") or item.get("reason") or "").strip()[:300],
                "quote": str(item.get("quote") or "").strip()[:400],
                "still_missing": still_list,
            })
        elif isinstance(item, str):
            s = item.strip()
            if s:
                out.append(s)
    return out


# ---------------------------------------------------------------- 判断（AI）
def judge(*, event_summary: dict, article_title: str, article_text: str,
          existing_claims: list[dict], open_gaps: list[dict], published_at: str | None,
          is_primary_domain: bool, task_id: str | None, model: str | None = None) -> dict:
    """一次 AI 调用产出：相关性 + 新增信息 + 证据分级 + 事实主张 + 按 gap_id 缺口命中"""
    from ..analysis import prompts
    from ..analysis.client import (AiBudgetExceeded, AiCallError, AiNotConfigured,
                                   chat_json, redact)

    claim_lines = "\n".join("- %s（状态 %s）" % (c.get("text", "")[:160], c.get("status"))
                            for c in existing_claims[:8]) or "（暂无结构化主张）"
    gap_lines = "\n".join(
        "- [gap_id=%s | type=%s] %s"
        % (g.get("gap_id") or "", g.get("gap_type") or "", (g.get("description") or "")[:140])
        for g in open_gaps[:8]
    ) or "（无）"
    user = prompts.EVIDENCE_CLASSIFY_USER.format(
        event_title=event_summary.get("title") or "-",
        event_summary=(event_summary.get("summary") or "")[:400],
        occurred=event_summary.get("occurred_at") or "未知",
        claims=claim_lines, gaps=gap_lines,
        a_title=(article_title or "")[:300],
        a_published=(published_at or "未知（页面未提供）"),
        a_domain="是" if is_primary_domain else "否",
        a_text=(article_text or "")[:2400])
    user += (
        "\n\n补充约束（严格执行）：\n"
        "1) `new_facts` 中每项 `quote` 必须是上文正文中的原样连续原文片段（不得编造或改写；找不到原文就不要列为新事实）。\n"
        "2) `resolved_gaps` 必须严格按上方列出的具体 `gap_id` 返回对象数组："
        '[{"gap_id": "GAP...", "resolution": "RESOLVED|PARTIALLY_RESOLVED", '
        '"basis": "解决依据", "quote": "原文逐字片段"}]，禁止返回笼统的缺口类型名；未解决则返回 []。'
    )

    est = 0.25
    rsv: dict = {"reserved": est}
    try:
        rsv = budget_mod.reserve(task_id, est, "AI", provider="evidence_classify",
                                 detail="evidence_classify") or {"reserved": est}
    except budget_mod.BudgetExceeded as e:
        return {"ok": False, "error": "BUDGET", "message": str(e)[:200], "credits": 0.0}
    try:
        r = chat_json("evidence_classify", prompts.SYSTEM_EVIDENCE_CLASSIFY, user,
                      model=model, max_tokens=2400, stage=8)
        d = r.get("data") or {}
        credits = float(r.get("credits") or 0.0)
        _budget_settle(task_id, rsv, est, credits, "AI", provider="evidence_classify",
                       ok=True, confirmed=True, detail="evidence_classify")
    except tasks_mod.TaskStopped:
        raise
    except (AiNotConfigured, AiBudgetExceeded) as e:
        err_c = float(getattr(e, "credits", 0.0) or 0.0)
        _budget_settle(task_id, rsv, est, err_c, "AI", provider="evidence_classify",
                       ok=False, confirmed=bool(err_c > 0),
                       detail=("不可用：%s" % redact(str(e))[:120]))
        return {"ok": False, "error": "AI_UNAVAILABLE",
                "message": redact(str(e))[:200], "credits": err_c}
    except (AiCallError, Exception) as e:  # noqa: BLE001
        err_c = float(getattr(e, "credits", 0.0) or 0.0)
        _budget_settle(task_id, rsv, est, err_c, "AI", provider="evidence_classify",
                       ok=False, confirmed=bool(err_c > 0),
                       detail=("调用失败：%s" % redact(str(e))[:120]))
        return {"ok": False, "error": "AI_FAILED",
                "message": redact(str(e))[:300], "credits": err_c}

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
    for f in raw_facts[:6]:
        if isinstance(f, dict):
            txt = str(f.get("text") or "").strip()
            quote = str(f.get("quote") or "").strip()
        else:
            txt, quote = str(f).strip(), ""
        if txt:
            facts.append({"text": txt[:300], "quote": quote[:500]})

    def _as_list(v) -> list:
        if isinstance(v, list):
            return v
        if isinstance(v, str):
            return [x.strip() for x in v.replace("；", ",").replace("、", ",").split(",") if x.strip()]
        return []

    try:
        conf = float(d.get("confidence") or 0.0)
    except Exception:  # noqa: BLE001
        conf = 0.0

    top_quote = str(d.get("quote") or "").strip()[:500] or None
    return {
        "ok": True,
        "relation": relation,
        "evidence_class": eclass,
        "final_evidence_class": eclass,
        "is_primary_source": False,
        "model_primary_candidate": bool(d.get("is_primary_source")),
        "model_role_candidate": str(d.get("material_role") or d.get("evidence_role") or "")[:64] or None,
        "source_type": (str(d.get("source_type")).strip()[:64] if d.get("source_type") else None),
        "is_independent": bool(d.get("is_independent")),
        "new_facts": facts,
        "quote": top_quote,
        "resolved_gaps": _normalize_resolved_gaps(d.get("resolved_gaps")),
        "contradicts": [str(x)[:200] for x in _as_list(d.get("contradicts"))][:3],
        "still_missing": [str(x)[:200] for x in _as_list(d.get("still_missing"))][:4],
        "correction": str(d.get("correction") or "")[:300] or None,
        "reason": str(d.get("reason") or "")[:400],
        "confidence": max(0.0, min(1.0, conf)),
        "credits": credits,
    }


def _verify_judgement_quotes(j: dict, article_text: str, article_lang: str | None = None) -> dict:
    """对 `j["new_facts"]`、顶层 `quote` 以及 `resolved_gaps` 中的引文逐项执行原文核验。"""
    verified_facts: list[dict] = []
    unverified_facts: list[dict] = []

    for f in (j.get("new_facts") or []):
        vq = quote_verifier.verify_quote(
            f.get("quote"), f.get("text"), article_text, article_lang=article_lang,
        )
        f["verification"] = vq
        f["quote_verified"] = bool(vq["quote_verified"])
        f["quote_match_kind"] = vq["quote_match_kind"]
        f["verified_snippet"] = vq["snippet"]
        f["raw_quote"] = vq["raw_quote"]
        f["char_start"] = vq["char_start"]
        f["char_end"] = vq["char_end"]
        if vq["quote_verified"]:
            verified_facts.append(f)
        else:
            unverified_facts.append(f)

    top_vq = None
    if j.get("quote"):
        top_vq = quote_verifier.verify_quote(
            j.get("quote"), j.get("correction") or j.get("reason"),
            article_text, article_lang=article_lang,
        )

    gap_vq = None
    for rg in (j.get("resolved_gaps") or []):
        if isinstance(rg, dict) and rg.get("quote"):
            gv = quote_verifier.verify_quote(
                rg.get("quote"), rg.get("basis"), article_text, article_lang=article_lang,
            )
            rg["_verification"] = gv
            if gv["quote_verified"] and gap_vq is None:
                gap_vq = gv

    best_fallback_vq = (
        (verified_facts[0]["verification"] if verified_facts else None)
        or (top_vq if (top_vq and top_vq["quote_verified"]) else None)
        or gap_vq
    )
    any_verified = best_fallback_vq is not None

    # 若全部未核验通过，保留第一条原始未核验信息用于审计落库（snippet 必为 None）
    audit_unverified = (
        (unverified_facts[0]["verification"] if unverified_facts else None)
        or top_vq
        or quote_verifier.verify_quote(None, None, article_text, article_lang=article_lang)
    )

    j["quote_verified"] = any_verified
    j["_verified_facts"] = verified_facts
    j["_unverified_facts"] = unverified_facts
    j["_primary_vq"] = best_fallback_vq if any_verified else audit_unverified
    return j


def _has_genuinely_new_delta(same_group_aid: int | str | None, verified_facts: list[dict],
                             existing_claims: list[dict]) -> bool:
    """检查同源组内的新文章是否包含旧同源文章与既有主张均未覆盖的真实已核实增量事实。"""
    if not verified_facts:
        return False
    prev_body = ""
    if same_group_aid:
        try:
            with session_scope() as s:
                prev_art = s.get(Article, int(same_group_aid))
                if prev_art is not None:
                    prev_body = prev_art.clean_content or ""
        except Exception:  # noqa: BLE001
            prev_body = ""

    for f in verified_facts:
        txt = f.get("text") or ""
        if any(_similar(c.get("text") or c.get("claim_text") or "", txt) >= 0.55 for c in existing_claims):
            continue
        # 若该引文在同源旧文章中也能直接核验命中，则说明同源旧文早已包含此信息，无新增增量
        if prev_body:
            vq_prev = quote_verifier.verify_quote(f.get("verified_snippet") or f.get("quote"), txt, prev_body)
            if vq_prev["quote_verified"]:
                continue
        return True
    return False


def _compute_final_evidence_class(
    *,
    j: dict,
    same_group: int | str | None,
    pub: datetime | None,
    event_summary: dict | None,
    existing_claims: list[dict],
    now: datetime | None = None,
) -> tuple[str, list[str]]:
    """统一裁决 `final_evidence_class`：
      (a) 原文引文核验
      (b) 同源材料身份 (`same_group`) 去重检查
      (c) 发布时间早于当前 >30 天的历史证据检查
      (d) 未知发布时间 (`UNKNOWN_DATE`) 守卫
    """
    ref_now = now or _now()
    final_cls = str(j.get("evidence_class") or "INSUFFICIENT_EVIDENCE").upper()
    if final_cls not in EVIDENCE_CLASSES:
        final_cls = "INSUFFICIENT_EVIDENCE"
    notes: list[str] = []

    # (a) Quote verification check
    if final_cls in EFFECTIVE_CLASSES and not j.get("quote_verified"):
        had_raw_attempt = bool(j.get("new_facts") or j.get("quote"))
        downgraded = "INSUFFICIENT_EVIDENCE" if had_raw_attempt else "RELATED_MATERIAL"
        notes.append(f"AI 引文未通过原文核验，由 {final_cls} 降级为 {downgraded}")
        final_cls = downgraded

    # (b) same_group source-identity check
    if same_group:
        j["is_independent"] = False
        if final_cls == "INDEPENDENT_CORROBORATION":
            notes.append(f"与事件内已有文章 #{same_group} 属同一原始材料组，降级为 DUPLICATE_EVIDENCE")
            final_cls = "DUPLICATE_EVIDENCE"
        elif final_cls == "NEW_FACT_EVIDENCE":
            if not _has_genuinely_new_delta(same_group, j.get("_verified_facts") or [], existing_claims):
                notes.append(f"与事件内已有文章 #{same_group} 同源且无新增核实增量，降级为 DUPLICATE_EVIDENCE")
                final_cls = "DUPLICATE_EVIDENCE"

    # (c) >30-day HISTORICAL_EVIDENCE check
    if pub is not None and (ref_now - pub).days > 30 and final_cls in EFFECTIVE_CLASSES:
        notes.append(f"文章发布于 {(ref_now - pub).days} 天前（>30 天），统一归为 HISTORICAL_EVIDENCE")
        final_cls = HISTORICAL

    # (d) Unknown-date guard
    if pub is None and final_cls in ("NEW_FACT_EVIDENCE", "INDEPENDENT_CORROBORATION"):
        occ = (event_summary or {}).get("occurred_at")
        far = False
        if occ:
            try:
                occ_dt = datetime.fromisoformat(str(occ).replace("Z", "+00:00")[:19])
                far = (ref_now - occ_dt).days > 30
            except Exception:  # noqa: BLE001
                far = False
        if far:
            notes.append("发布时间未知且事件发生较早，按 HISTORICAL_EVIDENCE 处理")
            final_cls = HISTORICAL

    j["evidence_class"] = final_cls
    j["final_evidence_class"] = final_cls
    if notes:
        base_note = (j.get("reason") or "").strip()
        j["contribution_note"] = (("；".join(notes) + ("｜原由：" + base_note if base_note else ""))[:580])
    else:
        j["contribution_note"] = (j.get("reason") or "")[:580]
    return final_cls, notes


# ---------------------------------------------------------------- 主流程
def process_material(*, task_id: str | None, event_id: str | None, result: dict,
                     router=None, model: str | None = None,
                     event_summary: dict | None = None,
                     existing_claims: list[dict] | None = None,
                     open_gaps: list[dict] | None = None) -> dict:
    """处理一条 ACCEPT 搜索结果，返回带 17 步状态、统一 final_evidence_class 与部分失败留痕的报告。"""
    st = Steps()
    failed_steps: list[str] = []
    out: dict = {
        "ok": False, "steps": st, "article_id": None,
        "evidence_class": None, "final_evidence_class": None,
        "evidence_id": None, "evidence_ids": [],
        "effective": False, "credits": 0.0,
        "partial_failure": False, "failed_steps": failed_steps,
    }
    rid = result.get("result_id")
    url = result.get("url") or ""
    st.add("01_DISCOVERED", "OK", "结果 %s" % rid, result_id=rid, url=url[:200])
    st.add("02_QUERY_LINKED", "OK" if result.get("query_id") else "SKIP",
           result.get("query_id") or "无查询关联（历史数据）")

    # 03/04 抓取 + 正文（TaskStopped 原样透传！）
    if task_id:
        tasks_mod.checkpoint(task_id, "before_fetch")

    fetch_rsv = budget_mod.reserve(task_id, 0.0, "FETCH", detail="fetch_page") if task_id else {"reserved": 0.0}
    page = None
    try:
        page = router.fetch_page(url) if (router is not None and hasattr(router, "fetch_page")) else None
        if page is None:
            from .providers import fetch_page as _fp
            page = _fp(url)
    except tasks_mod.TaskStopped:
        raise
    except Exception as e:  # noqa: BLE001
        st.add("03_PAGE_FETCHED", "FAILED", "抓取异常：%s" % str(e)[:160])
    finally:
        if task_id:
            _budget_settle(task_id, fetch_rsv, 0.0, 0.0, "FETCH",
                           ok=bool(page and page.get("ok")), confirmed=True, detail="fetch_page")
    if not page or not page.get("ok"):
        st.add("03_PAGE_FETCHED", "FAILED",
               "抓取失败：%s" % ((page or {}).get("error") or "无响应")[:150])
        _mark_result(rid, None, "FETCH_FAILED", ((page or {}).get("error") or "")[:280])
        return out
    text = page.get("text") or ""
    html = page.get("html") or ""
    final_url = page.get("final_url") or url
    st.add("03_PAGE_FETCHED", "OK", "%d 字符" % len(text))
    if len(text) < 200:
        st.add("04_TEXT_EXTRACTED", "FAILED", "正文不足 200 字符（%d）" % len(text))
        _mark_result(rid, None, "TEXT_TOO_SHORT", "正文不足")
        return out
    st.add("04_TEXT_EXTRACTED", "OK", "%d 字符" % len(text))

    # 05 发布时间（8 级优先级抽取器）
    dt_info = date_extractor.extract_publication_date(
        html=html,
        url=final_url,
        text=text,
        hit_published_at=result.get("published_at"),
        hit_date_confidence=result.get("date_confidence"),
        hit_extra=result.get("extra"),
        http_last_modified=page.get("last_modified"),
    )
    pub = dt_info["published_at"]
    pub_src = dt_info["source"]
    pub_prec = dt_info["precision"]
    pub_note = dt_info["note"]
    upd_at = dt_info["updated_at"]
    st.add("05_PUBLISHED_AT", "OK" if pub else "SKIP",
           ("%s（%s/%s）" % (pub.date().isoformat() if pub else "未知", pub_src, pub_prec))
           + (("；" + pub_note) if pub_note else ""))

    # 06 发布者
    domain = quality.domain_of(final_url)
    publisher, pub_method = detect_publisher(text, domain, result.get("title"))
    st.add("06_PUBLISHER", "OK" if publisher else "SKIP",
           "%s（%s）" % (publisher or "未知", pub_method))

    # 07 精确去重
    dup = ingest.existing_article(final_url)
    if dup:
        st.add("07_DEDUP_EXACT", "DUPLICATE", "已存在文章 #%s" % dup)
        _mark_result(rid, dup, "DUPLICATE", "canonical_url 命中已有文章")
        out.update({
            "ok": True, "article_id": dup, "duplicate": True,
            "evidence_class": "DUPLICATE_EVIDENCE",
            "final_evidence_class": "DUPLICATE_EVIDENCE",
        })
        with session_scope() as s:
            s.add(EvidenceDiscovery(
                task_id=task_id, gap_id=result.get("gap_id"),
                article_id=dup, event_id=event_id,
                discovery_type="DUPLICATE_EVIDENCE", is_independent=False,
                evidence_class="DUPLICATE_EVIDENCE",
                final_evidence_class="DUPLICATE_EVIDENCE",
                snippet=None, raw_quote=None,
                quote_match_kind="UNVERIFIED", quote_verified=False,
                contribution_note="与已有文章 canonical_url 相同，不计为新增证据",
                note="与已有文章 canonical_url 相同，不计为新增证据",
                judged_by="RULE", created_at=_now()))
        return out
    st.add("07_DEDUP_EXACT", "OK", "无重复")

    # 08 原始材料身份
    from ..events import source_identity as si
    ident, ikind = si.compute_identity(
        article_id=0, url=url, title=result.get("title"),
        body=text, canonical_url=final_url,
    )
    same_group = _identity_in_event(event_id, ident) if event_id else None
    st.add("08_IDENTITY", "OK", "%s" % ident[:60] + ("（事件内已存在同组材料 #%s）" % same_group
                                                     if same_group else ""))

    # 08b 入库（带完整溯源 + 真实时间状态）
    ins = ingest.ingest_result(
        url=final_url, title=result.get("title"), text=text,
        publisher=publisher, published_at=pub, updated_at=upd_at,
        task_id=task_id, query_id=result.get("query_id"), provider=result.get("provider"),
        reason=("主动研究命中：%s" % (result.get("query") or ""))[:200],
        target_event_id=event_id, gap_id=result.get("gap_id"),
        method="EVENT_SEARCH", source_identity=ident, identity_kind=ikind,
        search_result_id=rid, published_at_source=pub_src,
        published_precision=pub_prec, published_at_note=pub_note,
    )
    if not ins.get("ok"):
        st.add("08_IDENTITY", "FAILED", "入库失败：%s" % ins.get("error"))
        _mark_result(rid, None, "INGEST_FAILED", str(ins.get("error"))[:200])
        return out
    aid = ins["article_id"]
    art_lang = ins.get("language")
    out["article_id"] = aid
    _mark_result(rid, aid, "IMPORTED", st.compact())

    if st.failed_at():
        return out

    # 09 L2 基础分析（含检查点与调用级预算控制）
    if task_id:
        tasks_mod.checkpoint(task_id, "before_l2")
    analyzed = _run_l2(aid, task_id=task_id)
    out["credits"] += float(analyzed.get("credits") or 0.0)
    if analyzed.get("error") == "BUDGET":
        st.add("09_ANALYZED", "FAILED", analyzed.get("note", "")[:160])
        out["stopped"] = "BUDGET"
        return out
    st.add("09_ANALYZED", "OK" if analyzed.get("ok") else "SKIP",
           analyzed.get("note", "")[:160])

    # 10-13 相关性/新增信息/事实/证据关联（含检查点）
    if task_id:
        tasks_mod.checkpoint(task_id, "before_judge")
    j = judge(
        event_summary=event_summary or {},
        article_title=result.get("title") or "",
        article_text=text,
        existing_claims=existing_claims or [],
        open_gaps=open_gaps or [],
        published_at=(pub.isoformat() if pub else None),
        is_primary_domain=quality.is_official(domain),
        task_id=task_id,
        model=model,
    )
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
                            (j.get("message") or "")[:200], gap_id=result.get("gap_id"))
        return out

    relation = j["relation"]
    if relation != "SAME_EVENT" or not event_id:
        non_same_cls = "RELATED_MATERIAL" if relation == "RELATED_EVENT" else "INSUFFICIENT_EVIDENCE"
        j["evidence_class"] = non_same_cls
        j["final_evidence_class"] = non_same_cls
        st.add("10_RELEVANCE", "SKIP",
               "%s（confidence %.2f）：%s" % (relation, j["confidence"], j["reason"][:120]),
               relation=relation)
        st.add("11_NEW_INFO", "SKIP", "非同一事件；分级 %s" % non_same_cls)
        st.add("13_EVIDENCE_LINKED", "SKIP", "非同一事件，材料仅入库")
        if event_id and relation == "RELATED_EVENT":
            with session_scope() as s:
                s.add(EvidenceDiscovery(
                    task_id=task_id, gap_id=result.get("gap_id"),
                    article_id=aid, event_id=event_id,
                    discovery_type="RELATED_MATERIAL", is_independent=False,
                    evidence_class="RELATED_MATERIAL",
                    final_evidence_class="RELATED_MATERIAL",
                    snippet=None, raw_quote=None,
                    quote_match_kind="UNVERIFIED", quote_verified=False,
                    independent_group=ident, independence_group=ident,
                    contribution_note="与事件相关但不提供新增可验证信息（未计入有效证据）",
                    note="与事件相关但不提供新增可验证信息（未计入有效证据）",
                    judged_by="AI", created_at=_now()))
        _mark_result(rid, aid, "DONE", st.compact())
        out.update({
            "ok": True, "evidence_class": non_same_cls,
            "final_evidence_class": non_same_cls,
            "effective": False, "relation": relation,
        })
        return out

    # 执行原文引文核验 + 统一裁决 final_evidence_class + Phase D 材料角色门禁
    _verify_judgement_quotes(j, text, article_lang=art_lang)
    final_eclass, downgrade_notes = _compute_final_evidence_class(
        j=j, same_group=same_group, pub=pub,
        event_summary=event_summary, existing_claims=existing_claims or [],
    )
    from ..material_evidence import evaluate_research_primary_gate, record_model_role_candidate
    with session_scope() as s:
        art_obj = s.get(Article, aid)
        primary_gate = evaluate_research_primary_gate(
            art_obj,
            j,
            quote_verified=bool(j.get("quote_verified")),
            quotes=[f.get("quote") for f in (j.get("_verified_facts") or []) if isinstance(f, dict) and f.get("quote")],
        )
        from ..events import source_identity as si
        identity = si.independence_of_article(art_obj, lookup=si._load_registry(s))
        j["is_independent"] = not same_group and identity.independent and not identity.uncertain
        if final_eclass == "INDEPENDENT_CORROBORATION" and not j["is_independent"]:
            downgrade_notes.append("缺少可核验的独立机构身份，保留关联材料待复核")
            final_eclass = "RELATED_MATERIAL"
            j["evidence_class"] = j["final_evidence_class"] = final_eclass
        if art_obj is not None and (j.get("is_primary_source") is not None or j.get("source_type") is not None):
            art_obj.source_metadata = record_model_role_candidate(
                art_obj.source_metadata if isinstance(art_obj.source_metadata, dict) else {},
                suggested_primary=primary_gate["model_primary_candidate"],
                suggested_role=j.get("model_role_candidate"),
                suggested_source_type=j.get("source_type"),
                source="research_evidence_classify",
                reason=primary_gate["gate_reason"],
            )
    j["model_primary_candidate"] = primary_gate["model_primary_candidate"]
    j["is_primary_source"] = primary_gate["effective_is_primary_source"]
    j["primary_gate"] = primary_gate
    out["primary_gate"] = primary_gate
    if primary_gate["model_primary_candidate"] and not primary_gate["effective_is_primary_source"]:
        downgrade_notes.append(primary_gate["gate_reason"])
    if downgrade_notes:
        st.add("12_CLAIMS", "SKIP" if not j.get("quote_verified") else "OK",
               "；".join(downgrade_notes)[:200])

    st.add("10_RELEVANCE", "OK",
           "%s（confidence %.2f）：%s" % (relation, j["confidence"], j["reason"][:120]),
           relation=relation)
    verified_facts = j.get("_verified_facts") or []
    has_new = bool(verified_facts) and final_eclass in EFFECTIVE_CLASSES
    st.add("11_NEW_INFO", "OK" if has_new else "SKIP",
           "已在原文找到引文 %d/%d 条；最终分级 %s"
           % (len(verified_facts), len(j.get("new_facts") or []), final_eclass))

    # 检查点：写事实与证据前
    if task_id:
        tasks_mod.checkpoint(task_id, "before_write_facts")

    critical_failed = False
    claim_links: list[dict] = []
    claim_ids: list[str] = []
    try:
        claim_links = _link_claims_detailed(event_id, j, aid, final_eclass)
        claim_ids = [c["claim_id"] for c in claim_links]
        st.add("12_CLAIMS", "OK" if claim_ids else "SKIP",
               "关联/写入主张 %d 条" % len(claim_ids))
    except tasks_mod.TaskStopped:
        raise
    except Exception as e:  # noqa: BLE001
        critical_failed = True
        failed_steps.append("12_CLAIMS")
        st.add("12_CLAIMS", "FAILED", "主张写入失败（已回滚）：%s" % str(e)[:200])

    try:
        ev_ids = _write_evidence_rows(
            task_id=task_id, event_id=event_id, aid=aid, j=j,
            claim_links=claim_links, ident=ident, gap_id=result.get("gap_id"),
        )
        out["evidence_ids"] = ev_ids
        out["evidence_id"] = ev_ids[0] if ev_ids else None
    except tasks_mod.TaskStopped:
        raise
    except Exception as e:  # noqa: BLE001
        critical_failed = True
        failed_steps.append("13_EVIDENCE_WRITE")
        st.add("13_EVIDENCE_LINKED", "FAILED", "证据写入失败（已回滚）：%s" % str(e)[:200])

    try:
        rel_type = (
            "ECHO" if final_eclass == "DUPLICATE_EVIDENCE"
            else ("BACKGROUND" if final_eclass in (HISTORICAL, "RELATED_MATERIAL")
                  else ("PRIMARY" if j.get("is_primary_source") else "EVIDENCE"))
        )
        contrib_type = "DUPLICATE" if final_eclass == "DUPLICATE_EVIDENCE" else final_eclass
        ingest.link_to_event(
            event_id, aid,
            relation=rel_type,
            confidence=float(j.get("confidence") or 0.6),
            reason=(j.get("contribution_note") or j.get("reason") or "")[:280],
            contribution=contrib_type,
            is_manual=False,
        )
        out["linked_to_event"] = True
        if not critical_failed:
            st.add("13_EVIDENCE_LINKED", "OK",
                   "已写入证据 %d 条并挂入事件（%s）" % (len(out["evidence_ids"]), final_eclass))
    except tasks_mod.TaskStopped:
        raise
    except Exception as le:  # noqa: BLE001
        critical_failed = True
        out["linked_to_event"] = False
        failed_steps.append("13_EVENT_LINK")
        st.add("13_EVIDENCE_LINKED", "FAILED", "挂入事件失败（已回滚）：%s" % str(le)[:160])

    out["effective"] = (not critical_failed) and (final_eclass in EFFECTIVE_CLASSES) and bool(j.get("quote_verified"))
    out["evidence_class"] = final_eclass
    out["final_evidence_class"] = final_eclass
    out["new_facts"] = len(verified_facts)
    out["new_fact_items"] = [f.get("text") or "" for f in verified_facts][:5]

    # 14 缺口更新（仅在关键事实写入未失败时推进）
    if not critical_failed:
        try:
            ug = _update_gaps(event_id, j, aid, open_gaps or [], task_id=task_id)
            st.add("14_GAP_UPDATED", "OK" if ug.get("updated") else
                   ("FAILED" if ug.get("error") else "SKIP"), ug.get("note", "")[:160])
            if ug.get("error"):
                failed_steps.append("14_GAP_UPDATED")
        except tasks_mod.TaskStopped:
            raise
        except Exception as e:  # noqa: BLE001
            failed_steps.append("14_GAP_UPDATED")
            st.add("14_GAP_UPDATED", "FAILED", "缺口更新失败：%s" % str(e)[:200])
    else:
        st.add("14_GAP_UPDATED", "SKIP", "前置证据写入失败，跳过缺口更新")

    # 15 时间线更新
    if not critical_failed:
        try:
            tl = _write_timeline(event_id, aid, j, pub, final_eclass)
            tl_failed = bool(tl.get("error")) or ("失败" in (tl.get("note") or ""))
            st.add("15_TIMELINE", "OK" if tl.get("written") else ("FAILED" if tl_failed else "SKIP"),
                   tl.get("note", "")[:160])
            if tl_failed:
                failed_steps.append("15_TIMELINE")
        except tasks_mod.TaskStopped:
            raise
        except Exception as e:  # noqa: BLE001
            failed_steps.append("15_TIMELINE")
            st.add("15_TIMELINE", "FAILED", "时间线失败：%s" % str(e)[:200])
    else:
        st.add("15_TIMELINE", "SKIP", "前置证据写入失败，跳过时间线更新")

    # 16 摘要与事件统计刷新（检查点：before_summary）
    if task_id:
        tasks_mod.checkpoint(task_id, "before_summary")
    try:
        sm = _refresh_summary(event_id, j)
        st.add("16_SUMMARY", "OK" if sm.get("ok") else "FAILED", sm.get("note", "")[:160])
        if not sm.get("ok"):
            failed_steps.append("16_SUMMARY")
    except tasks_mod.TaskStopped:
        raise
    except Exception as e:  # noqa: BLE001
        failed_steps.append("16_SUMMARY")
        st.add("16_SUMMARY", "FAILED", "摘要刷新失败：%s" % str(e)[:200])

    # 17 用户提醒（仅实质、已核实、有明确日期的新增证据才提醒）
    try:
        al = (_maybe_alert(event_id, j, final_eclass, pub=pub) if not critical_failed
              and st.ok("15_TIMELINE") else {"ok": False, "note": "没有新核实的实质进展"})
        st.add("17_ALERT", "OK" if al.get("ok") else
               ("FAILED" if al.get("error") else "SKIP"), al.get("note", "")[:160])
        if al.get("error"):
            failed_steps.append("17_ALERT")
    except tasks_mod.TaskStopped:
        raise
    except Exception as e:  # noqa: BLE001
        failed_steps.append("17_ALERT")
        st.add("17_ALERT", "FAILED", "提醒标记失败：%s" % str(e)[:200])

    if failed_steps:
        out["partial_failure"] = True
        out["failed_steps"] = list(failed_steps)
        _record_partial_failure(task_id, aid, failed_steps, critical=critical_failed)

    if critical_failed:
        _mark_result(rid, aid, "PARTIAL_ERROR", st.compact())
        out["ok"] = False
    else:
        _mark_result(rid, aid, "PARTIAL_ERROR" if failed_steps else "DONE", st.compact())
        out["ok"] = True
    return out


# 任务书 v0.4.2 兼容包装（动态转发以兼容对 process_material 的 monkeypatch）
def process_hit(**kwargs) -> dict:
    return process_material(**kwargs)


# ---------------------------------------------------------------- 辅助写入
def _record_partial_failure(task_id: str | None, aid: int | None,
                            failed_steps: list[str], *, critical: bool) -> None:
    try:
        with session_scope() as s:
            if aid:
                art = s.get(Article, aid)
                if art is not None:
                    art.acquisition_pipeline_state = "PARTIAL_ERROR" if critical else "DONE_WITH_WARNINGS"
                    art.pipeline_state_note = ("失败步骤：%s" % ",".join(failed_steps))[:300]
            if task_id:
                t = s.execute(select(SearchTask).where(SearchTask.task_id == task_id)).scalars().first()
                if t is not None:
                    t.partial_failure = True
                    prev = list(t.failed_steps) if isinstance(t.failed_steps, list) else []
                    for step in failed_steps:
                        if step not in prev:
                            prev.append(step)
                    t.failed_steps = prev
    except Exception:  # noqa: BLE001
        pass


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


def _identity_in_event(event_id: str, ident: str) -> int | None:
    if not event_id or not ident:
        return None
    con = raw_connect()
    try:
        r = con.execute("""SELECT a.article_id FROM event_articles ea
                           JOIN articles a ON a.article_id = ea.article_id
                           WHERE ea.event_id = ? AND a.source_identity = ? LIMIT 1""",
                        (event_id, ident)).fetchone()
        return r[0] if r else None
    finally:
        con.close()


def _run_l2(article_id: int, task_id: str | None = None) -> dict:
    """调用现有 L2 分析，当传入 `task_id` 时严格执行调用级预算预留与结算。"""
    try:
        from ..analysis import pipeline as an
        fn = getattr(an, "analyze_article", None) or getattr(an, "run_l2", None)
        if fn is None:
            return {"ok": False, "credits": 0.0, "note": "L2 分析入口未找到（保持原文）"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "credits": 0.0, "note": "L2 跳过：%s" % str(e)[:120]}

    rsv: dict = {"reserved": 0.35}
    reserved_ok = False
    if task_id:
        try:
            rsv = budget_mod.reserve(
                task_id, 0.35, "AI", provider="l2_analysis", detail=f"article={article_id}",
            ) or {"reserved": 0.35}
            reserved_ok = True
        except budget_mod.BudgetExceeded as e:
            return {"ok": False, "error": "BUDGET", "credits": 0.0,
                    "note": "L2 预算不足：%s" % str(e)[:120]}

    res: dict = {"ok": False, "credits": 0.0}
    try:
        res = fn(article_id, level=2) or {}
        return {
            "ok": bool(res.get("ok", True)),
            "credits": float(res.get("credits") or 0.0),
            "note": "L2 完成：%s" % (res.get("title_zh") or "")[:60],
        }
    except tasks_mod.TaskStopped:
        raise
    except Exception as e:  # noqa: BLE001
        res = {"ok": False, "credits": float(getattr(e, "credits", 0.0) or 0.0)}
        return {"ok": False, "credits": res["credits"], "note": "L2 跳过：%s" % str(e)[:120]}
    finally:
        if task_id and reserved_ok:
            _budget_settle(
                task_id, rsv, 0.35, float(res.get("credits") or 0.0), "AI",
                provider="l2_analysis", ok=bool(res.get("ok", True)),
                confirmed=True, detail=f"article={article_id}",
            )


def _link_claims_detailed(event_id: str, j: dict, article_id: int, eclass: str) -> list[dict]:
    """把已核实的新事实写入或挂载到 `EventClaim`（幂等；支持度严格按独立 source_identity 计数）。

    返回 `[{"claim_id": str, "fact": dict | None}]`，供 `_write_evidence_rows` 逐主张建发现记录。
    """
    from ..events import source_identity as si

    final_cls = j.get("final_evidence_class") or eclass
    links: list[dict] = []

    with session_scope() as s:
        existing_rows = list(
            s.execute(select(EventClaim).where(EventClaim.event_id == event_id)).scalars().all()
        )

        for f in (j.get("new_facts") or []):
            txt = (f.get("text") or "").strip()
            if not txt:
                continue
            # 若经过 quote_verifier 核验且未通过，绝不升格或生成已支持主张
            has_vq_flag = "quote_verified" in f
            is_verified = bool(f.get("quote_verified")) if has_vq_flag else bool(j.get("quote_verified", True))
            if not is_verified:
                continue

            hit = next(
                (c for c in existing_rows if _similar(c.claim_text or "", txt) >= 0.62),
                None,
            )
            if hit is not None:
                cur = [int(x) for x in (hit.support_article_ids or [])]
                if article_id not in cur:
                    cur.append(article_id)
                hit.support_article_ids = cur
                ind_cnt = si.count_independent_sources_for_articles(cur, session=s)
                hit.independent_support_count = ind_cnt
                if (
                    hit.independent_support_count >= 2
                    and final_cls in ("INDEPENDENT_CORROBORATION", "NEW_FACT_EVIDENCE")
                    and hit.status not in ("DISPUTED", "RETRACTED", "CORRECTED")
                ):
                    hit.status = si.reviewed_support_status(s, cur, hit.claim_text)
                hit.updated_at = _now()
                links.append({"claim_id": str(hit.id), "fact": f})
            else:
                if final_cls == "DUPLICATE_EVIDENCE":
                    # 纯重复同源副本且未命中已有主张：最多记 SOURCE_CLAIM (独立支持数=1)，绝不标 CORROBORATED
                    init_status = "SOURCE_CLAIM"
                elif final_cls == "CONTRADICTING_EVIDENCE":
                    init_status = "DISPUTED"
                elif final_cls == "CORRECTION_EVIDENCE":
                    init_status = "CORRECTED"
                elif final_cls in ("NEW_FACT_EVIDENCE", "INDEPENDENT_CORROBORATION") and reviewed_direct_claim(s.get(Article, article_id), txt, f.get("quote")):
                    init_status = "DIRECTLY_SUPPORTED"
                else:
                    init_status = "SOURCE_CLAIM"

                row = EventClaim(
                    event_id=event_id,
                    claim_text=txt[:600],
                    claim_kind=("DISPUTE" if final_cls == "CONTRADICTING_EVIDENCE" else "FACT"),
                    status=init_status,
                    support_article_ids=[article_id],
                    contradict_article_ids=[],
                    independent_support_count=si.count_independent_sources_for_articles([article_id], session=s),
                    confidence=float(j.get("confidence") or 0.5),
                    correction_note=(j.get("correction") or None),
                    created_at=_now(),
                    updated_at=_now(),
                )
                s.add(row)
                s.flush()
                existing_rows.append(row)
                links.append({"claim_id": str(row.id), "fact": f})

        # 冲突关系：仅在证据本身经过核实时才把已有主张标为 DISPUTED，防止幻觉反驳污染已核实事实
        if j.get("quote_verified", True):
            for c_txt in (j.get("contradicts") or []):
                hit = next(
                    (x for x in existing_rows if _similar(x.claim_text or "", c_txt) >= 0.5),
                    None,
                )
                if hit is not None:
                    hit.status = "DISPUTED"
                    ca = [int(x) for x in (hit.contradict_article_ids or [])]
                    if article_id not in ca:
                        ca.append(article_id)
                    hit.contradict_article_ids = ca
                    hit.updated_at = _now()
                    if not any(lk["claim_id"] == str(hit.id) for lk in links):
                        links.append({"claim_id": str(hit.id), "fact": j.get("_primary_vq")})

    return links


def _link_claims(event_id: str, j: dict, article_id: int, eclass: str) -> list[str]:
    """兼容旧调用签名：返回关联/创建的 `claim_id` 列表。"""
    return [x["claim_id"] for x in _link_claims_detailed(event_id, j, article_id, eclass)]


def _similar(a: str, b: str) -> float:
    ta = set(re.findall(r"[\u4e00-\u9fff]{2}|[A-Za-z]{3,}|\d+", (a or "").lower()))
    tb = set(re.findall(r"[\u4e00-\u9fff]{2}|[A-Za-z]{3,}|\d+", (b or "").lower()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _write_evidence_rows(
    *,
    task_id: str | None,
    event_id: str,
    aid: int,
    j: dict,
    claim_links: list[dict],
    ident: str,
    gap_id: str | None = None,
) -> list[str]:
    """为每条已核实主张独立写一条 `EvidenceDiscovery`；若 0 条主张则写 1 条文章级审计记录。

    严禁把 `text[:400]` 当作未核实证据的 `snippet`！
    """
    final_cls = j.get("final_evidence_class") or j.get("evidence_class") or "INSUFFICIENT_EVIDENCE"
    contrib_note = (j.get("contribution_note") or j.get("reason") or "")[:580]
    full_note = (j.get("contribution_note") or j.get("reason") or "")[:1000]
    is_ind = bool(j.get("is_independent"))
    ev_ids: list[str] = []

    with session_scope() as s:
        if claim_links:
            for lk in claim_links:
                cid = str(lk["claim_id"])
                f = lk.get("fact") or {}
                vq = f.get("verification") if isinstance(f, dict) and "verification" in f else f
                if not isinstance(vq, dict) or "quote_verified" not in vq:
                    vq = j.get("_primary_vq") or {}

                q_ver = bool(vq.get("quote_verified"))
                q_kind = str(vq.get("quote_match_kind") or ("VERBATIM" if q_ver else "UNVERIFIED"))
                snippet = vq.get("snippet") if q_ver else None
                raw_q = vq.get("raw_quote") if vq.get("raw_quote") else (f.get("quote") if isinstance(f, dict) else None)
                c_start = vq.get("char_start") if q_ver else None
                c_end = vq.get("char_end") if q_ver else None

                # 幂等保护：同一 (article_id, event_id, claim_id) 不重复插行
                dup = s.execute(
                    select(EvidenceDiscovery).where(
                        EvidenceDiscovery.article_id == aid,
                        EvidenceDiscovery.event_id == event_id,
                        EvidenceDiscovery.claim_id == cid,
                    )
                ).scalars().first()
                if dup is not None:
                    dup.evidence_class = final_cls
                    dup.final_evidence_class = final_cls
                    dup.snippet = snippet[:2000] if snippet else None
                    dup.raw_quote = raw_q[:2000] if raw_q else None
                    dup.quote_match_kind = q_kind
                    dup.quote_verified = q_ver
                    dup.char_start = c_start
                    dup.char_end = c_end
                    dup.is_independent = is_ind
                    dup.independent_group = ident
                    dup.independence_group = ident
                    dup.contribution_note = contrib_note
                    ev_ids.append("ED" + _sid(task_id or "", str(aid), cid))
                    continue

                s.add(EvidenceDiscovery(
                    gap_id=gap_id,
                    task_id=task_id,
                    article_id=aid,
                    event_id=event_id,
                    discovery_type=final_cls,
                    is_independent=is_ind,
                    evidence_class=final_cls,
                    final_evidence_class=final_cls,
                    claim_id=cid,
                    independent_group=ident,
                    independence_group=ident,
                    snippet=(snippet[:2000] if snippet else None),
                    raw_quote=(raw_q[:2000] if raw_q else None),
                    quote_match_kind=q_kind,
                    quote_verified=q_ver,
                    char_start=c_start,
                    char_end=c_end,
                    contribution_note=contrib_note,
                    note=full_note,
                    judged_by="AI",
                    created_at=_now(),
                ))
                ev_ids.append("ED" + _sid(task_id or "", str(aid), cid))
        else:
            vq = j.get("_primary_vq") or {}
            q_ver = bool(vq.get("quote_verified"))
            q_kind = str(vq.get("quote_match_kind") or "UNVERIFIED")
            snippet = vq.get("snippet") if q_ver else None
            raw_q = vq.get("raw_quote")
            if not raw_q and j.get("new_facts"):
                raw_q = (j["new_facts"][0].get("quote") or None)
            c_start = vq.get("char_start") if q_ver else None
            c_end = vq.get("char_end") if q_ver else None

            dup = s.execute(
                select(EvidenceDiscovery).where(
                    EvidenceDiscovery.article_id == aid,
                    EvidenceDiscovery.event_id == event_id,
                    EvidenceDiscovery.claim_id.is_(None),
                )
            ).scalars().first()
            if dup is None:
                s.add(EvidenceDiscovery(
                    gap_id=gap_id,
                    task_id=task_id,
                    article_id=aid,
                    event_id=event_id,
                    discovery_type=final_cls,
                    is_independent=is_ind,
                    evidence_class=final_cls,
                    final_evidence_class=final_cls,
                    claim_id=None,
                    independent_group=ident,
                    independence_group=ident,
                    snippet=(snippet[:2000] if snippet else None),
                    raw_quote=(raw_q[:2000] if raw_q else None),
                    quote_match_kind=q_kind,
                    quote_verified=q_ver,
                    char_start=c_start,
                    char_end=c_end,
                    contribution_note=contrib_note,
                    note=full_note,
                    judged_by="AI",
                    created_at=_now(),
                ))
            ev_ids.append("ED" + _sid(task_id or "", str(aid), final_cls))

    return ev_ids


def _write_evidence(task_id: str, event_id: str, aid: int, j: dict,
                    claim_ids: list[str], text: str, ident: str, url: str) -> str:
    """兼容旧调用签名：若尚未执行引文核验则即时核验，绝不回退 `text[:400]`。"""
    if "_primary_vq" not in j:
        _verify_judgement_quotes(j, text)
    verified_facts = j.get("_verified_facts") or []
    claim_links = []
    for idx, cid in enumerate(claim_ids):
        fact_item = verified_facts[idx] if idx < len(verified_facts) else None
        claim_links.append({"claim_id": str(cid), "fact": fact_item})
    ids = _write_evidence_rows(
        task_id=task_id, event_id=event_id, aid=aid, j=j,
        claim_links=claim_links, ident=ident,
    )
    return ids[0] if ids else ("ED" + _sid(task_id or "", str(aid), "NONE"))


def _write_insufficient(event_id: str | None, aid: int, task_id: str | None, note: str,
                        *, gap_id: str | None = None) -> None:
    with session_scope() as s:
        s.add(EvidenceDiscovery(
            gap_id=gap_id,
            task_id=task_id,
            article_id=aid,
            event_id=event_id,
            discovery_type="INSUFFICIENT_EVIDENCE",
            is_independent=False,
            evidence_class="INSUFFICIENT_EVIDENCE",
            final_evidence_class="INSUFFICIENT_EVIDENCE",
            snippet=None,
            raw_quote=None,
            quote_match_kind="UNVERIFIED",
            quote_verified=False,
            contribution_note=note[:580],
            note=note[:1000],
            judged_by="RULE",
            created_at=_now(),
        ))


def _write_timeline(event_id: str, aid: int, j: dict, pub: datetime | None, eclass: str) -> dict:
    """幂等写入实质进展时间线：
      · 历史证据 (`HISTORICAL_EVIDENCE`) 或无日期 (`pub is None` / `UNKNOWN_DATE`) 绝不写成当日实质进展；
      · 未核实引文 (`quote_verified == False`) 绝不创建 `is_material=True` 进展；
      · `(event_id, source_article_id, update_type)` 已存在则幂等跳过。
    """
    final_cls = j.get("final_evidence_class") or eclass
    if final_cls == HISTORICAL:
        return {"written": False, "note": "历史材料，不写入当日时间线"}
    if final_cls not in ("NEW_FACT_EVIDENCE", "CORRECTION_EVIDENCE", "CONTRADICTING_EVIDENCE"):
        return {"written": False, "note": "无实质进展（%s），不写时间线" % final_cls}
    if pub is None:
        return {"written": False, "note": "发布时间未知（UNKNOWN_DATE），不生成当日实质进展"}
    if "quote_verified" in j and not j.get("quote_verified"):
        return {"written": False, "note": "缺少已核实原文引文，不写实质进展"}
    facts = j.get("_verified_facts") if "_verified_facts" in j else (j.get("new_facts") or [])
    if "_verified_facts" in j and not facts and not j.get("correction"):
        return {"written": False, "note": "无已核实事实，不写时间线"}

    utype = ("CORRECTION" if final_cls == "CORRECTION_EVIDENCE" else
             ("DISPUTE" if final_cls == "CONTRADICTING_EVIDENCE" else "NEW_EVIDENCE"))

    # 幂等检查：(event_id, source_article_id, update_type)
    with session_scope() as s:
        article = s.get(Article, aid)
        candidates = list(facts or [])
        if j.get("correction"):
            candidates.append({"text": j["correction"], "quote": j.get("quote")})
        body = next((fact["text"] for fact in candidates
                     if reviewed_direct_claim(article, fact.get("text"), fact.get("quote"))), None)
        if not body:
            return {"written": False, "note": "候选主张保留在研究证据中，待复核后可加入实质进展"}
        title = ("纠正：%s" % body[:60]) if final_cls == "CORRECTION_EVIDENCE" else body[:80]
        existing_upd = s.execute(
            select(EventUpdate).where(
                EventUpdate.event_id == event_id,
                EventUpdate.source_article_id == aid,
                EventUpdate.update_type == utype,
            )
        ).scalars().first()
        if existing_upd is not None:
            return {
                "written": False,
                "already": True,
                "update_id": existing_upd.id,
                "note": "已存在同文章同类型进展（id=%s，幂等跳过）" % existing_upd.id,
            }

    is_backfill = (_now() - pub).days > 3
    if is_backfill:
        return {"written": False, "note": "文章发布超过 72 小时（历史补采），不写入当日实质进展"}

    try:
        from ..events import cluster as ev_cluster
        upd_id = ev_cluster.add_update(
            event_id, title=title or "新增证据", content=body or None,
            update_type=utype, occurred_at=pub, precision="DAY",
            reported_at=pub, article_id=aid, is_material=True, is_backfill=False,
            confidence=float(j.get("confidence") or 0.5),
            importance=float((j.get("confidence") or 0.5) * 100))
        return {"written": True, "update_id": upd_id, "note": "已写入实质进展（id=%s）" % upd_id}
    except Exception as e:  # noqa: BLE001
        return {"written": False, "error": str(e)[:180], "note": "时间线写入失败：%s" % str(e)[:180]}


def _update_gaps(event_id: str, j: dict, aid: int, open_gaps: list[dict],
                 *, task_id: str | None = None) -> dict:
    """严格按 `gap_id` 更新缺口状态（绝不按 `gap_type` 批量误伤同类型其他缺口）：
      1. 要求 `final_evidence_class` 属于 `EFFECTIVE_CLASSES` 且 `quote_verified == True`；
      2. 若 `still_missing` 非空或返回 `PARTIALLY_RESOLVED`，状态上限封顶为 `PARTIALLY_RESOLVED`；
      3. 持久化 JSON 格式 `resolution_detail` 与 `status_reason`。
    """
    from . import gaps as gaps_mod

    final_cls = j.get("final_evidence_class") or j.get("evidence_class") or ""
    if final_cls not in EFFECTIVE_CLASSES:
        return {"resolved": 0, "partially_resolved": 0, "updated": 0,
                "note": "证据分级为 %s（非有效新增），缺口保持原状" % (final_cls or "NONE")}
    if not j.get("quote_verified"):
        return {"resolved": 0, "partially_resolved": 0, "updated": 0,
                "note": "缺少已核实原文引文，缺口保持 OPEN"}

    raw_items = j.get("resolved_gaps") or []
    if not raw_items or not open_gaps:
        return {"resolved": 0, "partially_resolved": 0, "updated": 0, "note": "无缺口命中"}

    # 建立按 gap_id 的精确索引（严格区分 gap_id，绝不用 gap_type 匹配）
    by_exact_id: dict[str, dict] = {}
    by_lower_id: dict[str, list[dict]] = {}
    for g in open_gaps:
        gid = str(g.get("gap_id") or "").strip()
        if not gid:
            continue
        by_exact_id[gid] = g
        by_lower_id.setdefault(gid.lower(), []).append(g)

    global_missing = [str(x).strip() for x in (j.get("still_missing") or []) if str(x).strip()]
    verified_facts = j.get("_verified_facts") or [
        f for f in (j.get("new_facts") or []) if f.get("quote_verified", True)
    ]
    default_quote = ""
    if verified_facts:
        default_quote = verified_facts[0].get("verified_snippet") or verified_facts[0].get("quote") or ""
    elif isinstance(j.get("_primary_vq"), dict) and j["_primary_vq"].get("quote_verified"):
        default_quote = j["_primary_vq"].get("snippet") or ""

    default_basis = (verified_facts[0].get("text", "") if verified_facts else (j.get("reason") or ""))[:300]

    resolved_n = 0
    partial_n = 0
    seen_gids: set[str] = set()

    for item in raw_items:
        target_gap: dict | None = None
        req_status = "RESOLVED"
        basis = default_basis
        quote = default_quote
        item_missing: list[str] = []

        if isinstance(item, dict):
            cand_id = str(item.get("gap_id") or item.get("id") or "").strip()
            if not cand_id:
                continue
            if cand_id in by_exact_id:
                target_gap = by_exact_id[cand_id]
            elif len(by_lower_id.get(cand_id.lower(), [])) == 1:
                target_gap = by_lower_id[cand_id.lower()][0]
            req_status = str(item.get("resolution") or item.get("status") or "RESOLVED").strip().upper()
            if item.get("basis"):
                basis = str(item["basis"])[:300]
            if isinstance(item.get("_verification"), dict):
                if not item["_verification"].get("quote_verified"):
                    # D-2 修复：若该缺口自带的引文核验失败，绝不允许借用同篇其他事实的引文蒙混过关
                    continue
                quote = item["_verification"].get("snippet") or quote
            elif item.get("quote"):
                # 若调用方直接传入未预核验的 quote，拒绝未经原文核实的字面引用（除非与已核实 default_quote 一致）
                raw_item_q = str(item["quote"]).strip()
                if default_quote and raw_item_q in default_quote:
                    quote = default_quote
                else:
                    continue
            if isinstance(item.get("still_missing"), list):
                item_missing = [str(x).strip() for x in item["still_missing"] if str(x).strip()]
        elif isinstance(item, str):
            cand_id = item.strip()
            if not cand_id:
                continue
            # 字符串仅在唯一匹配某个具体 gap_id 时生效，严禁按 gap_type 批量匹配！
            if cand_id in by_exact_id:
                target_gap = by_exact_id[cand_id]
            elif len(by_lower_id.get(cand_id.lower(), [])) == 1:
                target_gap = by_lower_id[cand_id.lower()][0]

        if target_gap is None:
            continue
        if target_gap.get("gap_type") == "MISSING_PRIMARY_SOURCE":
            with session_scope() as s:
                if not classify_material(s.get(Article, aid))["is_primary"]:
                    continue
        gid = target_gap["gap_id"]
        if gid in seen_gids:
            continue
        seen_gids.add(gid)

        if req_status not in ("RESOLVED", "PARTIALLY_RESOLVED"):
            req_status = "PARTIALLY_RESOLVED"

        all_missing = global_missing + [m for m in item_missing if m not in global_missing]
        if all_missing or req_status == "PARTIALLY_RESOLVED":
            final_gap_status = "PARTIALLY_RESOLVED"
        else:
            final_gap_status = "RESOLVED"

        detail_obj = {
            "gap_id": gid,
            "article_id": aid,
            "resolution": final_gap_status,
            "evidence_class": final_cls,
            "basis": basis,
            "quote": quote,
            "still_missing": all_missing,
        }
        reason_str = (
            f"文章 #{aid}（{final_cls}）提供可在原文定位的引文"
            + (f"，但仍缺：{'、'.join(all_missing[:3])}" if all_missing else "，已完整补齐该缺口")
        )[:380]
        note_str = (
            f"证据：文章 #{aid}；依据：{basis[:160]}；"
            f"仍缺：{'、'.join(all_missing)[:160] if all_missing else '无'}"
        )

        r = gaps_mod.mark(
            gid,
            final_gap_status,
            note=note_str,
            article_id=aid,
            attempt={"task_id": task_id or "research", "evidence_class": final_cls,
                     "article_id": aid, "status": final_gap_status},
            resolution_detail=detail_obj,
            status_reason=reason_str,
        )
        if r.get("ok"):
            if final_gap_status == "RESOLVED":
                resolved_n += 1
            else:
                partial_n += 1

    total_u = resolved_n + partial_n
    return {
        "resolved": resolved_n,
        "partially_resolved": partial_n,
        "updated": total_u,
        "note": f"更新缺口 {total_u} 个（已解决 {resolved_n}，部分解决 {partial_n}）",
    }


def _refresh_summary(event_id: str, j: dict) -> dict:
    try:
        from ..events import cluster as ev_cluster
        from ..events import source_identity as si
        ev_cluster.recompute_event_stats(event_id)
        si.compute_event_counts(event_id, persist=True)
        return {"ok": True, "note": "事件四维统计与摘要已刷新"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "note": "摘要刷新失败：%s" % str(e)[:100]}


def _maybe_alert(event_id: str, j: dict, eclass: str, *, pub: datetime | None = None) -> dict:
    """只有已核实、带真实近期发布时间的实质新增才提醒用户。"""
    final_cls = j.get("final_evidence_class") or eclass
    if final_cls not in ("NEW_FACT_EVIDENCE", "CORRECTION_EVIDENCE", "CONTRADICTING_EVIDENCE"):
        return {"ok": False, "note": "非实质新增，不提醒"}
    if "quote_verified" in j and not j.get("quote_verified"):
        return {"ok": False, "note": "引文未核实，不提醒"}
    if pub is None:
        return {"ok": False, "note": "发布日期未知，不发实时提醒"}
    try:
        con = raw_connect()
        try:
            cols = {c[1] for c in con.execute("PRAGMA table_info(events)").fetchall()}
            if "has_new_evidence" in cols and "last_evidence_at" in cols:
                con.execute("UPDATE events SET has_new_evidence = 1, "
                            "last_evidence_at = datetime('now') WHERE event_id = ?", (event_id,))
                con.commit()
            return {"ok": True, "note": "已标记新证据提醒"}
        finally:
            con.close()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:120], "note": "提醒标记失败：%s" % str(e)[:100]}


def stats() -> dict:
    """有效证据统计（严格按 `COALESCE(final_evidence_class, evidence_class, 'RELATED_MATERIAL')` 聚合）"""
    con = raw_connect()
    try:
        cls_expr = "COALESCE(final_evidence_class, evidence_class, 'RELATED_MATERIAL')"
        rows = con.execute(
            f"SELECT {cls_expr} AS c, COUNT(*) FROM evidence_discoveries GROUP BY 1"
        ).fetchall()
        by_class = {r[0]: r[1] for r in rows}
        eff = sum(by_class.get(c, 0) for c in EFFECTIVE_CLASSES)
        total = sum(by_class.values())
        ind_eff = con.execute(
            f"SELECT COUNT(*) FROM evidence_discoveries WHERE is_independent=1 AND {cls_expr} IN (%s)"
            % ",".join("?" * len(EFFECTIVE_CLASSES)),
            tuple(EFFECTIVE_CLASSES),
        ).fetchone()[0]
        verified_cnt = con.execute(
            "SELECT COUNT(*) FROM evidence_discoveries WHERE COALESCE(quote_verified, 0) = 1"
        ).fetchone()[0]
        return {
            "total_rows": total,
            "by_class": by_class,
            "effective": eff,
            "verified_quotes": verified_cnt,
            "historical": by_class.get(HISTORICAL, 0),
            "related_only": by_class.get("RELATED_MATERIAL", 0),
            "duplicates": by_class.get("DUPLICATE_EVIDENCE", 0),
            "insufficient": by_class.get("INSUFFICIENT_EVIDENCE", 0),
            "independent_effective": ind_eff,
        }
    finally:
        con.close()
