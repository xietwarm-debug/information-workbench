"""DEP-01 逐行比较：两个库按 source_id 比较 organization_id / source_group_id / publisher_key。"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

OUT = Path(r"E:\Work\search\iw-v062\research\v0.6.2\records\deploy_repro")
FIELDS = ("organization_id", "source_group_id", "publisher_key", "publisher_name",
          "endpoint_kind", "enabled")


def table(db: str) -> dict:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    rows = {r["source_id"]: {f: r[f] for f in FIELDS}
            for r in con.execute("select * from registry_sources")}
    con.close()
    return rows


def compare(a: dict, b: dict, label_a: str, label_b: str) -> dict:
    only_a = sorted(set(a) - set(b))
    only_b = sorted(set(b) - set(a))
    diffs = []
    key_fields = ("organization_id", "source_group_id", "publisher_key")
    for sid in sorted(set(a) & set(b)):
        d = {}
        for f in key_fields:
            if a[sid][f] != b[sid][f]:
                d[f] = [a[sid][f], b[sid][f]]
        if d:
            diffs.append({"source_id": sid, "diff": d})
    return {"a": label_a, "b": label_b, "rows_a": len(a), "rows_b": len(b),
            "only_in_a": only_a[:20], "only_in_b": only_b[:20],
            "identity_diff_count": len(diffs), "identity_diffs": diffs[:20],
            "identical": not only_a and not only_b and not diffs}


if __name__ == "__main__":
    pairs = []
    args = sys.argv[1:]
    for i in range(0, len(args), 2):
        pairs.append((args[i], args[i + 1]))
    res = []
    for a, b in pairs:
        res.append(compare(table(a), table(b), Path(a).name, Path(b).name))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "dep01_row_compare.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    for r in res:
        print("%-28s vs %-28s rows %d/%d only_a=%d only_b=%d identity_diffs=%d identical=%s"
              % (r["a"], r["b"], r["rows_a"], r["rows_b"], len(r["only_in_a"]),
                 len(r["only_in_b"]), r["identity_diff_count"], r["identical"]))
        for d in r["identity_diffs"][:5]:
            print("   ", d)
