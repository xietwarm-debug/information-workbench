from types import SimpleNamespace
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
import pytest
from app.material_evidence import classify_material


@pytest.mark.parametrize('role,primary', [
    ('PRIMARY_RECORD', True), ('PRIMARY_STATEMENT', True),
    ('ORIGINAL_RESEARCH', True), ('INDEPENDENT_ANALYSIS', False),
    ('NEWS_REPORT', False), ('COMMUNITY_SIGNAL', False),
    ('INDEX_OR_AGGREGATOR', False), ('REPRINT_OR_MIRROR', False),
    ('UNKNOWN', False),
])
def test_role_is_explicit_not_publisher_independence(role, primary, approve_material):
    metadata = {'material_evidence_role': {'role': role, 'basis': 'reviewed', 'method': 'manual-review-v064', 'evidence': 'https://example.org/item'}}
    a = SimpleNamespace(article_id=7002, clean_content="source text", source_metadata=metadata, original_url="https://example.org/item")
    assert classify_material(a)["role"] == "UNKNOWN"
    approve_material(a, "Controlled review of source document", role=role)
    assert classify_material(a)['is_primary'] is primary
    assert classify_material(a)['role'] == role


def test_no_evidence_means_unknown_even_if_source_is_independent():
    a = SimpleNamespace(source_metadata={'registry_source_id': 'independent', 'content_grade': 'FULLTEXT'})
    assert classify_material(a)['role'] == 'UNKNOWN'
    assert classify_material(a)['is_primary'] is False


def test_review_migration_is_reversible_and_idempotent(tmp_path):
    db = tmp_path / 'isolated.db'
    script = Path(__file__).resolve().parents[2] / 'docs/v0.6.4/scripts/migrate_material_roles.py'
    rows = [(2759, 'https://www.microsoft.com/en-us/research/blog/forgotten-or-just-hidden-stress-testing-how-ai-models-unlearn/'),
            (2760, 'https://ourworldindata.org/egg-production-kills-more-animals-than-beef-pork-and-lamb-combined'),
            (2762, 'https://www.carbonbrief.org/qa-what-does-right-wing-victory-in-spain-mean-for-climate-and-energy')]
    import os
    root = script.parents[3]
    env = dict(os.environ, IW_DB_PATH=str(db))
    def command(*args):
        subprocess.run([sys.executable, *args], cwd=root/"backend", env=env, check=True)
    # Construct a real versioned predecessor with the same tables as deployment.
    command("-c", "from app.internal.schema import create_all; create_all()")
    command("-m", "alembic", "stamp", "0019_review_corrections")
    command(str(script), "--db", str(db), "--rollback")
    with sqlite3.connect(db) as c:
        required = {r[1]: 0 for r in c.execute("pragma table_info(articles)") if r[3] and not r[5]}
        for aid, url in rows:
            values = dict(required, article_id=aid,original_url=url,clean_content="body",
                          original_title=str(aid),source_metadata='{"old":"preserved"}')
            for field in ("collected_at","discovered_at"):
                values[field] = "2026-01-01"
            c.execute(f"INSERT INTO articles ({','.join(values)}) VALUES ({','.join('?' for _ in values)})", tuple(values.values()))
        c.execute("INSERT INTO notes(article_id,content,created_at,updated_at) VALUES(2762,'keep note',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)")
    command(str(script), "--db", str(db), "--apply")
    with sqlite3.connect(db) as c:
        count = c.execute("select count(*) from v064_migration_audit").fetchone()
        roles = [json.loads(row[0])['material_evidence_role']['role'] for row in c.execute('select source_metadata from articles order by article_id')]
        assert roles == ['ORIGINAL_RESEARCH', 'INDEPENDENT_ANALYSIS', 'INDEPENDENT_ANALYSIS']
    command(str(script), "--db", str(db), "--apply")
    with sqlite3.connect(db) as c:
        assert c.execute("select count(*) from v064_migration_audit").fetchone() == count
        assert c.execute('select content from notes').fetchone()[0] == 'keep note'
    command(str(script), "--db", str(db), "--rollback")
    command(str(script), "--db", str(db), "--rollback")
    with sqlite3.connect(db) as c:
        assert c.execute('select distinct source_metadata, clean_content from articles').fetchall() == [('{"old":"preserved"}', 'body')]

@pytest.mark.parametrize("url,role", [
    ("https://www.carbonbrief.org/analysis-carbon-budget-v064", "INDEPENDENT_ANALYSIS"),
    ("https://ourworldindata.org/material-test-v064", "UNKNOWN"),
    ("https://www.ons.gov.uk/economy/bulletins/testrelease/december2026", "PRIMARY_RECORD"),
])
def test_research_output_is_only_a_candidate(monkeypatch, url, role):
    from sqlalchemy import select
    from app.analysis import client
    from app.db import session_scope
    from app.event_models import EventArticle, EventClaim
    from app.models import Article
    from app.research import gaps, pipeline
    from test_v042_evidence_gaps_dates import _FakeRouter, _make_event, _make_task

    label = role.lower()
    eid = _make_event(label)
    tid = _make_task(label, event_id=eid)
    gid = "GAP64_" + label
    gaps.upsert_gaps(eid, [{"gap_id": gid, "gap_type": "MISSING_PRIMARY_SOURCE",
                            "description": "缺原始文件", "why_matters": "核对原件", "priority": 1}])
    quote = "According to an external estimate, annual production rose by 12 percent."
    body = (label + " records a secondary estimate. " + quote + " ") * 4
    router = _FakeRouter({url: {"text": body}})
    monkeypatch.setattr(pipeline, "_run_l2", lambda *args, **kwargs: {"ok":True})
    monkeypatch.setattr(client, "chat_json", lambda *args, **kwargs: {"data": {
        "relation":"SAME_EVENT", "is_primary_source":True, "source_type":"government original",
        "evidence_role":"PRIMARY_RECORD", "is_independent":True,
        "evidence_class":"NEW_FACT_EVIDENCE", "new_facts":[{"text":"Production rose.", "quote":quote}],
        "resolved_gaps":[{"gap_id":gid, "basis":"Model calls this a primary document", "quote":quote}],
    }})
    r = pipeline.process_hit(task_id=tid, event_id=eid, result={"url":url, "title":label}, router=router,
                             open_gaps=gaps.open_gaps(eid))
    assert r["ok"] and not r["partial_failure"]
    assert r["primary_gate"]["effective_is_primary_source"] is False
    with session_scope() as s:
        article = s.get(Article, r["article_id"])
        classification = classify_material(article)
        assert classification["role"] == role
        candidate = article.source_metadata["material_role_candidate"]
        assert candidate["suggested_role"] == "PRIMARY_RECORD" and candidate["suggested_primary"]
        assert candidate["suggested_source_type"] == "government original" and candidate["status"] == "PENDING_REVIEW"
        assert s.scalar(select(EventClaim.status).where(EventClaim.event_id == eid)) == "SOURCE_CLAIM"
        assert s.scalar(select(EventArticle.relation_type).where(EventArticle.event_id == eid)) != "PRIMARY"
    if role != "PRIMARY_RECORD":
        assert gid in [gap["gap_id"] for gap in gaps.open_gaps(eid)]


def test_reviewed_claim_specificity(approve_material):
    from app.material_evidence import reviewed_direct_claim
    url = "https://www.ons.gov.uk/economy/bulletins/energy/december2026"
    quote = "The survey measured 25 households."
    claim = "The sample contained 25 households."
    a = SimpleNamespace(article_id=7003, original_url=url, clean_content=quote, source_metadata={
        "reviewed_direct_claims":[{"claim":claim, "quote":quote, "url":url,
            "basis":"Survey methodology states the sample size.", "method":"manual-review-v064"}]})
    assert not reviewed_direct_claim(a, claim, quote)
    approve_material(a, "Methodology confirms the measured sample", claim=claim, quote=quote)
    assert reviewed_direct_claim(a, claim, quote)
    assert not reviewed_direct_claim(a, "Every household uses solar energy.", quote)
    a.clean_content = quote + " Revised text."
    assert not reviewed_direct_claim(a, claim, quote)


def test_unapproved_future_quote_cannot_verify_past_claim(approve_material):
    from app.material_evidence import evaluate_research_primary_gate

    quote = "The committee expects to publish a decision next year."
    claim = "The regulation took effect yesterday."
    url = "https://www.ons.gov.uk/economy/bulletins/release/december2026"
    article = SimpleNamespace(article_id=7004, original_url=url, clean_content=quote,
                              source_metadata={"reviewed_direct_claims": [{
                                  "method": "manual-review-v064", "url": url, "basis": "self-reported",
                                  "claim": claim, "quote": quote}]})
    judgement = {"is_primary_source": True, "new_facts": [
        {"text": claim, "quote": quote, "quote_verified": True}]}
    approve_material(article, "The committee states its publication plan", claim=quote, quote=quote)
    result = evaluate_research_primary_gate(article, judgement, quote_verified=True)
    assert result["article_is_primary"] and not result["effective_is_primary_source"]
    judgement["new_facts"][0]["text"] = quote
    assert evaluate_research_primary_gate(article, judgement, quote_verified=True)["effective_is_primary_source"]
