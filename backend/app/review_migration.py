"""Reconcile articles and derived records affected by the targeted audit, in one transaction."""
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from .events import source_identity as identity
from .material_evidence import classify_material, has_reviewed_direct_claim, reviewed_direct_claim
from .material_migration import EVENT_FIELDS, active, change, encode, journal
from .models import Article
from .processing.readability import is_template_only

VERSION = "0019_review_corrections"
REVIEW = {"review_status": "NEEDS_REVIEW", "review_note": "材料分类或具体引文的复核依据已变更，请重新核验。"}
EFFECTIVE = {"PRIMARY_SOURCE", "NEW_FACT_EVIDENCE", "INDEPENDENT_CORROBORATION",
             "CONTRADICTING_EVIDENCE", "CORRECTION_EVIDENCE"}


def apply(con):
    con.exec_driver_sql("UPDATE v064_migration_audit SET phase=phase WHERE 0")
    if active(con, VERSION):
        return

    def update(table, key, fields):
        change(con, table, key, fields, VERSION)

    def rows(table):
        return con.exec_driver_sql(f"SELECT * FROM {table}").mappings().all()

    with Session(bind=con) as session:
        articles = {a.article_id: a for a in session.scalars(select(Article))}
        affected = set()
        roles = {}
        for aid, article in articles.items():
            mat = classify_material(article)
            roles[aid] = mat
            fields = {}
            if is_template_only(article.clean_content):
                fields.update(content_grade="METADATA", extraction_status="failed")
            meta = article.source_metadata if isinstance(article.source_metadata, dict) else {}
            old = meta.get("material_evidence_role")
            old = old if isinstance(old, dict) else {}
            if (meta.get("reviewed_direct_claims") or (old and old.get("role") != mat["role"])
                    or mat["rule_id"] == "ZENODO_PENDING"):
                affected.add(aid)
            if old or mat["rule_id"] in {"ZENODO_DATASET", "ZENODO_PENDING"}:
                record = {k:mat[k] for k in ("role","rule_id","basis","method","evidence","taxonomy_version","review_required")}
                if old != record:
                    fields["source_metadata"] = encode({**meta, "material_evidence_role": record})
            if fields:
                update("articles", aid, fields)

        event_ids, task_ids, signal_ids = set(), set(), set()
        for row in rows("event_articles"):
            aid = row["article_id"]
            if aid in affected:
                event_ids.add(row["event_id"])
                if not roles[aid]["is_primary"] and not row["is_manual"] and row["relation_type"] == "PRIMARY":
                    update("event_articles", row["id"], {"relation_type":"SUPPORTING"})
        for row in rows("search_results"):
            aid = row["article_id"]
            if aid in affected:
                task_ids.add(row["task_id"])
                if row["is_primary"] and not roles[aid]["is_primary"]:
                    update("search_results", row["id"], {"is_primary":0})
        claims = rows("event_claims")
        # Older task traces record the successful timeline write but not its row ID.
        # Only reconcile unique matches on the target event and source article.
        research_updates = con.exec_driver_sql("""
            SELECT u.* FROM event_updates u
            WHERE u.is_material=1 AND u.update_type IN ('NEW_EVIDENCE','DISPUTE','CORRECTION')
              AND EXISTS (SELECT 1 FROM search_results r JOIN search_tasks t ON t.task_id=r.task_id
                          WHERE r.article_id=u.source_article_id AND t.target_event_id=u.event_id
                            AND r.failure_reason LIKE '%15_TIMELINE=OK%')
              AND NOT EXISTS (SELECT 1 FROM event_updates other WHERE other.event_id=u.event_id
                              AND other.source_article_id=u.source_article_id AND other.id<>u.id)
        """).mappings().all()
        revoked_times = {}
        for item in research_updates:
            aid = item["source_article_id"]
            article = articles.get(aid)
            if (not article or article.discovery_method != "EVENT_SEARCH" or
                    json.loads(item["evidence_article_ids"] or "[]") != [aid] or
                    has_reviewed_direct_claim(article, item["content"])):
                continue
            update("event_updates", item["id"], {"is_material": 0})
            event_ids.add(item["event_id"])
            revoked_times.setdefault(item["event_id"], set()).add(item["created_at"])
        claim_texts = {(r["event_id"], str(r["id"])):r["claim_text"] for r in claims}
        for row in rows("evidence_discoveries"):
            aid = row["article_id"]
            if aid not in affected:
                continue
            event_ids.add(row["event_id"])
            task_ids.add(row["task_id"])
            if not EFFECTIVE.intersection([row["discovery_type"],row["final_evidence_class"],row["evidence_class"]]):
                continue
            claim = claim_texts.get((row["event_id"],row["claim_id"]))
            if not (row["verification_status"] == "CURRENT" and row["quote_verified"]
                    and reviewed_direct_claim(articles[aid], claim, row["raw_quote"])):
                update("evidence_discoveries", row["id"], dict.fromkeys(
                    ("discovery_type","evidence_class","final_evidence_class"), "RELATED_MATERIAL"))
        for row in claims:
            linked = json.loads(row["support_article_ids"] or "[]") or []
            if not affected.intersection(linked) or row["status"] not in {"DIRECTLY_SUPPORTED","CORROBORATED"}:
                continue
            event_ids.add(row["event_id"])
            status = identity.reviewed_support_status(session, linked, row["claim_text"])
            if status != row["status"]:
                update("event_claims", row["id"], {"status":status, "confidence":0})
        for row in rows("research_gaps"):
            aid = row["resolved_by_article_id"]
            if (aid in affected and row["gap_type"] == "MISSING_PRIMARY_SOURCE" and not roles[aid]["is_primary"]
                    and row["status"] in {"RESOLVED","PARTIALLY_RESOLVED"}):
                update("research_gaps", row["id"], {"status":"OPEN", "status_reason":REVIEW["review_note"]})
        registry = identity._load_registry(session)
        for row in rows("events"):
            if row["event_id"] in event_ids:
                counts = identity.compute_event_counts(row["event_id"], session=session, persist=False, registry=registry)
                fields = {k:counts[k] for k in EVENT_FIELDS}
                if row["event_id"] in revoked_times:
                    count, newest = con.exec_driver_sql(
                        "SELECT COUNT(*), MAX(created_at) FROM event_updates WHERE event_id=? "
                        "AND is_material=1 AND is_backfill=0", (row["event_id"],)).one()
                    fields["material_update_count"] = count
                    if row["last_material_update_at"] in revoked_times[row["event_id"]]:
                        fields["last_material_update_at"] = newest
                update("events", row["id"], fields)
        from .signals.falsifier import reviewed_counter_impact
        for row in rows("signal_counter_evidence"):
            aid = row["article_id"]
            if aid in affected and row["impact"] in {"WEAKENS","FALSIFIES","SUPPORTS","STRENGTHENS"}:
                impact = reviewed_counter_impact(articles[aid], row["signal_id"], row["quote_snippet"], row["impact"])
                if impact != row["impact"]:
                    update("signal_counter_evidence", row["id"], {"impact":impact})
                    signal_ids.add(row["signal_id"])
        for row in rows("weak_signals"):
            sid = row["signal_id"]
            linked = set(json.loads(row["linked_article_ids"] or "[]") or [])
            linked.update(con.exec_driver_sql("SELECT article_id FROM signal_evidence_links WHERE signal_id=? AND role='SUPPORTING'", (sid,)).scalars())
            if not affected.intersection(linked) and sid not in signal_ids:
                continue
            signal_ids.add(sid)
            counts = {}
            for key, flag in (("primary_material_count","is_primary"),("analysis_material_count","is_analysis"),
                              ("unknown_role_material_count","is_unknown")):
                counts[key] = len({identity.material_key_of(articles[i]) for i in linked if i in roles and roles[i][flag]})
            counts["counter_evidence_count"] = con.exec_driver_sql(
                "SELECT count(*) FROM signal_counter_evidence WHERE signal_id=? AND quote_verified=1 AND impact IN ('WEAKENS','FALSIFIES')", (sid,)).scalar()
            update("weak_signals", row["id"], {**REVIEW, **counts, "state":"ARCHIVED" if row["state"]=="ARCHIVED" else "PENDING_VERIFICATION"})
        event_ids.discard(None)
        task_ids.discard(None)
        for row in rows("search_tasks"):
            if row["target_event_id"] in event_ids or row["task_id"] in task_ids:
                task_ids.add(row["task_id"])
                update("search_tasks", row["id"], REVIEW)
        for row in rows("research_reports"):
            if row["event_id"] in event_ids or row["task_id"] in task_ids:
                update("research_reports", row["id"], REVIEW)
        for row in rows("opportunity_hypotheses"):
            if row["signal_id"] in signal_ids or row["linked_task_id"] in task_ids:
                update("opportunity_hypotheses", row["id"], {**REVIEW, "status":"EVIDENCE_STALE"})
        for row in rows("signal_snapshots"):
            if row["signal_id"] in signal_ids:
                update("signal_snapshots", row["id"], REVIEW)
        if event_ids or signal_ids:
            for row in rows("daily_briefs"):
                if row["review_status"] != "NEEDS_REVIEW":
                    update("daily_briefs", row["id"], REVIEW)
    journal(con, "complete", "migration", VERSION, {}, {}, VERSION)
