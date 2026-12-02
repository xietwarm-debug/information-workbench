"""Compare a migrated copy against the fixed 0017 snapshot and the audited role list."""
import argparse
import json
import sqlite3
import subprocess
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
from app.material_evidence import ANALYSIS_ROLES, PRIMARY_ROLES, classify_material

COMMIT = "8bc0763a033f1e2d5cebf510c016eda5e7893d50"
SNAPSHOT = "656ad79439191a818a8fca9984de09cbf8f2c4f624690e1109dc1a12c87313ae"


def read(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def compare(before, after):
    audited = subprocess.check_output(
        ["git", "show", COMMIT + ":docs/v0.6.4/evidence/impact/materials.jsonl"], cwd=ROOT)
    previous_roles = {r["article_id"]: r for r in map(json.loads, audited.splitlines())}
    changes = []
    roles = {}
    material_ids = {}
    old_articles = {r["article_id"]: r for r in before.execute("SELECT * FROM articles")}
    for row in after.execute("SELECT * FROM articles ORDER BY article_id"):
        aid = row["article_id"]
        old = old_articles[aid]
        for key in ("clean_content", "original_url", "original_title", "source_identity", "duplicate_of"):
            assert old[key] == row[key], (aid, key)
        article = SimpleNamespace(**dict(row))
        article.source_metadata = json.loads(row["source_metadata"] or "{}")
        result = classify_material(article)
        assert article.source_metadata["material_evidence_role"]["role"] == result["role"], aid
        roles[aid] = result["role"]
        material_ids[aid] = article.source_identity
        if previous_roles[aid]["role"] != roles[aid] or old["content_grade"] != row["content_grade"]:
            changes.append(dict(article=aid, old_role=previous_roles[aid]["role"], new_role=roles[aid],
                                old_grade=old["content_grade"], new_grade=row["content_grade"],
                                rule=result["rule_id"]))
    assert previous_roles.keys() == old_articles.keys() == roles.keys()
    assert {i: roles[i] for i in [134,136,2543]} == {134:"PRIMARY_RECORD",136:"UNKNOWN",2543:"UNKNOWN"}
    for aid in (425, 426):
        assert any(r["article"] == aid and r["new_grade"] == "METADATA" for r in changes)

    linked = defaultdict(list)
    for eid, aid in before.execute("SELECT event_id,article_id FROM event_articles"):
        linked[eid].append(aid)
    events = list(after.execute("SELECT * FROM events"))
    for event in events:
        aids = linked[event["event_id"]]
        def count(selected):
            return len({material_ids[i] for i in aids if roles[i] in selected})
        assert all(material_ids[i] for i in aids)
        expected = {"article_count":len(aids), "primary_material_count":count(PRIMARY_ROLES),
                    "analysis_material_count":count(ANALYSIS_ROLES), "unknown_role_material_count":count({"UNKNOWN"}),
                    "deduped_material_count":len({material_ids[i] for i in aids}), "verified_evidence_count":0}
        for key, value in expected.items():
            assert event[key] == value, (event["event_id"], key, value, event[key])

    return {"comparison_commit":COMMIT, "snapshot_sha256":SNAPSHOT, "articles_checked":len(roles),
            "events_checked":len(events), "role_distribution":dict(Counter(roles.values())),
            "changes":changes}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--migrated", type=Path, required=True)
    args = parser.parse_args()
    assert sha256(args.baseline.read_bytes()).hexdigest() == SNAPSHOT
    with read(args.baseline) as original, read(args.migrated) as migrated:
        print(json.dumps(compare(original, migrated), ensure_ascii=False, indent=2))
