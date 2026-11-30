#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
make_registry_identity_reference.py —— 从审计库导出"来源身份关系"参考快照（DEP-01 验收基准）

## 为什么要它

DEP-01 的验收是"空库安装与升级库按 `source_id` 逐行比较 org/group/publisher 一致"。
"一致"必须有个**外部基准**，否则两个都跑错的库也能互相对上。基准就是审计库
（v0.6.1 基线 `e7a4ead` 的运行副本）里这 390 条来源的身份关系。

导出内容只有注册中心元数据（`source_id / organization_id / source_group_id /
publisher_key`），**不含任何用户私有数据**（文章、笔记、简报一概不导）。

## 输出

* `backend/tests/fixtures/v062_registry_identity_reference.json` —— 测试用基准（390 行）
* `research/v0.6.2/records/deploy_repro/registry_identity_audited.json` —— 证据副本（带来源指纹）

用法：

    python research/v0.6.2/scripts/make_registry_identity_reference.py \
        --audited data/runtime/workbench.db
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
COMMIT = "e7a4ead205daf439e319abe4fb0b69216fd6cd18"
FIELDS = ("source_id", "organization_id", "source_group_id", "publisher_key")


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audited", default=str(REPO / "data" / "runtime" / "workbench.db"))
    ap.add_argument("--out",
                    default=str(REPO / "backend" / "tests" / "fixtures"
                                / "v062_registry_identity_reference.json"))
    ap.add_argument("--records",
                    default=str(REPO / "research" / "v0.6.2" / "records" / "deploy_repro"
                                / "registry_identity_audited.json"))
    args = ap.parse_args(argv)

    aud = Path(args.audited)
    con = sqlite3.connect(aud)
    con.row_factory = sqlite3.Row
    rows = [{k: r[k] for k in FIELDS} for r in con.execute(
        "select %s from registry_sources order by source_id" % ", ".join(FIELDS))]
    orgs = con.execute("select count(*) from organizations").fetchone()[0]
    groups = con.execute("select count(*) from source_groups").fetchone()[0]
    con.close()

    doc = {
        "schema": "iw.registry_identity_reference/1",
        "note": ("审计库（v0.6.1 基线）的 390 条来源身份关系快照；只含注册中心元数据，"
                 "不含任何用户私有数据"),
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": {"db": str(aud).replace(str(REPO), "."), "db_sha256": _sha(aud),
                   "commit": COMMIT},
        "counts": {"sources": len(rows), "organizations": orgs, "source_groups": groups},
        "rows": rows,
    }
    for dest in (Path(args.out), Path(args.records)):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        print("[reference] %s  sources=%d sha256=%s" % (dest, len(rows), _sha(dest)[:16]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
