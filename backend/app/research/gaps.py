"""
research/gaps.py —— 信息缺口识别与按 gap_id 精确更新状态机（任务书 §08 / v0.4.2 §7.2）

不是把标题丢给搜索引擎，而是先**分析事件档案**再决定找什么：
  已知事实 / 现有证据 / 来源结构 / 时间线 / 参与方 / 争议 / 未核实主张 / 用户关注点
→ 识别 11 类缺口 → 排序 → 记录状态机。

缺口状态严格区分"没搜到"与"不存在"：
  OPEN → SEARCHING → PARTIALLY_RESOLVED / RESOLVED / CONFLICT_REMAINS /
  NOT_PUBLICLY_AVAILABLE / ACCESS_RESTRICTED / UNRESOLVABLE_WITHIN_BUDGET
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json

from sqlalchemy import select

from ..db import raw_connect, session_scope
from ..research_models import ResearchGap
from . import dossier_helpers as dh

GAP_TYPES = {
    "MISSING_PRIMARY_SOURCE": "缺少原始来源",
    "MISSING_DATE": "缺少准确时间",
    "MISSING_DETAIL": "缺少关键事实",
    "MISSING_DOCUMENT": "缺少完整原始文件",
    "MISSING_INDEPENDENT_EVIDENCE": "缺少独立证据",
    "CONFLICTING_CLAIMS": "不同来源说法冲突",
    "UNCERTAIN_STATUS": "事件状态不明确",
    "MISSING_FOLLOWUP": "缺少后续进展",
    "MISSING_ACTOR_RESPONSE": "缺少重要参与方回应",
    "MISSING_IMPACT_EVIDENCE": "缺少实际影响证据",
    "COVERAGE_GAP": "信息源覆盖不足",
    "MISSING_METRIC": "缺少关键量化指标",
}

GAP_STATUS = ("OPEN", "SEARCHING", "PARTIALLY_RESOLVED", "RESOLVED", "CONFLICT_REMAINS",
              "NOT_PUBLICLY_AVAILABLE", "ACCESS_RESTRICTED", "UNRESOLVABLE_WITHIN_BUDGET")

# 缺口 → 建议搜什么（用于生成查询与判断"该找谁"）
GAP_QUERY_HINTS = {
    "MISSING_PRIMARY_SOURCE": ["official announcement", "press release", "官方公告", "原文"],
    "MISSING_DATE": ["effective date", "implementation timeline", "生效时间", "发布日期"],
    "MISSING_DETAIL": ["full text", "specification", "details", "全文", "细则"],
    "MISSING_DOCUMENT": ["PDF", "white paper", "report pdf", "文件全文"],
    "MISSING_INDEPENDENT_EVIDENCE": ["independent analysis", "third-party review", "独立评测"],
    "CONFLICTING_CLAIMS": ["fact check", "correction", "澄清", "更正"],
    "UNCERTAIN_STATUS": ["status update", "latest", "进展"],
    "MISSING_FOLLOWUP": ["follow-up", "update", "后续", "最新进展"],
    "MISSING_ACTOR_RESPONSE": ["response", "statement", "回应", "声明"],
    "MISSING_IMPACT_EVIDENCE": ["impact", "data", "影响", "实际数据"],
    "COVERAGE_GAP": ["site search", "official statistics", "行业报告"],
    "MISSING_METRIC": ["statistics", "numbers", "benchmark", "关键数据"],
}


def _gid(event_id: str, gtype: str, key: str) -> str:
    return "GP" + hashlib.sha1(("%s|%s|%s" % (event_id, gtype, key)).encode("utf-8")
                               ).hexdigest()[:18]


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def analyze_event(event_id: str) -> list[dict]:
    """规则化识别缺口（确定性、可审计），返回候选缺口列表"""
    d = dh.build(event_id)
    if not d:
        return []
    gaps: list[dict] = []

    def add(gtype: str, desc: str, why: str, *, key: str, evidence: list | None = None,
            priority: int = 3, expected: list | None = None) -> None:
        gaps.append({"gap_id": _gid(event_id, gtype, key), "gap_type": gtype,
                     "description": desc, "why_matters": why, "key": key,
                     "existing_evidence": evidence or [], "priority": priority,
                     "expected_sources": expected or []})

    arts = d.get("articles") or []
    roles = {a.get("relation_type") for a in arts}
    primary_n = sum(1 for a in arts if a.get("relation_type") == "PRIMARY")
    identities = d.get("independent_source_count")
    if identities is None:
        identities = d.get("independent_identity_count") or 0

    # 1) 原始来源
    if primary_n == 0 or not ({"PRIMARY"} & roles):
        add("MISSING_PRIMARY_SOURCE",
            "事件目前只有二次报道/转载，没有定位到原始发布材料",
            "没有原始材料就无法核实细节，也无法判断转述是否失真",
            key="no_primary", priority=1,
            evidence=[a["article_id"] for a in arts[:3]],
            expected=[e["name"] for e in (d.get("overview", {}).get("entities") or [])
                      if e.get("is_primary")][:3])

    # 2) 时间
    if (d.get("occurred_precision") or "UNKNOWN") == "UNKNOWN":
        add("MISSING_DATE", "事件发生时间未知（原文未给出可核实日期）",
            "时间未知会导致时间线不可信，也无法判断是否为历史材料",
            key="no_date", priority=2,
            evidence=[a["article_id"] for a in arts[:3]])

    # 3) 独立证据
    if identities < 2:
        add("MISSING_INDEPENDENT_EVIDENCE",
            "只有 %d 个独立来源，缺少第二方独立证据" % identities,
            "单一来源无法交叉验证，主张可能只是某一方的说法",
            key="no_independent", priority=1,
            evidence=[a["article_id"] for a in arts[:3]])

    # 4) 冲突
    disputed = [c for c in (d.get("other_claims") or []) if c.get("status") == "DISPUTED"]
    if disputed:
        add("CONFLICTING_CLAIMS",
            "存在 %d 条互相冲突的主张" % len(disputed),
            "冲突说明至少有一方说法不准确，需要更多证据裁决",
            key="conflict:%s" % ",".join(str(c["claim_id"]) for c in disputed[:3]),
            priority=1, evidence=[a["article_id"] for a in arts[:3]])

    # 5) 未核实主张
    unverified = [c for c in (d.get("other_claims") or [])
                  if c.get("status") in ("SOURCE_CLAIM", "INSUFFICIENT_EVIDENCE")]
    if unverified:
        add("MISSING_DETAIL",
            "有 %d 条主张仅单一来源陈述，缺少细节或第三方佐证" % len(unverified),
            "重要数字/决定若只有一方陈述，容易成为错误事实",
            key="unverified:%s" % ",".join(str(c["claim_id"]) for c in unverified[:3]),
            priority=2, evidence=[a["article_id"] for a in arts[:3]])

    # 6) 后续进展
    last_upd = d.get("last_material_update_at")
    if not last_upd or (d.get("material_update_count") or 0) == 0:
        add("MISSING_FOLLOWUP", "事件尚无记录到的实质后续进展",
            "政策/产品/研究类事件通常都有后续（实施、评测、修订）",
            key="followup", priority=3,
            evidence=[a["article_id"] for a in arts[:2]])

    # 7) 参与方回应
    ents = (d.get("overview") or {}).get("entities") or []
    if len(ents) >= 2 and not any(c.get("claimant") for c in (d.get("facts") or [])):
        add("MISSING_ACTOR_RESPONSE", "重要参与方未见到直接表态",
            "多参与方事件若无直接陈述，容易只看到单边转述",
            key="actor_response", priority=3,
            expected=[e["name"] for e in ents[:3]])

    # 8) 影响证据
    if not (d.get("impact") or {}).get("actual"):
        add("MISSING_IMPACT_EVIDENCE", "尚未见到已发生的实际影响证据",
            "把推断当事实是最常见的错误，需要实际数据支撑",
            key="impact", priority=4)

    # 9) 状态不明确
    if (d.get("event_status") or "") in ("EMERGING", "MONITORING"):
        add("UNCERTAIN_STATUS", "事件当前状态（是否已生效/已结束）不明确",
            "状态不明会影响重要性与关注提醒的判断",
            key="status", priority=4)

    # 10) 文件
    if not any((a.get("content_type") or "").lower() in ("pdf", "report") for a in arts):
        add("MISSING_DOCUMENT", "缺少可下载的原始文件（PDF/报告/数据集）",
            "完整文件是核查数字与条款的前提",
            key="document", priority=4)

    return gaps


def upsert_gaps(event_id: str, gaps: list[dict]) -> dict:
    """写库（幂等：同一 gap_id 只保留一条，不覆盖已解决状态）"""
    created = updated = 0
    with session_scope() as s:
        for g in gaps:
            row = s.execute(select(ResearchGap).where(ResearchGap.gap_id == g["gap_id"])
                            ).scalars().first()
            if row is None:
                row = ResearchGap(gap_id=g["gap_id"], event_id=event_id,
                                  gap_type=g["gap_type"], description=g["description"],
                                  why_matters=g["why_matters"], priority=g["priority"],
                                  existing_evidence=g.get("existing_evidence"),
                                  expected_sources=g.get("expected_sources"),
                                  status="OPEN", attempts=[], created_at=_now(),
                                  updated_at=_now())
                s.add(row)
                created += 1
            else:
                row.description = g["description"]
                row.why_matters = g["why_matters"]
                row.priority = g["priority"]
                row.updated_at = _now()
                updated += 1
    return {"created": created, "updated": updated}


def open_gaps(event_id: str | None = None, *, limit: int = 50,
              statuses: tuple = ("OPEN", "SEARCHING", "PARTIALLY_RESOLVED")) -> list[dict]:
    con = raw_connect()
    try:
        sql = ("SELECT * FROM research_gaps WHERE status IN (%s)"
               % ",".join("?" * len(statuses)))
        params: list = list(statuses)
        if event_id:
            sql += " AND event_id = ?"
            params.append(event_id)
        sql += " ORDER BY priority ASC, id ASC LIMIT %d" % int(limit)
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def mark(gap_id: str, status: str, *, note: str | None = None,
         article_id: int | None = None, attempt: dict | None = None,
         resolution_detail: dict | str | None = None,
         status_reason: str | None = None) -> dict:
    """按唯一 `gap_id` 更新缺口状态及审计证据（永不按 gap_type 批量改写）。"""
    if status not in GAP_STATUS:
        return {"ok": False, "error": "BAD_STATUS"}
    with session_scope() as s:
        g = s.execute(select(ResearchGap).where(ResearchGap.gap_id == gap_id)).scalars().first()
        if g is None:
            return {"ok": False, "error": "NOT_FOUND"}
        g.status = status
        g.updated_at = _now()
        if note:
            g.resolution_note = note[:2000]
        if article_id:
            aid_int = int(article_id)
            g.resolved_by_article_id = aid_int
            ev_ids: list[int] = []
            if g.evidence_article_ids:
                try:
                    parsed_ev = json.loads(g.evidence_article_ids)
                    if isinstance(parsed_ev, list):
                        ev_ids = [int(x) for x in parsed_ev if str(x).isdigit()]
                except Exception:  # noqa: BLE001
                    ev_ids = []
            if aid_int not in ev_ids:
                ev_ids.append(aid_int)
            g.evidence_article_ids = json.dumps(ev_ids)
        if resolution_detail is not None:
            if isinstance(resolution_detail, dict):
                g.resolution_detail = json.dumps(resolution_detail, ensure_ascii=False)[:4000]
            else:
                g.resolution_detail = str(resolution_detail)[:4000]
        if status_reason is not None:
            g.status_reason = str(status_reason)[:400]
        if attempt:
            raw = g.attempts
            if isinstance(raw, list):
                atts = list(raw)
            elif isinstance(raw, str):
                try:
                    parsed = json.loads(raw)
                    atts = list(parsed) if isinstance(parsed, list) else []
                except Exception:  # noqa: BLE001
                    atts = []
            else:
                atts = []
            atts.append({**attempt, "at": _now().isoformat()})
            g.attempts = atts[-20:]
        if status in ("SEARCHING",):
            g.last_searched_at = _now()
    return {"ok": True, "gap_id": gap_id, "status": status}


def ensure_for_events(event_ids: list[str]) -> dict:
    total_c = total_u = 0
    for eid in event_ids:
        g = analyze_event(eid)
        r = upsert_gaps(eid, g)
        total_c += r["created"]
        total_u += r["updated"]
    return {"events": len(event_ids), "created": total_c, "updated": total_u}


def stats() -> dict:
    con = raw_connect()
    try:
        rows = con.execute("SELECT gap_type, status, COUNT(*) FROM research_gaps "
                           "GROUP BY 1,2").fetchall()
        by_type: dict[str, int] = {}
        by_status: dict[str, int] = {}
        for t, st, n in rows:
            by_type[t] = by_type.get(t, 0) + n
            by_status[st] = by_status.get(st, 0) + n
        total = sum(by_status.values())
        resolved = by_status.get("RESOLVED", 0)
        partial = by_status.get("PARTIALLY_RESOLVED", 0)
        return {"total": total, "by_type": by_type, "by_status": by_status,
                "resolved": resolved, "partial": partial,
                "solvable_denominator": total - by_status.get("NOT_PUBLICLY_AVAILABLE", 0)
                - by_status.get("ACCESS_RESTRICTED", 0),
                "resolution_rate": round((resolved + partial) / total, 3) if total else None}
    finally:
        con.close()
