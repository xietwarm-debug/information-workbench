"""Governed local fixtures: explicit probe evidence, production admission service."""
from datetime import datetime
import uuid
from app.registry import admission
from app.registry.models import ProbeRun

def admit_fixture(session, row, *, now=None):
    now = now or datetime.utcnow()
    scheduled = row.next_run_at
    row.publisher_role = "primary"
    row.quality_score = 80.0
    row.quality_tier = "B"
    session.flush()
    session.add(ProbeRun(probe_id="fixture_"+uuid.uuid4().hex, source_id=row.source_id,
        tested_at=now, sample_obtained=True, sample_parsed=True,
        observed_format="rss", robots_status="allowed", text_chars=1200,
        record={"configuration_fingerprint": admission.configuration_fingerprint(row)}))
    session.flush()
    decision = admission.enable_source(session,row.source_id,actor="test",
        reason="controlled fixture parsed and identity verified",now=now)
    assert decision.ok, decision.as_dict()
    row.next_run_at = scheduled
