"""
events/brief.py —— 事件级每日简报（§20 & v0.4.2 §7.8 时间语义修复）

组织单位是**事件**，不是文章。六个板块：
  今日新事件 / 重要事件新进展 / 分领域动态 / 我的关注 / 尚待确认 / 后续观察
硬性约束：
  1. 日期窗口统一按 `Asia/Shanghai` (`UTC+8`) 自然日计算并无损转换为与库表一致的 UTC naive 时间戳；
  2. 重复转载不算新进展；历史补采 (`BACKFILL`) 与发布日期未知 (`UNKNOWN_DATE`) 严禁进入今日新事件、
     重要新进展 (`top_changes`)、分领域动态或关注动态；
  3. 严禁在 `COALESCE(last_material_update_at, ...)` 中用 `created_at` 兜底把刚入库的旧文冒充当日变化。
"""
from __future__ import annotations

from ..material_migration import archive_document

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ..analysis import prompts
from ..analysis.client import (AiBudgetExceeded, AiCallError, AiNotConfigured, chat_json,
                               redact)
from ..db import raw_connect, session_scope
from ..models import DailyBrief

SHANGHAI_TZ = timezone(timedelta(hours=8))


def _tz_shanghai():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Asia/Shanghai")
    except Exception:  # noqa: BLE001
        return SHANGHAI_TZ


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _shanghai_window_utc_naive(day: str | None, window_hours: int = 24) -> tuple[datetime, datetime, str]:
    """把 `Asia/Shanghai` 的自然日 `YYYY-MM-DD` 结尾（次日 00:00+08:00）及向前 `window_hours`
    无损换算成 UTC naive `(start_utc, end_utc, day_str)`，与库内 UTC naive 时间戳严格对齐。
    """
    tz = _tz_shanghai()
    if day:
        try:
            d = datetime.strptime(day, "%Y-%m-%d")
        except ValueError:
            d = datetime.now(tz).replace(tzinfo=None)
    else:
        d = datetime.now(tz).replace(tzinfo=None)
    day_str = d.strftime("%Y-%m-%d")
    local_next_midnight = datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=tz) + timedelta(days=1)
    local_start = local_next_midnight - timedelta(hours=int(window_hours or 24))
    start_utc = local_start.astimezone(timezone.utc).replace(tzinfo=None)
    end_utc = local_next_midnight.astimezone(timezone.utc).replace(tzinfo=None)
    return start_utc, end_utc, day_str


def _rows(sql: str, params=()) -> list[dict]:
    con = raw_connect()
    try:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


_HAS_DATED_ARTICLE_SQL = """
EXISTS (
    SELECT 1 FROM event_articles ea
    JOIN articles a ON a.article_id = ea.article_id
    WHERE ea.event_id = e.event_id
      AND a.published_at IS NOT NULL
      AND COALESCE(a.time_state, '') NOT IN ('BACKFILL', 'UNKNOWN_DATE')
)
"""

_VALID_UPDATE_ARTICLE_SQL = """
(
    (u.source_article_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM articles sa
        WHERE sa.article_id = u.source_article_id
          AND sa.published_at IS NOT NULL
          AND COALESCE(sa.time_state, '') NOT IN ('BACKFILL', 'UNKNOWN_DATE')
    ))
    OR (u.source_article_id IS NULL AND NOT (
        COALESCE(u.occurred_precision, 'UNKNOWN') = 'UNKNOWN'
        AND u.occurred_at IS NULL
        AND u.reported_at IS NULL
    ))
)
"""


def collect_sections(day: str, *, window_hours: int = 24) -> dict:
    """按板块取真实数据（严格排除 UNKNOWN_DATE 与 BACKFILL 冒充当日动态）"""
    start_utc, end_utc, day_str = _shanghai_window_utc_naive(day, window_hours=window_hours)
    s_iso = start_utc.isoformat(sep=" ")
    e_iso = end_utc.isoformat(sep=" ")
    # 新事件要求其首篇/关联文章真实发布时间不能早于补采红线（窗口起点往前最多 72 小时）
    pub_floor_iso = (start_utc - timedelta(hours=72)).isoformat(sep=" ")

    new_events = _rows(f"""
        SELECT e.event_id, e.title_zh, e.summary, e.event_type, e.primary_domain,
               e.global_importance, e.significance_level, e.independent_source_count,
               e.primary_material_count, e.verified_evidence_count,
               e.article_count, e.first_reported_at, e.occurred_at, e.event_status
        FROM events e WHERE COALESCE(e.merged_into,'') = ''
          AND e.created_at >= ? AND e.created_at < ?
          AND COALESCE(e.global_importance,0) >= 40
          AND {_HAS_DATED_ARTICLE_SQL}
          AND COALESCE(e.first_reported_at, e.occurred_at) IS NOT NULL
          AND COALESCE(e.first_reported_at, e.occurred_at) >= ?
          AND NOT EXISTS (SELECT 1 FROM event_updates u WHERE u.event_id = e.event_id
                          AND u.is_backfill = 0 AND u.discovered_at < ?)
        ORDER BY COALESCE(e.global_importance,0) DESC LIMIT 12""",
                       (s_iso, e_iso, pub_floor_iso, s_iso))

    updates = _rows(f"""
        SELECT u.id AS update_id, u.event_id, u.title AS update_title, u.content,
               u.update_type, u.is_material, u.discovered_at, u.occurred_at,
               e.title_zh AS event_title, e.event_status, e.global_importance,
               e.primary_domain, e.independent_source_count
        FROM event_updates u JOIN events e ON e.event_id = u.event_id
        WHERE COALESCE(e.merged_into,'') = ''
          AND u.is_material = 1 AND COALESCE(u.is_backfill, 0) = 0
          AND u.discovered_at >= ? AND u.discovered_at < ?
          AND {_HAS_DATED_ARTICLE_SQL}
          AND {_VALID_UPDATE_ARTICLE_SQL}
        ORDER BY COALESCE(e.global_importance,0) DESC, u.discovered_at DESC LIMIT 20""",
                    (s_iso, e_iso))

    by_domain = _rows(f"""
        SELECT COALESCE(e.primary_domain,'未分类') AS domain, COUNT(*) AS n,
               SUM(CASE WHEN e.significance_level IN ('S','A') THEN 1 ELSE 0 END) AS high
        FROM events e WHERE COALESCE(e.merged_into,'') = ''
          AND {_HAS_DATED_ARTICLE_SQL}
          AND COALESCE(e.last_material_update_at, e.first_reported_at, e.occurred_at) >= ?
          AND COALESCE(e.last_material_update_at, e.first_reported_at, e.occurred_at) < ?
        GROUP BY 1 ORDER BY n DESC""", (s_iso, e_iso))

    personal = _rows(f"""
        SELECT e.event_id, e.title_zh, e.event_status, e.global_importance,
               e.last_material_update_at,
               (SELECT u.title FROM event_updates u
                 WHERE u.event_id = e.event_id
                   AND u.is_material = 1 AND COALESCE(u.is_backfill, 0) = 0
                   AND {_VALID_UPDATE_ARTICLE_SQL}
                 ORDER BY u.discovered_at DESC LIMIT 1) AS last_update
        FROM events e JOIN user_event_state st ON st.event_id = e.event_id AND st.following = 1
        WHERE COALESCE(e.merged_into,'') = ''
          AND {_HAS_DATED_ARTICLE_SQL}
          AND COALESCE(e.last_material_update_at, e.first_reported_at) >= ?
          AND COALESCE(e.last_material_update_at, e.first_reported_at) < ?
        ORDER BY COALESCE(e.global_importance,0) DESC LIMIT 10""", (s_iso, e_iso))

    unconfirmed = _rows("""
        SELECT c.id AS claim_id, c.event_id, c.claim_text, c.claimant, c.status,
               e.title_zh AS event_title, e.global_importance
        FROM event_claims c JOIN events e ON e.event_id = c.event_id
        WHERE COALESCE(e.merged_into,'') = ''
          AND c.status IN ('SOURCE_CLAIM','DISPUTED','INSUFFICIENT_EVIDENCE')
          AND COALESCE(e.global_importance,0) >= 40
        ORDER BY COALESCE(e.global_importance,0) DESC LIMIT 10""")

    watch_next = _rows("""
        SELECT c.id AS claim_id, c.event_id, c.claim_text, c.claim_kind, c.claimed_at,
               e.title_zh AS event_title
        FROM event_claims c JOIN events e ON e.event_id = c.event_id
        WHERE COALESCE(e.merged_into,'') = '' AND c.claim_kind IN ('PLAN','DATE')
          AND COALESCE(e.global_importance,0) >= 40
        ORDER BY COALESCE(e.global_importance,0) DESC LIMIT 10""")

    return {"window_start": s_iso, "window_end": e_iso, "day": day_str,
            "timezone": "Asia/Shanghai",
            "new_events": new_events, "updates": updates, "domains": by_domain,
            "personal": personal, "unconfirmed": unconfirmed, "watch_next": watch_next}


def build_event_brief(day: str, *, window_hours: int = 24, ai: bool = True,
                      model: str | None = None) -> dict:
    sec = collect_sections(day, window_hours=window_hours)
    day_key = sec["day"]
    stats = {
        "new_events": len(sec["new_events"]), "material_updates": len(sec["updates"]),
        "domains": len(sec["domains"]), "following": len(sec["personal"]),
        "unconfirmed": len(sec["unconfirmed"]), "watch_next": len(sec["watch_next"]),
        "window_hours": window_hours, "timezone": "Asia/Shanghai",
    }
    narrative, ai_status, credits = None, "RULE_ONLY", 0.0
    if ai and (sec["new_events"] or sec["updates"]):
        ev_lines = []
        for e in sec["new_events"][:8]:
            ev_lines.append("新事件｜%s｜%s｜证据 %s 篇/%s 个来源"
                            % (e["title_zh"], (e["summary"] or "")[:120],
                               e["article_count"], e["independent_source_count"]))
        for u in sec["updates"][:8]:
            ev_lines.append("新进展｜%s｜%s（%s）"
                            % (u["event_title"], (u["update_title"] or "")[:100], u["update_type"]))
        try:
            r = chat_json("event_brief", prompts.SYSTEM_EVENT_BRIEF,
                          prompts.EVENT_BRIEF_USER.format(day=day_key, events="\n".join(ev_lines)),
                          model=model, max_tokens=900, stage=6)
            narrative = (r.get("data") or {}).get("narrative")
            ai_status = "AI"
            credits = r.get("credits", 0.0)
        except (AiNotConfigured, AiBudgetExceeded) as e:
            ai_status = "AI_UNAVAILABLE"
            stats["ai_error"] = redact(str(e))[:160]
        except (AiCallError, Exception) as e:  # noqa: BLE001
            ai_status = "AI_FAILED"
            stats["ai_error"] = redact(str(e))[:160]

    payload = {
        "top_changes": [{
            "event_id": u["event_id"], "update_id": u["update_id"],
            "event_title": u["event_title"], "update_title": u["update_title"],
            "update_type": u["update_type"], "content": (u["content"] or "")[:400],
            "domain": u["primary_domain"], "importance": u["global_importance"],
            "independent_source_count": u["independent_source_count"],
            "discovered_at": u["discovered_at"]} for u in sec["updates"]],
        "domain_updates": {"domains": sec["domains"], "by_domain": {
            d["domain"]: [u["event_title"] for u in sec["updates"]
                          if u["primary_domain"] == d["domain"]][:4]
            for d in sec["domains"]}},
        "watchlist": [{"kind": "WATCH_NEXT", **{k: w[k] for k in
                                                ("event_id", "event_title", "claim_text",
                                                 "claim_kind", "claimed_at")}}
                      for w in sec["watch_next"]],
        "personal": sec["personal"],
        "stats": {**stats, "credits": round(credits, 4), "ai_status": ai_status,
                  "new_event_items": [{"event_id": e["event_id"], "title": e["title_zh"],
                                       "summary": e["summary"], "domain": e["primary_domain"],
                                       "importance": e["global_importance"],
                                       "sources": e["independent_source_count"],
                                       "articles": e["article_count"],
                                       "status": e["event_status"]}
                                      for e in sec["new_events"]],
                  "unconfirmed": [{"event_id": u["event_id"], "event_title": u["event_title"],
                                   "claim_id": u["claim_id"], "claim_text": u["claim_text"],
                                   "claimant": u["claimant"], "status": u["status"]}
                                  for u in sec["unconfirmed"]]},
    }
    with session_scope() as s:
        row = s.execute(select(DailyBrief).where(DailyBrief.brief_date == day_key)
                        ).scalars().first()
        if row is None:
            row = DailyBrief(brief_date=day_key)
            s.add(row)
        else:
            archive_document(s, row)
        row.generated_at = _now()
        row.window_start = datetime.fromisoformat(sec["window_start"])
        row.window_end = datetime.fromisoformat(sec["window_end"])
        row.top_changes = payload["top_changes"]
        row.domain_updates = payload["domain_updates"]
        row.watchlist = payload["watchlist"]
        row.personal = payload["personal"]
        row.stats = payload["stats"]
        row.narrative_zh = narrative
        row.ai_status = ai_status
        row.model = model
        row.taxonomy_version = "v0.6.4"
        row.review_status = "AUTO"
        row.review_note = None
        s.flush()
        brief_id = row.id
    return {"ok": True, "brief_id": brief_id, "day": day_key, "ai_status": ai_status,
            "credits": round(credits, 4), "stats": payload["stats"],
            "sections": {k: len(v) if isinstance(v, list) else len(v.get("domains", []))
                         for k, v in payload.items() if k in ("top_changes", "watchlist",
                                                              "personal", "domain_updates")},
            "narrative": narrative}


def missing_dossier_gaps(event_id: str) -> dict:
    """v0.4 交接：事件当前缺什么证据 / 待核实什么 / 该找谁（§30）"""
    d = _rows("""SELECT e.event_id, e.title_zh, e.primary_domain, e.event_type,
                        e.independent_source_count, e.primary_material_count,
                        e.verified_evidence_count, e.article_count, e.claim_count,
                        e.disputed_claim_count
                 FROM events e WHERE e.event_id = ?""", (event_id,))
    if not d:
        return {}
    e = d[0]
    claims = _rows("""SELECT claim_text, status, claim_kind FROM event_claims
                      WHERE event_id = ? AND status IN ('SOURCE_CLAIM','DISPUTED',
                      'INSUFFICIENT_EVIDENCE') LIMIT 10""", (event_id,))
    ents = _rows("""SELECT en.name, en.entity_type, ee.role FROM event_entities ee
                    JOIN entities en ON en.entity_id = ee.entity_id
                    WHERE ee.event_id = ? LIMIT 10""", (event_id,))
    watch = _rows("""SELECT claim_text, claim_kind FROM event_claims WHERE event_id = ?
                     AND claim_kind IN ('PLAN','DATE') LIMIT 10""", (event_id,))
    needs = []
    if (e["independent_source_count"] or 0) < 2:
        needs.append("缺少独立第二来源佐证")
    if not claims:
        needs.append("尚未提取可核查的事实主张")
    if e["disputed_claim_count"]:
        needs.append("存在 %d 条争议主张，需要更多证据裁决" % e["disputed_claim_count"])
    return {
        "event_id": event_id, "title": e["title_zh"], "domain": e["primary_domain"],
        "evidence_gaps": needs,
        "claims_to_verify": [c["claim_text"] for c in claims],
        "known_entities": [{"name": x["name"], "type": x["entity_type"], "role": x["role"]}
                           for x in ents],
        "info_types_needed": ["官方文件原文", "独立第三方评测", "监管备案/公告",
                              "财务或统计数据"],
        "suggested_sources": [x["name"] for x in ents if x["role"] and "发布" in x["role"]],
        "watch_points": [{"text": w["claim_text"], "kind": w["claim_kind"]} for w in watch],
        "search_task_input": {"event_id": event_id, "query_terms": [e["title_zh"]] +
                              [x["name"] for x in ents],
                              "domains": e["primary_domain"], "language_hint": ["zh", "en"],
                              "max_results": 20, "purpose": "fill_evidence_gaps"},
        "import_contract": {"endpoint": "POST /api/v1/events/{event_id}/import-evidence",
                            "payload_schema": {"url": "str", "title": "str",
                                               "publisher": "str", "published_at": "iso8601",
                                               "body": "str", "role": "PRIMARY|SUPPORTING|ECHO"}},
    }
