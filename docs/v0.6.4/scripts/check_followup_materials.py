"""Compare corrected rules to the published 0018 snapshot, without writing to SQLite."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
from app.material_evidence import classify_material
from app.processing.readability import is_template_only


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    sha = hashlib.sha256(args.snapshot.read_bytes()).hexdigest()
    assert sha == "656ad79439191a818a8fca9984de09cbf8f2c4f624690e1109dc1a12c87313ae"
    baseline = ROOT / "docs/v0.6.4/evidence/impact/materials.jsonl"
    old = {r["article_id"]: r for r in map(json.loads, baseline.read_text("utf8").splitlines())}
    changes, shell, deposits = [], [], []
    roles = Counter()
    con = sqlite3.connect(args.snapshot.resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    for row in con.execute("select * from articles order by article_id"):
        article = SimpleNamespace(**dict(row))
        article.source_metadata = json.loads(article.source_metadata or "{}") or {}
        material = classify_material(article)
        aid = article.article_id
        roles[material["role"]] += 1
        if is_template_only(article.clean_content):
            shell.append(aid)
        if material["rule_id"] == "ZENODO_DATASET":
            deposits.append(aid)
        if material["role"] != old[aid]["role"]:
            changes.append([aid, old[aid]["role"], material["role"], material["rule_id"]])
    con.close()
    assert shell == [425, 426, 427] and 134 in deposits
    assert {136, 2543} <= {r[0] for r in changes if r[2] == "UNKNOWN"}
    result = dict(input_sha256=sha, count=sum(roles.values()), roles=roles, template_only=shell,
                  zenodo_retained=deposits, role_change_columns=["article_id","old","new","rule"],
                  role_changes=changes)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    print(dict(roles), len(changes), "role changes")


if __name__ == "__main__":
    main()
