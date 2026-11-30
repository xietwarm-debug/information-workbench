#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
rebuild_delivery.py —— 用**审定映射**重建融合交付文件，并做"空库导入 vs 升级库"逐行对账

审计 ID-01 的收尾动作（两件事，一件脚本两个子命令）：

  1. `rebuild`：把 `research/v0.6.1/fusion/out/merged_registry_with_probes.json` 的
     身份字段（organization_id / publisher_id / source_group_id / independence_key /
     publisher_role）按**唯一解析服务**重写，输出**新版本文件**
     `research/v0.6.2/fusion/out/merged_registry_with_probes.v2.json`；
     同时给每条记录加 `identity` 块（规则/状态/证据/平台主机/关联机构），
     让"托管平台 / 原始发布者 / 所属机构 / 关联机构"在**数据结构上**分得开。
     原文件不改写（v0.6.1 交付物保持可追溯）。

  2. `verify`：在**两份库**上验证一致性
       * 空库：`data/runtime/v062_ident_empty.db`（`schema.create_all()` 建库 + 导入 v2 文件）
       * 升级库：`data/runtime/v062_ident_upgraded.db`（运行库副本 + identity_migration.py）
     按 `source_id` 逐行比较 org/group/publisher/independence/publisher_role，
     输出差异清单与计数。

用法（backend 目录，PYTHONPATH=.）：

    python ../research/v0.6.2/scripts/rebuild_delivery.py rebuild
    python ../research/v0.6.2/scripts/rebuild_delivery.py verify
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.identity_service import resolver  # noqa: E402
from app.identity_service import rules as R  # noqa: E402

SRC_V1 = REPO / "research" / "v0.6.1" / "fusion" / "out" / "merged_registry_with_probes.json"
OUT_V2 = REPO / "research" / "v0.6.2" / "fusion" / "out" / "merged_registry_with_probes.v2.json"
OUT_V2_MANIFEST = REPO / "research" / "v0.6.2" / "fusion" / "out" / "manifest.json"
RECORDS = REPO / "research" / "v0.6.2" / "records"
EMPTY_DB = REPO / "data" / "runtime" / "v062_ident_empty.db"
UPGRADED_DB = REPO / "data" / "runtime" / "v062_ident_upgraded.db"
IDENTITY_FIELDS = ("organization_id", "publisher_id", "source_group_id", "independence_key",
                   "publisher_role")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------- rebuild
def rebuild(source: Path = SRC_V1, out: Path = OUT_V2) -> dict:
    rules = R.load()
    records = json.loads(source.read_text(encoding="utf-8"))
    changed = {"organization_id": 0, "publisher_id": 0, "source_group_id": 0,
               "independence_key": 0, "publisher_role": 0}
    by_rule: dict[str, int] = {}
    needs_review = []
    rebuilt = []
    for rec in records:
        homepages = [rec.get("endpoint") or ""]
        for alt in (rec.get("alt_endpoints") or []):
            if isinstance(alt, str):
                homepages.append(alt)
            elif isinstance(alt, dict) and alt.get("url"):
                homepages.append(alt["url"])
        legal = str(rec.get("organization_name") or "")
        publisher_name = str(rec.get("publisher_name") or "")
        org = resolver.resolve_organization(legal or publisher_name, homepages[0],
                                          publisher_name=publisher_name or None,
                                          extra_homepages=homepages[1:], rules=rules)
        pub = resolver.resolve_publisher(publisher_name or legal, homepages[0],
                                        organization_id=org.organization_id, rules=rules)
        role = str(rec.get("publisher_role") or "primary")
        group_id = rec.get("source_group_id") or rec.get("source_id")
        independence = org.organization_id if role == "primary" else group_id
        # 发布主体键**保持不变**：v0.6.2 Phase C 只重订机构层（ID-01/ID-02），
        # publisher 层用的是"官方站点域名 + 署名"，历史交付物已与运行库逐行一致（漂移 0），
        # 重算只会引入无意义的键漂移。缺失时才用解析服务补。
        publisher_key = rec.get("publisher_id") or pub.publisher_key
        new_identity = {
            "organization_id": org.organization_id,
            "publisher_id": publisher_key,
            "source_group_id": group_id,
            "independence_key": independence,
            "publisher_role": role,
        }
        for field, value in new_identity.items():
            if (rec.get(field) or "") != (value or ""):
                changed[field] = changed.get(field, 0) + 1
        by_rule[org.rule] = by_rule.get(org.rule, 0) + 1
        renewed = dict(rec)
        renewed.update(new_identity)
        # 审计块写进 `provenance`（06 schema 允许 provenance 扩展字段），
        # 而不是新增顶层字段——否则交付文件不再通过 06 schema，也就无法被 import_service 导入。
        prov = dict(renewed.get("provenance") or {})
        prov["identity"] = {
            "rules_version": rules.version,
            "rules_sha256": rules.sha256,
            "organization_rule": org.rule,
            "organization_status": org.status,
            "organization_evidence": org.evidence,
            "platform_host": org.platform_host,
            "related_organization_ids": list(org.related_organization_ids),
            "publisher_hosted_on_platform": bool(org.platform_host),
            "publisher_key_resolved": pub.publisher_key,
            "publisher_key_kept_from_v061": publisher_key == rec.get("publisher_id"),
            "uncertain": org.uncertain,
            "material_identity_note": ("材料身份见 articles.source_identity / material_links；"
                                       "正文引用只是 cites 关系边，不改变材料身份（SIG-04）"),
        }
        renewed["provenance"] = prov
        if org.uncertain or org.status != "confirmed":
            needs_review.append({"source_id": rec.get("source_id"),
                                 "publisher_name": publisher_name,
                                 "organization_id": org.organization_id,
                                 "rule": org.rule, "status": org.status,
                                 "evidence": org.evidence})
        rebuilt.append(renewed)

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rebuilt, ensure_ascii=False, indent=1), encoding="utf-8")
    manifest = {
        "generated_at": _now(),
        "source": str(source.relative_to(REPO)),
        "output": str(out.relative_to(REPO)),
        "records": len(rebuilt),
        "rules": rules.summary(),
        "changed_fields": changed,
        "organization_rule_histogram": by_rule,
        "needs_review": len(needs_review),
        "note": ("以审定映射（规则文件 + identity_service.resolver）重建身份字段；"
                 "v0.6.1 原文件保持不变以便追溯"),
    }
    OUT_V2_MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                               encoding="utf-8")
    RECORDS.mkdir(parents=True, exist_ok=True)
    (RECORDS / "delivery_rebuild.json").write_text(
        json.dumps({**manifest, "needs_review_items": needs_review}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    return manifest


# --------------------------------------------------------------------- empty DB import
def build_empty_db(db_path: Path, delivered: Path) -> dict:
    """在指定文件上建空库并导入 v2 交付文件（走标准 import_service 流程）。"""
    if db_path.exists():
        db_path.unlink()
    os.environ["IW_DB_PATH"] = str(db_path)
    # 重新导入 app.* —— IW_DB_PATH 只在首次 import 时读取，故这里用子进程语义：
    for mod in [m for m in list(sys.modules) if m == "app" or m.startswith("app.")]:
        del sys.modules[mod]
    from app.internal.schema import create_all, ensure_defaults  # noqa: E402
    from app.db import SessionLocal  # noqa: E402
    from app.registry import import_service  # noqa: E402

    create_all()
    try:
        ensure_defaults()
    except Exception:  # noqa: BLE001
        pass
    content = delivered.read_text(encoding="utf-8")
    with SessionLocal() as session:
        dry = import_service.run_dry_run(session, content=content, fmt="json", mode="merge",
                                         source_kind="json", actor="rebuild_delivery",
                                         filename=delivered.name)
        summary = dry["summary"]
        session.commit()
        batch_id = dry["batch_id"]
        out = import_service.commit_batch(session, batch_id, actor="rebuild_delivery")
        session.commit()
    return {"db": str(db_path), "dry_run": {k: summary.get(k) for k in
                                            ("total", "valid", "errors", "warnings", "new",
                                             "updated", "identity_drift",
                                             "identity_needs_review")},
            "commit": {k: out.get(k) for k in ("status", "created", "updated", "skipped")}}


def dump_identity(db_path: Path) -> dict:
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    try:
        rows = {r["source_id"]: {k: r[k] for k in
                                 ("organization_id", "publisher_key", "source_group_id",
                                  "independence_key", "publisher_role")}
                for r in con.execute("SELECT source_id, organization_id, publisher_key,"
                                     " source_group_id, independence_key, publisher_role"
                                     " FROM registry_sources")}
        orgs = {r[0] for r in con.execute("SELECT organization_id FROM organizations"
                                          " WHERE soft_deleted=0").fetchall()}
        groups = {r[0] for r in con.execute("SELECT group_id FROM source_groups").fetchall()}
    finally:
        con.close()
    return {"rows": rows, "organizations": orgs, "groups": groups}


def compare(empty_db: Path, upgraded_db: Path, delivered: Path) -> dict:
    empty = dump_identity(empty_db)
    up = dump_identity(upgraded_db)
    common = sorted(set(empty["rows"]) & set(up["rows"]))
    diffs = []
    for sid in common:
        a, b = empty["rows"][sid], up["rows"][sid]
        bad = {k: [a.get(k), b.get(k)] for k in
               ("organization_id", "publisher_key", "source_group_id", "independence_key",
                "publisher_role") if (a.get(k) or "") != (b.get(k) or "")}
        if bad:
            diffs.append({"source_id": sid, "fields": bad})
    delivered_rows = json.loads(delivered.read_text(encoding="utf-8"))
    file_vs_upgraded = []
    # 交付文件里的列名沿用 07/08 契约（publisher_id），库内列名是 publisher_key：
    # 二者语义相同（发布主体键），比较时必须映射，否则会把 390 行都误报成差异。
    file_to_db = (("organization_id", "organization_id"), ("publisher_id", "publisher_key"),
                  ("source_group_id", "source_group_id"),
                  ("independence_key", "independence_key"),
                  ("publisher_role", "publisher_role"))
    for rec in delivered_rows:
        sid = rec["source_id"]
        if sid not in up["rows"]:
            continue
        target = up["rows"][sid]
        bad = {f: [rec.get(f), target.get(db)] for f, db in file_to_db
               if (rec.get(f) or "") != (target.get(db) or "")}
        if bad:
            file_vs_upgraded.append({"source_id": sid, "fields": bad})
    return {
        "generated_at": _now(),
        "empty_db": {"path": str(empty_db), "sources": len(empty["rows"]),
                     "organizations": len(empty["organizations"]),
                     "groups": len(empty["groups"])},
        "upgraded_db": {"path": str(upgraded_db), "sources": len(up["rows"]),
                        "organizations": len(up["organizations"]),
                        "groups": len(up["groups"])},
        "compared_sources": len(common),
        "empty_vs_upgraded_diff_rows": len(diffs),
        "delivery_vs_upgraded_diff_rows": len(file_vs_upgraded),
        "consistent": not diffs and not file_vs_upgraded,
        "diffs": diffs[:200],
        "delivery_diffs": file_vs_upgraded[:200],
    }


def verify(empty_db: Path, upgraded_db: Path, delivered: Path) -> dict:
    report = {"generated_at": _now(), "files": {
        "empty_db": str(empty_db), "upgraded_db": str(upgraded_db),
        "delivery": str(delivered)}}
    report["empty_import"] = build_empty_db(empty_db, delivered)
    mode = os.environ.get("IW_VERIFY_MODE", "dump")
    if mode == "dump":
        # 空库构建已切换到本进程的 app.*；升级库用纯 sqlite 读取（进程内已无 app.* 之外冲突）
        report.update(compare(empty_db, upgraded_db, delivered))
    RECORDS.mkdir(parents=True, exist_ok=True)
    (RECORDS / "empty_vs_upgraded.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="重建交付文件 / 空库对账")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rb = sub.add_parser("rebuild")
    rb.add_argument("--source", default=str(SRC_V1))
    rb.add_argument("--out", default=str(OUT_V2))
    vf = sub.add_parser("verify")
    vf.add_argument("--empty-db", default=str(EMPTY_DB))
    vf.add_argument("--upgraded-db", default=str(UPGRADED_DB))
    vf.add_argument("--delivery", default=str(OUT_V2))
    args = ap.parse_args(argv)

    if args.cmd == "rebuild":
        out = rebuild(Path(args.source), Path(args.out))
    else:
        out = verify(Path(args.empty_db), Path(args.upgraded_db), Path(args.delivery))
    print(json.dumps(out, ensure_ascii=False, indent=1)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
