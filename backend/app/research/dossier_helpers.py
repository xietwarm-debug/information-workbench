"""research/dossier_helpers.py —— 轻量读取事件档案（避免 research ↔ events 循环依赖）"""
from __future__ import annotations


def build(event_id: str) -> dict | None:
    from ..events import dossier as ev_dossier
    from ..events import source_identity as si

    d = ev_dossier.build_dossier(event_id)
    if not d:
        return None
    try:
        st = si.independence_stats(event_id)
        d["independent_identity_count"] = st.get("identities", 0)
        d["publisher_count"] = st.get("publishers", 0)
    except Exception:  # noqa: BLE001
        d["independent_identity_count"] = d.get("independent_source_count", 0)
    return d


def summary_text(event_id: str, *, max_articles: int = 5) -> dict:
    """给搜索计划用的紧凑事件描述"""
    d = build(event_id) or {}
    arts = (d.get("articles") or [])[:max_articles]
    return {
        "event_id": event_id,
        "title": d.get("title_zh"),
        "summary": (d.get("summary") or "")[:400],
        "domain": d.get("primary_domain"),
        "event_type": d.get("event_type"),
        "occurred_at": d.get("occurred_at"),
        "occurred_precision": d.get("occurred_precision"),
        "claims": [{"text": c.get("text"), "status": c.get("status"),
                    "claimant": c.get("claimant")}
                   for c in ((d.get("facts") or []) + (d.get("other_claims") or []))[:8]],
        "entities": [e.get("name") for e in (d.get("overview", {}).get("entities") or [])][:8],
        "articles": [{"title": a.get("title_zh") or a.get("title"),
                      "publisher": a.get("publisher"), "url": a.get("url"),
                      "published_at": a.get("published_at")} for a in arts],
        "sources": [s.get("publisher") for s in (d.get("sources") or [])][:6],
    }
