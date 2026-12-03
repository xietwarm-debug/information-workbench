"""Independent cross-check. Run in the fixed dev checkout, using a migrated disposable copy."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd() / "backend"))
from app import material_evidence as evidence
from app.config import settings
from app.registry.guards import js_render_enabled
from app.signals.falsifier import reviewed_counter_impact


def review_controls():
    url = "https://example.invalid/deposit"
    quote = "The committee expects a decision next year."
    false_claim = "The regulation took effect yesterday."
    claim = "The committee expects a decision next year."
    article = SimpleNamespace(original_url=url, clean_content=quote, article_id=999000,
        source_metadata={"material_evidence_role":{"role":"PRIMARY_RECORD", "method":"manual-review-v064",
                        "evidence":url,"basis":"self-declared"},
                        "reviewed_direct_claims":[{"method":"manual-review-v064", "url":url, "basis":"self-declared",
                                                  "claim":false_claim,"quote":quote}]})
    assert evidence.classify_material(article)["role"] == "UNKNOWN"
    assert not evidence.reviewed_direct_claim(article, false_claim, quote)
    approval = dict(url=url, body_sha256=hashlib.sha256(quote.encode()).hexdigest(), reviewer="audit-fixture",
                    basis="Committee states its own expectation", role="PRIMARY_STATEMENT", claim=claim,
                    quote=quote, signal_id="positive", impact="FALSIFIES")
    with patch.dict(evidence.APPROVED_REVIEWS, {str(article.article_id):[approval]}):
        assert evidence.reviewed_direct_claim(article, claim, quote)
        assert not evidence.reviewed_direct_claim(article, false_claim, quote)
        assert reviewed_counter_impact(article,"other",quote,"FALSIFIES")=="PENDING_REVIEW"
        assert reviewed_counter_impact(article,"positive",quote,"FALSIFIES")=="FALSIFIES"
        article.clean_content += " Additional text."
        assert not evidence.reviewed_direct_claim(article,claim,quote)
    return {"self_asserted_role":"UNKNOWN","wrong_claim_accepted":False,"approved_pair":True,
            "revoked_on_change":True,"cross_signal_impact_accepted":False}


def read(path):
    return sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)


def snapshot(before, after):
    removed = []
    protected = ["content","event_id","title","source_article_id","created_at","evidence_article_ids"]
    sql = "select id,is_material,"+",".join(protected)+" from event_updates order by id"
    original = list(before.execute(sql))
    current = list(after.execute(sql))
    assert len(original) == len(current)
    for old, new in zip(original,current,strict=True):
        assert old[:1] == new[:1] and old[2:] == new[2:]
        if old[1] != new[1]:
            assert old[1] == 1 and new[1] == 0
            removed.append(old[0])
    assert len(removed)==20
    assert after.execute("select count(*) from event_updates u join articles a on u.source_article_id=a.article_id "
                         "where a.discovery_method='EVENT_SEARCH' and u.is_material=1").fetchone()[0]==0
    for aid, grade in [(425,"METADATA"),(426,"METADATA"),(427,"METADATA"),(1193,"SUMMARY")]:
        assert after.execute("select content_grade from articles where article_id=?",(aid,)).fetchone()==(grade,)
    for table in ("notes","article_content_versions","registry_sources"):
        assert before.execute(f"select * from {table} order by rowid").fetchall() == after.execute(f"select * from {table} order by rowid").fetchall()
    return {"retired_research_timeline_ids":removed,"preserved_timeline_entries":len(current),
            "unchanged_tables":["notes","article_content_versions","registry_sources"],
            "short_positive":1193,"templates":[425,426,427]}


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old",type=Path)
    parser.add_argument("new",type=Path)
    args=parser.parse_args()
    assert settings.ai_force_disabled and not settings.scheduler_enabled
    assert not settings.registry_scheduler_enabled and not settings.opportunity_enabled and not js_render_enabled()
    with read(args.old) as before, read(args.new) as after:
        print(json.dumps(dict(review=review_controls(), snapshot=snapshot(before,after),
                             startup={"ai_veto":True,"scheduler":False,"registry_scheduler":False,
                                      "javascript_collection":False,"opportunity_generation":False}),indent=2))
