"""
backfill_provenance_notes.py — 把融合登记表里的数据提供方写进 `registry_sources.notes`。

为什么需要：`ingest_bridge.provenance_shell()` 只从 `RegistrySource.notes` / `adapter_config`
读取 provider/provider_record_id（不臆造）。而 import 阶段没有把融合层的 `provenance` 落库，
导致新入库材料的 `source_metadata.provider` 为 null——虽然有 `registry_source_id` 可回溯，
但"这条材料来自哪个数据提供方"必须显式可查。
本脚本只补 notes，不改任何采集结果；对已入库材料**不追溯改写**（历史保持原样，避免伪造）。
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

REPO = Path(r"E:\Work\search\information-workbench")
DB = REPO / "data/runtime/workbench.db"
MERGED = REPO / "research/v0.6.1/fusion/out/merged_registry_with_probes.json"


def main() -> int:
    recs = json.loads(MERGED.read_text(encoding="utf-8"))
    con = sqlite3.connect(str(DB))
    con.row_factory = sqlite3.Row
    updated = 0
    for r in recs:
        prov = r.get("provenance") or {}
        provider = prov.get("provider")
        if not provider:
            continue
        sid = r.get("source_id")
        row = con.execute("SELECT notes FROM registry_sources WHERE source_id=?", (sid,)).fetchone()
        if row is None:
            continue
        existing = row["notes"] or ""
        if "provider=" in existing:
            continue
        payload = json.dumps({"provider": provider,
                              "provider_record_id": prov.get("provider_record_id"),
                              "research_verification": prov.get("research_verification")},
                             ensure_ascii=False)
        con.execute("UPDATE registry_sources SET notes=? WHERE source_id=?",
                    ((existing + "；" if existing else "") + "provenance=" + payload, sid))
        updated += 1
    con.commit()
    print("provenance notes updated:", updated)
    for r in con.execute("SELECT source_id, substr(notes,1,90) n FROM registry_sources "
                         "WHERE enabled=1 ORDER BY source_id LIMIT 4"):
        print("  ", r["source_id"], r["n"])
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
