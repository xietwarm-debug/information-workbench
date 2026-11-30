#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
make_identity_golden.py —— 从**审计库**导出 v0.6.1 P0-1 身份修复的逐行映射（版本化数据迁移输入）

## 为什么要"导数据"而不是"再跑一遍规则"

身份修复规则（"平台域不得作为机构键 → 用机构名 slug"）是确定性的，但它判断
"哪些 org 是平台域 org"时看的是 `organizations.canonical_domain`——这一列来自
**导入顺序**（`ensure_organization` 用第一个引用该 org 的来源 endpoint 定 canonical_domain）。
运行库当年是"先导 141 条、再导 390 条"两批，顺序与一次性导入不同，于是同一个 org
在两次安装里的 canonical_domain 可能不同 → 规则的结果会随导入顺序漂移。

审计结论钉死的是**结果**（哪 70 行落到哪 40 个机构键），所以正确的做法是把
"修复结果"作为版本化数据（`data/migrations/v0.6.2/identity_rekey.json`）交给迁移脚本执行，
同时用规则对每一行做**对拍校验**（`migrate_v062.step_identity_rekey` 的 verify 段）：
数据与规则不一致就报错，而不是"看起来差不多就过"。

## 输出

`data/migrations/v0.6.2/identity_rekey.json`：

    {
      "schema": "iw.identity_rekey/1",
      "generated_from": {"db": ..., "db_sha256":..., "commit": "e7a4ead...",
                          "fix": "v0.6.1/P0-1/fix_org_identity"},
      "rows": [{"source_id","publisher_name","old_organization_id",
                "new_organization_id","independence_key"}...],
      "orgs": [{"organization_id","display_name","canonical_domain","country",
                "homepage","rekeyed_from":[...]}...],
      "soft_delete_orgs": ["org_..."...]
    }

用法（只读审计库；不写任何运行库）：

    python research/v0.6.2/scripts/make_identity_golden.py \
        --audited data/runtime/workbench.db \
        --merged research/v0.6.1/fusion/out/merged_registry.json \
        --out data/migrations/v0.6.2/identity_rekey.json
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


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audited", default=str(REPO / "data" / "runtime" / "workbench.db"))
    ap.add_argument("--merged",
                    default=str(REPO / "research" / "v0.6.1" / "fusion" / "out"
                                / "merged_registry.json"))
    ap.add_argument("--out",
                    default=str(REPO / "data" / "migrations" / "v0.6.2" / "identity_rekey.json"))
    args = ap.parse_args(argv)

    aud = Path(args.audited)
    merged = {r["source_id"]: r for r in
              json.loads(Path(args.merged).read_text(encoding="utf-8"))}
    con = sqlite3.connect(aud)
    con.row_factory = sqlite3.Row
    orgs = {r["organization_id"]: dict(r) for r in con.execute("select * from organizations")}
    rows: list[dict] = []
    rekeyed: dict[str, set[str]] = {}
    for r in con.execute("select source_id, publisher_name, organization_id,"
                         " independence_key from registry_sources"):
        rec = dict(r)
        old = (merged.get(rec["source_id"]) or {}).get("organization_id")
        if not old or old == rec["organization_id"]:
            continue
        rows.append({"source_id": rec["source_id"],
                     "publisher_name": rec["publisher_name"],
                     "old_organization_id": old,
                     "new_organization_id": rec["organization_id"],
                     "independence_key": rec["independence_key"]})
        rekeyed.setdefault(rec["organization_id"], set()).add(old)

    out_orgs = []
    for oid in sorted(rekeyed):
        o = orgs.get(oid)
        if o is None:
            raise SystemExit("[ABORT] 审计库缺少新机构行 %s" % oid)
        out_orgs.append({"organization_id": oid, "display_name": o["display_name"],
                         "canonical_domain": o["canonical_domain"],
                         "country": o["country"], "homepage": o["homepage"],
                         "rekeyed_from": sorted(rekeyed[oid])})
    live = {r[0] for r in con.execute("select distinct organization_id from registry_sources")}
    old_ids = {o for olds in rekeyed.values() for o in olds}
    soft = sorted(r["organization_id"] for r in con.execute(
        "select * from organizations where soft_deleted=1")
        if r["organization_id"] not in live and r["organization_id"] in old_ids)
    con.close()

    doc = {
        "schema": "iw.identity_rekey/1",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generated_from": {
            "db": str(aud).replace(str(REPO), "."),
            "db_sha256": _sha(aud),
            "merged_registry": str(Path(args.merged)).replace(str(REPO), "."),
            "merged_registry_sha256": _sha(Path(args.merged)),
            "commit": COMMIT,
            "fix": "v0.6.1/P0-1/fix_org_identity",
            "rule": ("平台域名不得作为机构键：平台域 org 的行按 "
                     "organization_id_for(publisher_name, 'https://'+platform_domain) 重算；"
                     "primary 行 independence_key=organization_id，非 primary 行=source_group_id；"
                     "source_group_id 不改"),
        },
        "counts": {"rows": len(rows), "orgs": len(out_orgs),
                   "soft_delete_orgs": len(soft)},
        "rows": sorted(rows, key=lambda x: x["source_id"]),
        "orgs": out_orgs,
        "soft_delete_orgs": soft,
    }
    dest = Path(args.out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print("[golden] %s rows=%d orgs=%d soft_delete=%d sha256=%s"
          % (dest, len(rows), len(out_orgs), len(soft), _sha(dest)[:16]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
