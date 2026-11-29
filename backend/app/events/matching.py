"""
events/matching.py —— 多通道候选召回与 7 类事件边界特征打分（v0.5 升级版）

阶段分工：
  · Stage 1 混合高召回（目标 Candidate Recall ≥ 95%）：
    联合 FTS5 trigram、多语言稠密向量、source_identity/DOI、正文 5-gram 指纹、
    命名演习/事故专名锚点、官方版本号系列键、同机构批次时间近邻，不再用脆弱的
    启发式 event_type 硬门槛错杀配套公报。
  · Stage 2 结构化硬边界与高置信正例打分：
    显式拦截同产品不同版本、预发布预告 vs 正式版、开启投票 vs 结果公布、
    同仓储不同 DOI 条目、不同演习/不同 CVE、同模板不同地理图层/市镇/对象；
    同时精准识别跨机构联合通稿、秒/分钟级同步统计发布包、命名演习阶段进展、
    特定安全事故响应链与同版本官方特性发布系列。
  · Stage 3 模糊区间 [0.42, 0.74) 交由 LLM 7 类关系裁判。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from .core import (EventSeed, TIME_WINDOW_DAYS, jaccard, norm_text, overlap_ratio,
                   tokens)

AUTO_SAME = 0.74          # ≥ 0.74 结构化高置信自动归并（SAME_EVENT 或 EVENT_UPDATE）
BATCH_TITLE = 0.60
BATCH_DAYS = 3
VERSION_DAYS = 35
JUDGE_LOW = 0.42          # 0.42–0.74 交给模型判断
ECHO_TITLE = 0.90
BOUNDARY_CAP = JUDGE_LOW - 0.04

W_TITLE, W_ENTITY, W_TIME, W_NUMBER, W_TOPIC = 0.34, 0.24, 0.16, 0.14, 0.12


@dataclass
class Candidate:
    event_id: str
    score: float
    parts: dict = field(default_factory=dict)
    reason: str = ""
    suggested_decision: str | None = None

    def as_dict(self) -> dict:
        d = {
            "event_id": self.event_id,
            "score": round(self.score, 4),
            "parts": {k: (round(v, 4) if isinstance(v, (int, float)) else v)
                      for k, v in self.parts.items()},
            "reason": self.reason,
        }
        if self.suggested_decision:
            d["suggested_decision"] = self.suggested_decision
        return d


def _time_score(a: datetime | None, b: datetime | None, window_days: int) -> float:
    if a is None or b is None:
        return 0.3
    gap = abs((a - b).total_seconds()) / 86400.0
    if gap > window_days:
        return 0.0
    return max(0.0, 1.0 - gap / max(1.0, window_days))


def _number_score(a: list[str], b: list[str]) -> float:
    ta = {norm_text(x) for x in a if x}
    tb = {norm_text(x) for x in b if x}
    if not ta or not tb:
        return 0.3
    return overlap_ratio(ta, tb)


def _object_entities(names, publisher_names: set[str]) -> set[str]:
    out: set[str] = set()
    for x in names or ():
        k = norm_text(x)
        if not k or k in publisher_names:
            continue
        out.add(k)
    return out


# ---------------------------------------------------------------- 版本 / 周期 / 里程碑 / 槽位硬边界
_VERSION_RE = re.compile(
    r"\bv?(\d+(?:\.\d+)+(?:[-.](?:alpha|beta|rc|pre|dev|milestone|m)\.?\d*)?)\b",
    re.I,
)
_FAMILY_VER_RE = re.compile(
    r"\b(gpt|llama|claude|gemini|qwen|deepseek|dlss|mlperf(?:\s+training|\s+endpoints)?)"
    r"[\s\-]*v?(\d+(?:\.\d+)*)\b",
    re.I,
)


def versions_in(text: str | None) -> set[str]:
    out = {v.lower() for v in _VERSION_RE.findall(text or "")}
    for fam, ver in _FAMILY_VER_RE.findall(text or ""):
        out.add(f"{' '.join(fam.lower().split())}:{ver.lower()}")
    return out


def version_conflict(a: str | None, b: str | None) -> bool:
    va, vb = versions_in(a), versions_in(b)
    if not va or not vb:
        return False
    # 若存在同家族前缀（如 gpt:6 vs gpt:6.2），按同家族版本严格比对
    fams_a = {x.split(":", 1)[0]: x for x in va if ":" in x}
    fams_b = {x.split(":", 1)[0]: x for x in vb if ":" in x}
    for f_key in set(fams_a) & set(fams_b):
        if fams_a[f_key] != fams_b[f_key]:
            return True
    plain_a = {x for x in va if ":" not in x}
    plain_b = {x for x in vb if ":" not in x}
    if plain_a and plain_b and not (plain_a & plain_b):
        return True
    return False


_MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|"
           "december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec")
_PERIOD_RE = re.compile(
    r"\b(20\d{2})\b|\b(" + _MONTHS + r")\b|\bq([1-4])\b|\b(\d{1,2})\s*月|\b季度\b|"
    r"\b(h1|h2)\b|\b(spring|summer|autumn|fall|winter)\b",
    re.I,
)


def period_tokens(text: str | None) -> set[str]:
    out: set[str] = set()
    for m in _PERIOD_RE.finditer(text or ""):
        v = [g for g in m.groups() if g]
        if v:
            out.add(v[0].lower())
    return out


def period_conflict(a: str | None, b: str | None) -> bool:
    pa, pb = period_tokens(a), period_tokens(b)
    return bool(pa and pb and pa != pb)


_PRERELEASE_RE = re.compile(
    r"\b(sneak\s+peek|preview|what\s+to\s+expect|upcoming|call\s+for\s+proposals)\b",
    re.I,
)
_OPEN_STAGE_RE = re.compile(r"\b(is\s+open|now\s+open|voting\s+open|nominations?\s+open)\b", re.I)
_RESULT_STAGE_RE = re.compile(r"\b(election\s+results?|results?!|winners?\s+announced)\b", re.I)
_ROUNDUP_RE = re.compile(r"\b(weekly\s+roundup|monthly\s+roundup|week\s+in\s+review|news\s+digest)\b", re.I)
_COMMENTARY_RE = re.compile(
    r"\b(says\b.+\bwhy\b.+\bstill\s+have\s+an\s+edge|what\s+it\s+means\s+for|opinion:|commentary:)\b",
    re.I,
)
_EVENT_SESSION_RE = re.compile(r"\b(fireside\s+chats?|webinar|workshop\s+session)\b", re.I)


def milestone_or_genre_conflict(a: str | None, b: str | None) -> str | None:
    ta, tb = (a or ""), (b or "")
    if bool(_PRERELEASE_RE.search(ta)) != bool(_PRERELEASE_RE.search(tb)):
        return "预发布预告(Sneak Peek/Preview)与正式发布属不同阶段事件"
    if (bool(_OPEN_STAGE_RE.search(ta)) and bool(_RESULT_STAGE_RE.search(tb))) or (
        bool(_OPEN_STAGE_RE.search(tb)) and bool(_RESULT_STAGE_RE.search(ta))
    ):
        return "启动/投票开启与最终结果公布属不同里程碑事件"
    if bool(_ROUNDUP_RE.search(ta)) or bool(_ROUNDUP_RE.search(tb)):
        return "周期性汇总(Weekly/Monthly Roundup)不与单条事件合并"
    if bool(_COMMENTARY_RE.search(ta)) != bool(_COMMENTARY_RE.search(tb)):
        return "第三方行业评论文章不与一手原始发布合并为同一事件"
    # 静态项目主页（极短纯专名标题） vs 具体场次活动（如 WWIS vs WWIS Fireside Chats）
    na, nb = norm_text(ta), norm_text(tb)
    if (bool(_EVENT_SESSION_RE.search(ta)) != bool(_EVENT_SESSION_RE.search(tb))) and (
        na.startswith(nb) or nb.startswith(na)
    ):
        return "长期项目介绍页与具体活动场次公告属不同事件"
    return None


def _doi_repo_prefix(ident: str | None) -> str:
    if not ident:
        return ""
    u = ident.upper()
    if u.startswith("ARXIV:"):
        return "ARXIV"
    if u.startswith("DOI:"):
        body = ident[4:].lower()
        if "zenodo." in body:
            return "DOI:zenodo"
        if "/" in body:
            return "DOI:" + body.split("/", 1)[0]
    return ""


def same_repo_distinct_work_conflict(
    seed_ident: str | None,
    ev_idents: set[str],
    title_sim: float,
) -> str | None:
    """同一学术/数据仓储下拥有不同 DOI/arXiv 编号且标题并非同一作品镜像 → 必然是两项独立研究/数据集。"""
    if title_sim >= 0.88 or not seed_ident or not ev_idents:
        return None
    sp = _doi_repo_prefix(seed_ident)
    if not sp:
        return None
    for ei in ev_idents:
        if ei == seed_ident:
            return None
        ep = _doi_repo_prefix(ei)
        if ep and ep == sp:
            return f"同一仓储({sp})下不同注册编号({seed_ident} vs {ei})且标题不同"
    return None


def anchor_conflict(seed_anchors: dict, ev_anchors: dict) -> str | None:
    ops_a = set(seed_anchors.get("operations") or [])
    ops_b = set(ev_anchors.get("operations") or [])
    if ops_a and ops_b and not (ops_a & ops_b):
        return f"命名行动/演习不同（{sorted(ops_a)[0]} vs {sorted(ops_b)[0]}）"
    cves_a = set(seed_anchors.get("cves") or [])
    cves_b = set(ev_anchors.get("cves") or [])
    if cves_a and cves_b and not (cves_a & cves_b):
        return f"漏洞/通告编号不同（{sorted(cves_a)[0]} vs {sorted(cves_b)[0]}）"
    return None


def _core_title(text: str | None) -> str:
    t = norm_text(text)
    t = _PERIOD_RE.sub(" ", t)
    t = re.sub(r"\d+(?:\.\d+)*", " ", t)
    t = re.sub(r"[^\w\u4e00-\u9fff]+", " ", t)
    return " ".join(t.split())


def event_token_set(ev: dict) -> set[str]:
    ts = ev.get("token_set")
    return ts if isinstance(ts, set) else set(ts or [])


_OBJ_ROLE_STOP = set("""
the a an and or of for to in on at by with from how what why when who new news update
updates report reports announce announces announced announcing state world national global
official guidance consultation paper statement release releases introducing introduction
statistics data tables table information collection methodology supporting documents
summary minutes decisions Press
""".lower().split())

_LOWER_LAYER_SLOTS = {
    "epci", "départements", "departements", "communes", "régions", "regions",
    "england", "scotland", "wales", "britain", "monthly", "annual", "provisional",
    "inondation", "mouvement", "terrain",
}


def _slot_tokens(text: str | None) -> set[str]:
    words = re.findall(r"[A-Za-z\u00c0-\u024f][\w\u00c0-\u024f'’\-]*", text or "")
    out: set[str] = set()
    for i, w in enumerate(words):
        wl = w.lower()
        if wl in _OBJ_ROLE_STOP:
            continue
        if wl in _LOWER_LAYER_SLOTS:
            out.add(wl)
            continue
        if i == 0:
            continue
        if len(w) >= 2 and w.isupper():
            out.add(wl)
        elif len(w) >= 3 and w[:1].isupper():
            out.add(wl)
    return out


def object_slot_conflict(a: str | None, b: str | None, core_sim: float,
                         min_core: float = 0.62) -> str | None:
    if core_sim < min_core:
        return None
    ta, tb = _slot_tokens(a), _slot_tokens(b)
    only_a, only_b = ta - tb, tb - ta
    if only_a and only_b:
        return "对象槽不同：%s ↔ %s" % (sorted(only_a)[:3], sorted(only_b)[:3])
    return None


_OFFICIAL_STAT_ANCHOR_RE = re.compile(
    r"\b(official\s+statistics|accredited\s+official\s+statistics|statistical\s+release|résultats\s+du\s+1er\s+tour)\b",
    re.I,
)
_INCIDENT_CTX_RE = re.compile(
    r"\b(compromise[sd]?|weak\s+keys?|vulnerability|exploit(?:ation)?|revocation|patch(?:ing)?|"
    r"intermediate\s+ca|certificate\s+authority|breach|incident)\b",
    re.I,
)


def score_pair(seed: EventSeed, event: dict) -> Candidate:
    """对 (新文章种子, 既有事件) 计算多维结构化与内容重合分数。"""
    etype_event = event.get("event_type") or "OTHER"
    type_same = (etype_event == seed.event_type)
    window = TIME_WINDOW_DAYS.get(seed.event_type, 180)

    _t_seed = seed.title_original or seed.title_zh
    _t_ev = event.get("title_original") or event.get("title_zh")

    title_sim = jaccard(seed.token_set, event.get("token_set") or set())
    raw_title_sim = jaccard(tokens(_t_seed), tokens(_t_ev))

    seed_shingles = seed.body_shingles or set()
    ev_shingles = set(event.get("body_shingles") or set())
    body_sim = jaccard(seed_shingles, ev_shingles) if (seed_shingles and ev_shingles) else 0.0

    pub_names = set()
    if seed.publisher:
        pub_names.add(norm_text(seed.publisher))
    pub_names |= set(event.get("publisher_set") or set())
    ent_seed = _object_entities(
        [x for k in ("organizations", "products", "regulations")
         for x in (seed.entities.get(k) or [])], pub_names)
    ent_ev = _object_entities(event.get("entity_set") or set(), pub_names)
    ent_sim = overlap_ratio(ent_seed, ent_ev) if (ent_seed and ent_ev) else 0.0

    a_t = seed.occurred_at or seed.published_at
    b_t = event.get("occurred_at") or event.get("first_reported_at")
    ev_last = event.get("last_evidence_at") or b_t

    t_sim = _time_score(a_t, b_t, window)
    num_sim = _number_score(seed.numbers, event.get("numbers") or [])
    topic_sim = overlap_ratio(
        {norm_text(t) for t in seed.topic_tags},
        {norm_text(t) for t in (event.get("topic_tags") or [])},
    ) if seed.topic_tags and event.get("topic_tags") else 0.0

    raw = (W_TITLE * title_sim + W_ENTITY * ent_sim + W_TIME * t_sim +
           W_NUMBER * num_sim + W_TOPIC * topic_sim)

    parts: dict = {
        "title": title_sim,
        "raw_title": raw_title_sim,
        "body_shingle": body_sim,
        "entity": ent_sim,
        "time": t_sim,
        "numbers": num_sim,
        "topic": topic_sim,
        "same_type": 1.0 if type_same else 0.0,
    }
    reasons: list[str] = []

    seed_anchors = seed.named_anchors or {}
    ev_anchors = event.get("named_anchors") or {}
    ev_idents = set(event.get("identity_set") or set())

    gap_days = abs((a_t - b_t).total_seconds()) / 86400.0 if (a_t and b_t) else None
    gap_series = abs((a_t - ev_last).total_seconds()) / 86400.0 if (a_t and ev_last) else None
    gap_minutes = abs((a_t - ev_last).total_seconds()) / 60.0 if (a_t and ev_last) else None
    same_pub = bool(seed.publisher) and norm_text(seed.publisher) in (event.get("publisher_set") or set())

    # ================================================================
    # 0. 高确定性同一原始材料（DOI / arXiv / 跨站通稿指纹完全一致，排除同机构模板页误套）
    # ================================================================
    if seed.source_identity and seed.source_identity in ev_idents:
        ikind = seed.source_identity_kind or ""
        if ikind in ("DOI", "ARXIV") and (raw_title_sim >= 0.45 or not same_pub):
            parts["identity_match"] = 1.0
            return Candidate(
                event_id=event["event_id"], score=0.94, parts=parts,
                reason=f"同一原始材料标识命中（{seed.source_identity[:40]}）",
                suggested_decision="SAME_EVENT",
            )
        if ikind in ("PRESS_RELEASE", "REPRINT") and not same_pub:
            parts["identity_match"] = 1.0
            return Candidate(
                event_id=event["event_id"], score=0.92, parts=parts,
                reason=f"跨站同一通稿指纹命中（{seed.source_identity[:40]}）",
                suggested_decision="SAME_EVENT",
            )

    # ================================================================
    # 1. 硬负例边界（同产品不同版本 / 预发布vs正式版 / 同仓储不同DOI / 不同演习或CVE / 不同周期）
    # ================================================================
    _v_conf = version_conflict(_t_seed, _t_ev)
    _m_conf = milestone_or_genre_conflict(_t_seed, _t_ev)
    _a_conf = anchor_conflict(seed_anchors, ev_anchors)
    _d_conf = same_repo_distinct_work_conflict(seed.source_identity, ev_idents, raw_title_sim)
    _p_conf = period_conflict(_t_seed, _t_ev) and not bool(
        (set(seed_anchors.get("operations") or []) & set(ev_anchors.get("operations") or []))
    )

    if _v_conf or _m_conf or _a_conf or _d_conf or _p_conf:
        parts["boundary"] = 1.0
        parts["boundary_version"] = 1.0 if _v_conf else 0.0
        parts["boundary_period"] = 1.0 if _p_conf else 0.0
        parts["raw_score"] = round(raw, 4)
        why = (
            f"版本号不同（{sorted(versions_in(_t_seed))} vs {sorted(versions_in(_t_ev))}）" if _v_conf
            else (_m_conf or _a_conf or _d_conf or
                  f"统计/发布周期不同（{sorted(period_tokens(_t_seed))} vs {sorted(period_tokens(_t_ev))}）")
        )
        return Candidate(event_id=event["event_id"], score=min(raw, BOUNDARY_CAP),
                         parts=parts, reason=why)

    # ================================================================
    # 2. 正向高置信结构化规则
    # ================================================================
    # 2a) 跨机构联合通稿 / 双仓储同作登记（必须是跨发布机构 not same_pub，防止把同一政府站点的旅行建议/法案模板误判为联合通稿！）
    if (not same_pub) and body_sim >= 0.65 and (gap_days is None or gap_days <= 21):
        parts["joint_or_mirror_body"] = 1.0
        return Candidate(
            event_id=event["event_id"],
            score=max(raw, 0.89),
            parts=parts,
            reason="跨机构正文核心段落高度重合（5-gram Jaccard %.2f），属联合发布或双仓储同源材料" % body_sim,
            suggested_decision="SAME_EVENT",
        )

    if raw_title_sim >= ECHO_TITLE and (gap_days is None or gap_days <= 30):
        parts["title_rule"] = 1.0
        return Candidate(
            event_id=event["event_id"],
            score=max(raw, 0.87),
            parts=parts,
            reason="标题近乎逐字一致（%.2f）" % raw_title_sim,
            suggested_decision="SAME_EVENT",
        )

    # 2b) 官方版本号正式发布系列（如 Kubernetes v1.37: Garhwal + 同期 v1.37: 特性发布，已排除 Sneak Peek 与跨版本）
    s_ser = seed_anchors.get("series_key")
    e_ser = ev_anchors.get("series_key") or event.get("series_key")
    if same_pub and s_ser and e_ser and s_ser == e_ser and (gap_series is None or gap_series <= VERSION_DAYS):
        parts["version_rule"] = 1.0
        parts["series_rule"] = 1.0
        return Candidate(
            event_id=event["event_id"],
            score=max(raw, 0.79),
            parts=parts,
            reason=f"同一发布方正式版本发布系列（{s_ser}，间隔 {gap_series or 0:.1f} 天）",
            suggested_decision="EVENT_UPDATE",
        )

    # 2c) 明确命名的军事演习/专项行动连续阶段（如 JPMRC Rotation 27-01）
    shared_ops = set(seed_anchors.get("operations") or []) & set(ev_anchors.get("operations") or [])
    if shared_ops and (gap_series is None or gap_series <= 35):
        parts["named_operation"] = 1.0
        return Candidate(
            event_id=event["event_id"],
            score=max(raw, 0.78),
            parts=parts,
            reason="同一命名专项行动/演习的不同阶段进展（%s）" % ",".join(sorted(shared_ops)),
            suggested_decision="EVENT_UPDATE",
        )

    # 2d) 罕见专名锚定的特定安全事故追踪与生态响应（如 eMudhra CA 弱密钥事件）
    shared_rare = set(seed_anchors.get("rare_ids") or []) & set(ev_anchors.get("rare_ids") or [])
    if shared_rare and (gap_series is None or gap_series <= 40):
        ctx_a = bool(_INCIDENT_CTX_RE.search((_t_seed or "") + " " + (seed.summary or "")))
        ctx_b = bool(_INCIDENT_CTX_RE.search((_t_ev or "") + " " + (event.get("summary") or "")))
        if ctx_a and ctx_b:
            parts["incident_anchor"] = 1.0
            return Candidate(
                event_id=event["event_id"],
                score=max(raw, 0.77),
                parts=parts,
                reason="同一特定安全/技术事件的多源追踪与响应（锚点：%s）" % ",".join(sorted(shared_rare)),
                suggested_decision="EVENT_UPDATE",
            )

    core_sim = jaccard(tokens(_core_title(_t_seed)), tokens(_core_title(_t_ev)))

    # 2e) 同步配套发布包（同一机构 <=45 分钟内同步发出的统计公报+数据表+说明页，或同一选举结果的两个投票切分且正文重合>=0.70）
    if same_pub and gap_minutes is not None and gap_minutes <= 45.0:
        has_stat_anchor = bool(
            _OFFICIAL_STAT_ANCHOR_RE.search(_t_seed or "")
            or _OFFICIAL_STAT_ANCHOR_RE.search(_t_ev or "")
            or event.get("has_official_stat_anchor")
        )
        if body_sim >= 0.55 and raw_title_sim >= 0.45:
            parts["companion_pkg"] = 1.0
            return Candidate(
                event_id=event["event_id"],
                score=max(raw, 0.83),
                parts=parts,
                reason="同一发布方 %.1f 分钟内同步发布且正文重合 %.2f 的同源数据切分" % (gap_minutes, body_sim),
                suggested_decision="SAME_EVENT",
            )
        if has_stat_anchor and core_sim >= 0.55:
            parts["companion_pkg"] = 1.0
            return Candidate(
                event_id=event["event_id"],
                score=max(raw, 0.82),
                parts=parts,
                reason="同一发布方 %.1f 分钟内同步发布的官方统计主公报与配套表/说明包" % gap_minutes,
                suggested_decision="SAME_EVENT",
            )

    # ================================================================
    # 3. 同模板不同地理图层/市镇/对象槽硬拦截（如 EPCI vs 省界、不同市镇网站测评、不同并购方）
    # ================================================================
    _slot = object_slot_conflict(_t_seed, _t_ev, core_sim)
    if _slot:
        parts["object_slot"] = 1.0
        parts["raw_score"] = round(raw, 4)
        return Candidate(event_id=event["event_id"], score=min(raw, BOUNDARY_CAP), parts=parts,
                         reason="%s（核心标题相似 %.2f）" % (_slot, core_sim))

    if type_same and same_pub and raw_title_sim >= BATCH_TITLE and core_sim >= 0.88 and (
        gap_series is None or gap_series <= BATCH_DAYS
    ) and body_sim >= 0.50:
        parts["batch_rule"] = 1.0
        return Candidate(
            event_id=event["event_id"],
            score=max(raw, 0.80),
            parts=parts,
            reason="批量同源发布规则：同机构标题核心重合 %.2f 且正文重合 %.2f" % (core_sim, body_sim),
            suggested_decision="SAME_EVENT",
        )

    # 同发布者 + 同一版本号（未带冒号但无版本冲突）推进到模型判定带
    if same_pub and gap_series is not None and gap_series <= VERSION_DAYS:
        va = versions_in(_t_seed)
        vb = versions_in(_t_ev)
        if va and vb and (va & vb):
            parts["version_rule"] = 1.0
            return Candidate(
                event_id=event["event_id"],
                score=max(raw, 0.62),
                parts=parts,
                reason="同一版本号 %s 相关材料（交模型确认关系）" % ",".join(sorted(va & vb))[:24],
            )

    if not type_same:
        raw *= 0.45
        reasons.append("事件类型不同（%s vs %s）已降权" % (seed.event_type, etype_event))
        if ent_sim < 0.5 and body_sim < 0.25:
            raw *= 0.65
            reasons.append("主体与正文重合度不足")

    if ent_sim >= 0.5:
        reasons.append("主体重合 %.2f" % ent_sim)
    if title_sim >= 0.5:
        reasons.append("词面相似 %.2f" % title_sim)
    if body_sim >= 0.25:
        reasons.append("正文片段重合 %.2f" % body_sim)
    if t_sim == 0.0:
        reasons.append("超出该类型时间窗（%d 天）" % window)

    return Candidate(event_id=event["event_id"], score=raw, parts=parts,
                     reason="；".join(reasons) or "综合相似度 %.2f" % raw)


def is_echo(seed: EventSeed, candidate_title: str, candidate_publisher: str | None) -> bool:
    a = jaccard(tokens(seed.title_original or seed.title_zh), tokens(candidate_title))
    return a >= ECHO_TITLE


def recall_candidates(seed: EventSeed, events: list[dict], *,
                      limit: int = 20, fts_hits: set[str] | None = None) -> list[Candidate]:
    """Stage 1 多通道高召回：联合词面、FTS/语义向量、原始材料标识、正文指纹、命名行动/专名锚点与批次近邻。"""
    window = TIME_WINDOW_DAYS.get(seed.event_type, 180)
    ref_time = seed.occurred_at or seed.published_at
    seed_anchors = seed.named_anchors or {}
    seed_ops = set(seed_anchors.get("operations") or [])
    seed_rare = set(seed_anchors.get("rare_ids") or [])
    seed_series = seed_anchors.get("series_key")
    seed_shingles = seed.body_shingles or set()
    ent_seed = {norm_text(x) for k in ("organizations", "products", "regulations")
                for x in (seed.entities.get(k) or [])}
    pub_norm = norm_text(seed.publisher) if seed.publisher else ""

    out: list[Candidate] = []
    for ev in events:
        if ev.get("merged_into"):
            continue
        ev_time = ev.get("occurred_at") or ev.get("first_reported_at")
        ev_last = ev.get("last_evidence_at") or ev_time
        best_time = ev_last or ev_time
        if ref_time and best_time:
            gap = abs((ref_time - best_time).total_seconds()) / 86400.0
            max_win = max(window, TIME_WINDOW_DAYS.get(ev.get("event_type") or "OTHER", 180)) * 1.5
            if gap > max_win:
                continue

        ev_anchors = ev.get("named_anchors") or {}
        ev_idents = set(ev.get("identity_set") or set())
        ev_shingles = set(ev.get("body_shingles") or set())

        id_hit = bool(seed.source_identity and seed.source_identity in ev_idents)
        anchor_hit = bool(
            (seed_series and seed_series == (ev_anchors.get("series_key") or ev.get("series_key")))
            or (seed_ops and (seed_ops & set(ev_anchors.get("operations") or [])))
            or (seed_rare and (seed_rare & set(ev_anchors.get("rare_ids") or [])))
        )
        shingle_hit = bool(seed_shingles and ev_shingles and jaccard(seed_shingles, ev_shingles) >= 0.30)
        fts_or_sem_hit = bool(fts_hits and ev["event_id"] in fts_hits)
        ent_ev = set(ev.get("entity_set") or set())
        ent_hit = bool(ent_ev & ent_seed)
        title_jac = jaccard(seed.token_set, event_token_set(ev))
        same_pub = bool(pub_norm) and pub_norm in (ev.get("publisher_set") or set())
        batch_near = bool(
            same_pub and ref_time and best_time
            and abs((ref_time - best_time).total_seconds()) <= 7200
            and title_jac >= 0.14
        )

        if not (
            id_hit
            or anchor_hit
            or shingle_hit
            or fts_or_sem_hit
            or ent_hit
            or ev.get("entity_key") == seed.entity_key
            or title_jac >= 0.32
            or (same_pub and title_jac >= 0.18)
            or batch_near
        ):
            continue
        out.append(score_pair(seed, ev))

    out.sort(key=lambda c: -c.score)
    if out:
        return out[:limit]
    return coarse_candidates(seed, events, limit=limit)


def coarse_candidates(seed: EventSeed, events: list[dict], *, limit: int = 8) -> list[Candidate]:
    window = TIME_WINDOW_DAYS.get(seed.event_type, 180)
    ref = seed.occurred_at or seed.published_at
    org_norm = {norm_text(x) for k in ("organizations", "products")
                for x in (seed.entities.get(k) or [])}
    pub_norm = norm_text(seed.publisher) if seed.publisher else ""
    topic_norm = {norm_text(t) for t in seed.topic_tags}
    out: list[Candidate] = []
    for ev in events:
        if ev.get("merged_into"):
            continue
        ev_time = ev.get("last_evidence_at") or ev.get("occurred_at") or ev.get("first_reported_at")
        same_org = bool(org_norm & set(ev.get("entity_set") or set()))
        same_pub = bool(pub_norm) and pub_norm in (ev.get("publisher_set") or set())
        same_topic = bool(topic_norm & set(ev.get("topic_norm") or set()))
        if not (same_org or same_pub or same_topic):
            continue
        title_sim = jaccard(seed.token_set, event_token_set(ev))
        if same_pub and not same_org and not same_topic and title_sim < 0.16:
            continue
        if ref and ev_time:
            gap = abs((ref - ev_time).total_seconds()) / 86400.0
            if gap > window:
                continue
        c = score_pair(seed, ev)
        c.parts["coarse_org"] = 1.0 if same_org else 0.0
        c.parts["coarse_pub"] = 1.0 if same_pub else 0.0
        c.parts["coarse_topic"] = 1.0 if same_topic else 0.0
        out.append(c)
    out.sort(key=lambda x: -x.score)
    return out[:limit]


SEM_DUP = 0.92
SEM_NEAR = 0.80


def semantic_rescore(seed: EventSeed, cands: list[Candidate], events_by_id: dict,
                     *, topn: int = 5) -> dict:
    """用多语言向量给候选重排（结合标题与摘要，严守硬边界，绝不单靠语义自动错并同仓储不同条目）。"""
    info = {"used": False, "model": None, "boosted": 0, "sims": {},
            "boundary_skipped": 0, "semantic_only": 0}
    if not cands:
        return info
    try:
        from . import embedding as emb
        if not emb.available():
            return info
        seed_txt = " ".join([
            seed.title_zh or "", seed.title_original or "", (seed.summary or "")[:240]
        ]).strip()[:420]
        texts = [seed_txt]
        for c in cands[:topn]:
            ev = events_by_id.get(c.event_id) or {}
            texts.append(" ".join([
                ev.get("title_zh") or "", ev.get("title_original") or "",
                (ev.get("summary") or "")[:240],
            ]).strip()[:420])
        vecs = emb.encode_texts(texts)
        if vecs is None or len(vecs) == 0:
            return info
        base = vecs[0]
        info["used"] = True
        info["model"] = emb.model_name()
        for i, c in enumerate(cands[:topn], start=1):
            sim = float(sum(float(a) * float(b) for a, b in zip(base, vecs[i])))
            info["sims"][c.event_id] = round(sim, 4)
            c.parts["semantic"] = sim
            if c.parts.get("boundary") or c.parts.get("object_slot"):
                info["boundary_skipped"] += 1
                c.reason = (c.reason + "；语义相似(%.2f)但命中版本/周期/编号/对象槽硬边界，不合并"
                            % sim)[:400]
                continue
            # 自动合并档必须有强词面或正文指纹支撑（防止仅凭 entity=1.0 + 模板句把同机构不同事项自动合并）
            strong_corroboration = (
                c.parts.get("title_rule", 0) >= 1.0
                or c.parts.get("joint_or_mirror_body", 0) >= 1.0
                or c.parts.get("companion_pkg", 0) >= 1.0
                or c.parts.get("batch_rule", 0) >= 1.0
                or c.parts.get("raw_title", 0) >= 0.65
                or c.parts.get("body_shingle", 0) >= 0.45
            )
            if sim >= SEM_DUP and strong_corroboration:
                c.score = max(c.score, 0.82)
                c.reason = (c.reason + "；语义高度一致(%.2f)" % sim)[:400]
                info["boosted"] += 1
            elif sim >= SEM_DUP:
                c.score = min(max(c.score, JUDGE_LOW + 0.04), AUTO_SAME - 0.02)
                c.parts["semantic_only"] = 1.0
                c.reason = (c.reason + "；语义极高(%.2f)交模型做边界甄别" % sim)[:400]
                info["semantic_only"] += 1
                info["boosted"] += 1
            elif sim >= SEM_NEAR and c.score < JUDGE_LOW:
                c.score = max(c.score, JUDGE_LOW + 0.02)
                c.reason = (c.reason + "；语义接近(%.2f)交模型确认" % sim)[:400]
                info["boosted"] += 1
        cands.sort(key=lambda x: -x.score)
    except Exception as e:  # noqa: BLE001
        info["error"] = str(e)[:160]
    return info


def classify_score(score: float) -> str:
    if score >= AUTO_SAME:
        return "AUTO_SAME"
    if score >= JUDGE_LOW:
        return "NEED_JUDGE"
    return "NO_LINK"


def bucket_of(score: float) -> str:
    if score >= 0.9:
        return "0.9-1.0"
    if score >= 0.74:
        return "0.74-0.9"
    if score >= 0.6:
        return "0.6-0.74"
    if score >= 0.42:
        return "0.42-0.6"
    return "0-0.42"
