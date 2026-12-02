"""0018 data migration. All writes and the completion marker share one transaction."""
import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .events import source_identity as identity
from .material_evidence import classify_material, reviewed_direct_claim
from .models import Article

VERSION = "v0.6.4"
LEGACY = dict(taxonomy_version="pre-v0.6.4", review_status="NEEDS_REVIEW",
              review_note="使用旧材料分类生成；历史判断与引用需重新核验。")
TABLES = {"articles", "events", "weak_signals", "event_articles", "event_claims",
          "signal_counter_evidence", "signal_snapshots", "search_tasks", "search_results",
          "research_gaps", "evidence_discoveries", "daily_briefs", "research_reports",
          "opportunity_hypotheses", "event_updates"}
EVENT_FIELDS = ("article_count", "deduped_material_count", "independent_source_count",
                "independent_organization_count", "primary_material_count", "analysis_material_count",
                "unknown_role_material_count", "verified_evidence_count", "derived_taxonomy_version")


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _phase(version, phase):
    # An older 0018 checkout queries by phase without filtering the migration ID.
    return phase if version == VERSION else "correction_" + phase


def _marker(version):
    return "migration" if version == VERSION else "correction_migration"


def journal(con, phase, table, key, before, after, version=VERSION):
    encoded = encode(after)
    con.exec_driver_sql(
        "INSERT INTO v064_migration_audit(run_id,phase,entity_type,entity_id,before_json,after_json,"
        "after_sha256,applied_at) VALUES(?,?,?,?,?,?,?,?)",
        (version, _phase(version, phase), _marker(version) if table == "migration" else table, str(key), encode(before), encoded,
         hashlib.sha256(encoded.encode()).hexdigest(), datetime.now(timezone.utc).isoformat()))


def archive_document(session, row):
    table = row.__tablename__
    assert table in {"daily_briefs", "research_reports", "opportunity_hypotheses"}
    con = session.connection()
    data = con.exec_driver_sql(f"SELECT * FROM {table} WHERE id=?", (row.id,)).mappings().one()
    journal(con, "archive", table, row.id, dict(data), {})


def change(con, table, key, fields, version=VERSION):
    assert table in TABLES
    pk = "article_id" if table == "articles" else "id"
    columns = ",".join(fields)
    old = dict(con.exec_driver_sql(f"SELECT {columns} FROM {table} WHERE {pk}=?", (key,)).mappings().one())
    if old == fields:
        return
    journal(con, "apply", table, key, old, fields, version)
    setters = ",".join(k+"=?" for k in fields)
    con.exec_driver_sql(f"UPDATE {table} SET {setters} WHERE {pk}=?", (*fields.values(), key))


def active(con, version=VERSION):
    return con.exec_driver_sql("SELECT phase FROM v064_migration_audit WHERE entity_type=? AND run_id=? "
                               "ORDER BY id DESC LIMIT 1",(_marker(version), version)).scalar() == _phase(version, "complete")


def apply(con):
    # Acquire SQLite's writer lock before reading the journal.
    con.exec_driver_sql("UPDATE v064_migration_audit SET phase=phase WHERE 0")
    if active(con):
        return
    with Session(bind=con) as session:
        registry = identity._load_registry(session)
        articles = {a.article_id: a for a in session.scalars(select(Article))}
        roles = {}
        for aid, article in articles.items():
            mat = classify_material(article)
            roles[aid] = mat
            record = {k:mat[k] for k in ("role", "basis", "method", "rule_id", "evidence",
                                          "taxonomy_version", "review_required")}
            meta = article.source_metadata
            if meta is None or isinstance(meta, dict):
                change(con, "articles", aid, {"source_metadata": encode({**(meta or {}), "material_evidence_role": record})})
        def rows(query):
            return list(con.exec_driver_sql(query).mappings())
        for r in rows("SELECT id,article_id FROM event_articles WHERE is_manual=0 AND relation_type='PRIMARY'"):
            if not roles.get(r["article_id"], {}).get("is_primary"):
                change(con, "event_articles", r["id"], {"relation_type":"SUPPORTING"})
        for r in rows("SELECT id,article_id FROM search_results WHERE is_primary=1"):
            if not roles.get(r["article_id"], {}).get("is_primary"):
                change(con, "search_results", r["id"], {"is_primary":0})
        for r in rows("""SELECT d.id, d.article_id, d.quote_verified, d.verification_status,
                                d.raw_quote, d.discovery_type, c.claim_text
                           FROM evidence_discoveries d LEFT JOIN event_claims c
                             ON c.event_id=d.event_id AND CAST(c.id AS TEXT)=d.claim_id
                          WHERE d.discovery_type IN ('PRIMARY_SOURCE','NEW_FACT_EVIDENCE','INDEPENDENT_CORROBORATION',
                                                     'CONTRADICTING_EVIDENCE','CORRECTION_EVIDENCE')
                             OR d.final_evidence_class IN ('PRIMARY_SOURCE','NEW_FACT_EVIDENCE','INDEPENDENT_CORROBORATION',
                                                          'CONTRADICTING_EVIDENCE','CORRECTION_EVIDENCE')"""):
            art = articles.get(r["article_id"])
            if (art and r["quote_verified"] and r["verification_status"] == "CURRENT"
                    and reviewed_direct_claim(art, r["claim_text"], r["raw_quote"])):
                continue
            change(con, "evidence_discoveries", r["id"], {"discovery_type":"RELATED_MATERIAL",
                                                         "final_evidence_class":"RELATED_MATERIAL"})
        for r in rows("SELECT id FROM research_gaps WHERE gap_type='MISSING_PRIMARY_SOURCE' AND status IN "
                      "('RESOLVED','PARTIALLY_RESOLVED')"):
            change(con, "research_gaps", r["id"], {"status":"OPEN", "status_reason":LEGACY["review_note"]})
        for r in rows("SELECT id FROM event_claims c WHERE status IN ('DIRECTLY_SUPPORTED','CORROBORATED') "
                      "AND NOT EXISTS (SELECT 1 FROM evidence_discoveries d WHERE d.event_id=c.event_id "
                      "AND d.claim_id=CAST(c.id AS TEXT) AND d.quote_verified=1 AND d.verification_status='CURRENT' "
                      "AND d.final_evidence_class IN ('NEW_FACT_EVIDENCE','INDEPENDENT_CORROBORATION'))"):
            change(con, "event_claims", r["id"], {"status":"INSUFFICIENT_EVIDENCE", "confidence":0,
                                                "independent_support_count":0})
        for r in rows("SELECT id,event_id FROM events"):
            counts = identity.compute_event_counts(r["event_id"], session=session, persist=False, registry=registry)
            change(con, "events", r["id"], {key:counts[key] for key in EVENT_FIELDS})
        for r in rows("SELECT id,signal_id,state,linked_article_ids FROM weak_signals"):
            ids = set(json.loads(r["linked_article_ids"] or "[]") or [])
            ids.update(con.exec_driver_sql("SELECT article_id FROM signal_evidence_links WHERE signal_id=? "
                                           "AND role='SUPPORTING'",(r["signal_id"],)).scalars())
            arts = [articles[i] for i in ids if i in articles]
            def count(flag):
                return len({identity.material_key_of(a) for a in arts if not flag or roles[a.article_id][flag]})
            detail = identity.count_independent_detail(list(ids),session=session)
            change(con, "weak_signals", r["id"], {**LEGACY,"state":"ARCHIVED" if r["state"] == "ARCHIVED" else "PENDING_VERIFICATION",
                   "primary_material_count":count("is_primary"), "analysis_material_count":count("is_analysis"),
                   "unknown_role_material_count":count("is_unknown"), "deduped_material_count":count(None),
                   "independent_source_count":detail["independent_source_count"],
                   "independent_organization_count":detail["independent_organizations"],"counter_evidence_count":0})
        for r in rows("SELECT id FROM signal_counter_evidence WHERE impact IN ('WEAKENS','FALSIFIES','SUPPORTS','STRENGTHENS')"):
            change(con, "signal_counter_evidence", r["id"], {"impact":"PENDING_REVIEW"})
        for table in ("daily_briefs","research_reports","opportunity_hypotheses","search_tasks","signal_snapshots"):
            for r in rows(f"SELECT id FROM {table} WHERE taxonomy_version IS NULL"):
                changes = dict(LEGACY)
                if table == "opportunity_hypotheses":
                    changes["status"] = "EVIDENCE_STALE"
                change(con, table, r["id"], changes)
    journal(con, "complete", "migration", VERSION, {}, {})


def rollback(con, version=VERSION):
    con.exec_driver_sql("UPDATE v064_migration_audit SET phase=phase WHERE 0")
    if not active(con, version):
        return
    since = con.exec_driver_sql("SELECT COALESCE(MAX(id),0) FROM v064_migration_audit WHERE phase=? AND run_id=?",(_phase(version, 'rolled_back'), version)).scalar()
    records = con.exec_driver_sql("SELECT * FROM v064_migration_audit WHERE phase=? AND run_id=? AND id>? "
                                  "ORDER BY id DESC",(_phase(version, "apply"), version, since)).mappings().all()
    for row in records:
        table, key = row["entity_type"], row["entity_id"]
        if table not in TABLES:
            raise ValueError("Unknown journal table")
        before, after = json.loads(row["before_json"]), json.loads(row["after_json"])
        pk = "article_id" if table == "articles" else "id"
        current = con.exec_driver_sql(f"SELECT {','.join(after)} FROM {table} WHERE {pk}=?",(key,)).mappings().first()
        if current is None or dict(current) != after:
            raise ValueError(f"Rollback conflict at {table}/{key}; restore the backup or resolve intervening edits")
        setters = ",".join(k+"=?" for k in before)
        con.exec_driver_sql(f"UPDATE {table} SET {setters} WHERE {pk}=?", (*before.values(),key))
    journal(con, "rolled_back", "migration", version, {}, {}, version)
