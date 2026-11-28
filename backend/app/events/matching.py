"""
events/matching.py —— 候选召回与相似度计算（聚类第 1、2 阶段，纯本地、零模型成本）

针对任务书 §08/§10 的要求：
  · 不做全库两两比较：先用 FTS5 + 实体/键 + 类型 + 时间窗把候选压到 ≤20 条；
  · 类型不同基本不合并（同机构不同事件、同主题不同事件）；
  · 时间窗口按事件类型动态变化（产品发布 45 天，政策 400 天，科研 900 天）；
  · 所有分数都可解释（每个分量单独返回）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from .core import (EventSeed, TIME_WINDOW_DAYS, jaccard, norm_text, overlap_ratio,
                   tokens)

# 分数阈值（保守策略：宁可漏合并，不要错合并）
AUTO_SAME = 0.74          # ≥ 自动判定同一事件
# 批量发布规则：同一机构在同一批次里发布的多份材料（数据集分省/分类型导出、政策配套文件）
# 标题高度相似 + 同类型 + 3 天内 → 规则直接合并，不额外花模型钱。
BATCH_TITLE = 0.60
BATCH_DAYS = 3
# 版本系列规则：同一发布者在同一版本号下的多篇材料（发布周系列文章、公告+说明+FAQ）
# 注意：**版本号不同不算**（这正是"同产品不同版本"必须分开的情形）。
VERSION_DAYS = 30
JUDGE_LOW = 0.42          # 0.42–0.74 交给模型判断
ECHO_TITLE = 0.90         # 标题几乎一致 → 转载/回声

# 权重（可解释）
W_TITLE, W_ENTITY, W_TIME, W_NUMBER, W_TOPIC = 0.34, 0.26, 0.16, 0.14, 0.10


@dataclass
class Candidate:
    event_id: str
    score: float
    parts: dict = field(default_factory=dict)
    reason: str = ""

    def as_dict(self) -> dict:
        return {"event_id": self.event_id, "score": round(self.score, 4),
                "parts": {k: round(v, 4) for k, v in self.parts.items()},
                "reason": self.reason}


def _time_score(a: datetime | None, b: datetime | None, window_days: int) -> float:
    """时间接近度：同一事件类型窗口内线性衰减；任一未知给中性 0.3（不因缺时间而错杀）"""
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


def score_pair(seed: EventSeed, event: dict) -> Candidate:
    """对 (新文章种子, 既有事件) 打分

    event 需要包含：event_id / event_type / title_zh / occurred_at / entities / token_set /
    numbers / topic_tags
    """
    etype_event = event.get("event_type") or "OTHER"
    type_same = (etype_event == seed.event_type)
    window = TIME_WINDOW_DAYS.get(seed.event_type, 180)

    title_sim = jaccard(seed.token_set, event.get("token_set") or set())
    ent_seed = set()
    for k in ("organizations", "products", "regulations"):
        ent_seed.update(norm_text(x) for x in (seed.entities.get(k) or []))
    ent_ev = set(event.get("entity_set") or set())
    ent_sim = overlap_ratio(ent_seed, ent_ev) if (ent_seed and ent_ev) else 0.0

    t_sim = _time_score(seed.occurred_at or seed.published_at,
                        event.get("occurred_at") or event.get("first_reported_at"), window)
    num_sim = _number_score(seed.numbers, event.get("numbers") or [])
    topic_sim = overlap_ratio({norm_text(t) for t in seed.topic_tags},
                              {norm_text(t) for t in (event.get("topic_tags") or [])}
                              ) if seed.topic_tags and event.get("topic_tags") else 0.0

    raw = (W_TITLE * title_sim + W_ENTITY * ent_sim + W_TIME * t_sim +
           W_NUMBER * num_sim + W_TOPIC * topic_sim)

    parts = {"title": title_sim, "entity": ent_sim, "time": t_sim,
             "numbers": num_sim, "topic": topic_sim,
             "same_type": 1.0 if type_same else 0.0}
    reasons = []

    # 批量发布：同发布者 + 同类型 + 标题高度接近 + 时间很近
    same_pub = bool(seed.publisher) and norm_text(seed.publisher) in (
        event.get("publisher_set") or set())
    gap_days = None
    a_t = seed.occurred_at or seed.published_at
    b_t = event.get("occurred_at") or event.get("first_reported_at")
    if a_t and b_t:
        gap_days = abs((a_t - b_t).total_seconds()) / 86400.0
    # 版本系列：同发布者 + 同版本号 + 30 天内（相对"最新一条证据"）→ 同一发布系列。
    # 不受事件类型不一致影响：类型是按标题关键词猜的，版本号是硬标识，后者更可靠。
    ev_last = event.get("last_evidence_at") or event.get("first_reported_at")
    gap_series = None
    if a_t and ev_last:
        gap_series = abs((a_t - ev_last).total_seconds()) / 86400.0
    if same_pub and gap_series is not None and gap_series <= VERSION_DAYS:
        va = versions_in(seed.title_zh) | versions_in(seed.title_original)
        vb = versions_in(event.get("title_zh")) | versions_in(event.get("title_original"))
        if va and vb and (va & vb) and not period_conflict(
                seed.title_original or seed.title_zh,
                event.get("title_original") or event.get("title_zh")):
            parts["version_rule"] = 1.0
            reasons.append("同一版本号 %s 的系列材料（需模型确认是否同一事件）"
                           % ",".join(sorted(va & vb))[:20])
            # 只推进到"交模型判断"带：同一版本号不代表同一条发布，
            # 各特性公告往往是各自独立的事件（错合并代价更高）。
            return Candidate(event_id=event["event_id"], score=max(raw, 0.66), parts=parts,
                             reason="；".join(reasons))

    # 标题几乎完全一致：同一篇新闻稿/同一条公告（含不同信源转载、不同语言镜像）
    if title_sim >= ECHO_TITLE and not version_conflict(
            seed.title_original or seed.title_zh,
            event.get("title_original") or event.get("title_zh")) and not period_conflict(
            seed.title_original or seed.title_zh,
            event.get("title_original") or event.get("title_zh")):
        parts["title_rule"] = 1.0
        reasons.append("标题几乎完全一致（%.2f）" % title_sim)
        return Candidate(event_id=event["event_id"], score=max(raw, 0.86), parts=parts,
                         reason="；".join(reasons))

    core_sim = jaccard(tokens(_core_title(seed.title_original or seed.title_zh)),
                       tokens(_core_title(event.get("title_original") or
                                          event.get("title_zh"))))
    if type_same and same_pub and title_sim >= BATCH_TITLE and core_sim >= 0.85 and \
            not period_conflict(seed.title_original or seed.title_zh,
                                event.get("title_original") or event.get("title_zh")) and \
            not version_conflict(seed.title_original or seed.title_zh,
                                 event.get("title_original") or event.get("title_zh")) and \
            (gap_series is None or gap_series <= BATCH_DAYS + 2):
        parts["batch_rule"] = 1.0
        reasons.append("批量发布规则：同一发布者 %.3f 天内标题相似 %.2f" % (
            gap_days if gap_days is not None else -1, title_sim))
        return Candidate(event_id=event["event_id"], score=max(raw, 0.80), parts=parts,
                         reason="；".join(reasons))

    if not type_same:
        # 类型不同：即使字面像也大幅降权（同机构不同事件 / 同主题不同事件）
        raw *= 0.35
        reasons.append("事件类型不同（%s vs %s）已降权" % (seed.event_type, etype_event))
        if ent_sim < 0.5:
            raw *= 0.6
            reasons.append("主体重合度不足，进一步降权")

    if ent_sim >= 0.5:
        reasons.append("主体重合 %.2f" % ent_sim)
    if title_sim >= 0.5:
        reasons.append("标题相似 %.2f" % title_sim)
    if t_sim == 0.0:
        reasons.append("超出该类型时间窗（%d 天）" % window)

    return Candidate(event_id=event["event_id"], score=raw, parts=parts,
                     reason="；".join(reasons) or "综合相似度 %.2f" % raw)


def is_echo(seed: EventSeed, candidate_title: str, candidate_publisher: str | None) -> bool:
    """转载/回声判定：标题几乎一致 → 不是"新事件"，也不是实质进展"""
    a = jaccard(seed.token_set, tokens(candidate_title))
    return a >= ECHO_TITLE


def recall_candidates(seed: EventSeed, events: list[dict], *,
                      limit: int = 20, fts_hits: set[str] | None = None) -> list[Candidate]:
    """候选召回：先按类型/时间/主体/词面筛，再打分排序取前 N"""
    window = TIME_WINDOW_DAYS.get(seed.event_type, 180)
    ref_time = seed.occurred_at or seed.published_at
    out: list[Candidate] = []
    for ev in events:
        if ev.get("merged_into"):
            continue
        # 类型硬门槛：只允许"同类型"或"主体高度重合"的跨类型候选
        if ev.get("event_type") != seed.event_type:
            ent_ev = set(ev.get("entity_set") or set())
            ent_seed = {norm_text(x) for k in ("organizations", "products")
                        for x in (seed.entities.get(k) or [])}
            if not (ent_ev & ent_seed):
                continue
        # 时间窗硬门槛（未知时间不拦）
        ev_time = ev.get("occurred_at") or ev.get("first_reported_at")
        if ref_time and ev_time:
            gap = abs((ref_time - ev_time).total_seconds()) / 86400.0
            if gap > window * 1.5:
                continue
        # 词面/键快速筛：FTS 命中、主体重合、或 entity_key 相同
        ent_ev = set(ev.get("entity_set") or set())
        ent_seed = {norm_text(x) for k in ("organizations", "products", "regulations")
                    for x in (seed.entities.get(k) or [])}
        title_jac = jaccard(seed.token_set, event_token_set(ev))
        same_pub = bool(seed.publisher) and \
            norm_text(seed.publisher) in (ev.get("publisher_set") or set()) and \
            title_jac >= 0.18
        quick = (bool(fts_hits and ev["event_id"] in fts_hits)
                 or bool(ent_ev & ent_seed)
                 or ev.get("entity_key") == seed.entity_key
                 or title_jac >= 0.55                      # 标题高度重合即可召回
                 or (same_pub and ev.get("event_type") == seed.event_type))
        if not quick:
            continue
        out.append(score_pair(seed, ev))
    out.sort(key=lambda c: -c.score)
    if out:
        return out[:limit]
    # 没有字面/实体命中时，退回粗粒度候选（同一机构/发布者/主题 + 同类型 + 时间窗）
    return coarse_candidates(seed, events, limit=limit)


# 只做"完整版本"比较：3.7.0 与 3.7.0-beta.0 是两个不同发布；1.99.1 与 1.99.0 也不同。
_VERSION_RE = __import__("re").compile(
    r"\bv?(\d+(?:\.\d+)+(?:[-.](?:alpha|beta|rc|pre|dev|milestone|m)\d*)?)\b", re.I)


def versions_in(text: str | None) -> set[str]:
    """从标题里抽出**完整**版本号（v1.37 / 2.6.0 / 1.99.1 / 3.7.0-beta.0）"""
    return {v.lower() for v in _VERSION_RE.findall(text or "")}


_MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|"
           "december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec")
_PERIOD_RE = __import__("re").compile(
    r"\b(20\d{2})\b|\b(" + _MONTHS + r")\b|\bq([1-4])\b|\b(\d{1,2})\s*月|\b季度\b|"
    r"\b(h1|h2)\b|\b(spring|summer|autumn|fall|winter)\b", re.I)


def period_tokens(text: str | None) -> set[str]:
    """抽取"周期"标记（年份/月份/季度/半年/季节）。

    同一指标的不同月份**不是同一事件**（任务书 §10 明确点出的坑）。
    """
    out: set[str] = set()
    for m in _PERIOD_RE.finditer(text or ""):
        v = [g for g in m.groups() if g]
        if v:
            out.add(v[0].lower())
    return out


def version_conflict(a: str | None, b: str | None) -> bool:
    """两边都写了版本号但版本不同 → 属于不同版本，禁止合并（同产品不同版本）"""
    va, vb = versions_in(a), versions_in(b)
    return bool(va and vb and not (va & vb))


def period_conflict(a: str | None, b: str | None) -> bool:
    """两边都带周期标记但标记不同 → 属于不同周期，禁止合并"""
    pa, pb = period_tokens(a), period_tokens(b)
    return bool(pa and pb and pa != pb)


def _core_title(text: str | None) -> str:
    """去掉数字与周期词后的"核心标题"，用于判断是不是同一类文件而不是同一份文件"""
    t = (text or "").lower()
    t = _PERIOD_RE.sub(" ", t)
    t = __import__("re").sub(r"\d+(?:\.\d+)*", " ", t)
    t = __import__("re").sub(r"[^a-z\u4e00-\u9fff]+", " ", t)
    return " ".join(t.split())


def event_token_set(ev: dict) -> set[str]:
    ts = ev.get("token_set")
    return ts if isinstance(ts, set) else set(ts or [])


def coarse_candidates(seed: EventSeed, events: list[dict], *, limit: int = 6) -> list[Candidate]:
    """粗粒度候选：类型相同 + (主体相同 或 发布者相同 或 主题相同) + 时间窗内

    这是"同一机构多份文件同属一个事件"的主要召回通道；
    跨类型不在此召回（避免'同机构不同事件'被硬凑到一起）。
    """
    window = TIME_WINDOW_DAYS.get(seed.event_type, 180)
    ref = seed.occurred_at or seed.published_at
    org_norm = {norm_text(x) for k in ("organizations", "products")
                for x in (seed.entities.get(k) or [])}
    pub_norm = norm_text(seed.publisher) if seed.publisher else ""
    topic_norm = {norm_text(t) for t in seed.topic_tags}
    out: list[Candidate] = []
    for ev in events:
        if ev.get("merged_into") or ev.get("event_type") != seed.event_type:
            continue
        ev_time = ev.get("occurred_at") or ev.get("first_reported_at")
        same_org = bool(org_norm & set(ev.get("entity_set") or set()))
        same_pub = bool(pub_norm) and pub_norm in (ev.get("publisher_set") or set())
        same_topic = bool(topic_norm & set(ev.get("topic_norm") or set()))
        if not (same_org or same_pub or same_topic):
            continue
        title_sim = jaccard(seed.token_set, event_token_set(ev))
        # 只有"发布者相同"这一条线索时，必须有最低词面重合（否则只是同一个信息流里的两篇不同论文）
        if same_pub and not same_org and not same_topic and title_sim < 0.18:
            continue
        if ref and ev_time:
            gap = abs((ref - ev_time).total_seconds()) / 86400.0
            if gap > window:
                continue
        c = score_pair(seed, ev)
        # 粗召回的分数加上"主体/发布者一致"的解释，但不人为抬高到自动合并线以上
        c.parts["coarse_org"] = 1.0 if same_org else 0.0
        c.parts["coarse_pub"] = 1.0 if same_pub else 0.0
        c.parts["coarse_topic"] = 1.0 if same_topic else 0.0
        reasons = [c.reason] if c.reason else []
        if same_org:
            reasons.append("同一主体")
        if same_pub:
            reasons.append("同一发布机构")
        if same_topic:
            reasons.append("同一主题")
        c.reason = "；".join(reasons)
        out.append(c)
    out.sort(key=lambda x: -x.score)
    return out[:limit]


# 语义（Embedding）阈值：仅作"第三路信号"，不替换规则
SEM_DUP = 0.90       # 余弦 ≥0.90 → 几乎同一条内容（跨语言/改写转载）
SEM_NEAR = 0.78      # ≥0.78 → 值得让模型判定


def semantic_rescore(seed: EventSeed, cands: list[Candidate], events_by_id: dict,
                     *, topn: int = 3) -> dict:
    """用多语言向量给候选重排（可选；模型不可用时原样返回）

    只影响"分数带"：把语义高度相似的候选推进判定带/自动合并带，
    不改变规则已经给出的强信号（版本/批量/标题规则保持优先）。
    """
    info = {"used": False, "model": None, "boosted": 0, "sims": {}}
    if not cands:
        return info
    try:
        from . import embedding as emb
        if not emb.available():
            return info
        texts = [((seed.title_zh or "") + " " + (seed.title_original or ""))[:300]]
        for c in cands[:topn]:
            ev = events_by_id.get(c.event_id) or {}
            texts.append(((ev.get("title_zh") or "") + " " +
                          (ev.get("title_original") or ""))[:300])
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
            if sim >= SEM_DUP:
                c.score = max(c.score, 0.82)
                c.reason = (c.reason + "；语义几乎一致(%.2f)" % sim)[:400]
                info["boosted"] += 1
            elif sim >= SEM_NEAR and c.score < JUDGE_LOW:
                c.score = max(c.score, JUDGE_LOW + 0.02)
                c.reason = (c.reason + "；语义接近(%.2f)" % sim)[:400]
                info["boosted"] += 1
        cands.sort(key=lambda x: -x.score)
    except Exception as e:  # noqa: BLE001 —— 语义信号永远不能影响主流程
        info["error"] = str(e)[:160]
    return info


def classify_score(score: float) -> str:
    """分数 → 处置建议（第 3 阶段是否需要模型介入）"""
    if score >= AUTO_SAME:
        return "AUTO_SAME"
    if score >= JUDGE_LOW:
        return "NEED_JUDGE"
    return "NO_LINK"


def bucket_of(score: float) -> str:
    """用于评测时统计分数分布"""
    if score >= 0.9:
        return "0.9-1.0"
    if score >= 0.74:
        return "0.74-0.9"
    if score >= 0.6:
        return "0.6-0.74"
    if score >= 0.42:
        return "0.42-0.6"
    return "0-0.42"
