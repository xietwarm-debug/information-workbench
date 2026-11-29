"""
fix_legacy_chain.py — P1-2：修正 legacy 三件套不同链 + 清理孤儿骨架行（幂等）。

判据：
  1. 以 `endpoint` 行为真源：`legacy_pub_id` 必须等于 `endpoint.pub_id`，
     `legacy_ch_id` 必须等于 `endpoint.ch_id`；不一致就改 registry 行（不动 endpoint）。
  2. 清理孤儿：`source='v0.6.1/ingest_bridge'` 的 publisher 若 0 channel / 0 endpoint /
     0 article，且没有被任何 registry 行的 legacy_pub_id 引用 → 删除；
     对应 AUTO_REGISTRY 的 0 endpoint channel 一并删除。
用法：--dry-run / --apply
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

DB = Path(r"E:\Work\search\information-workbench\data\runtime\workbench.db")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    con = sqlite3.connect(str(DB))
    con.row_factory = sqlite3.Row

    fixed = []
    rows = con.execute("SELECT source_id, legacy_pub_id, legacy_ch_id, legacy_ep_id "
                       "FROM registry_sources WHERE legacy_ep_id != '' AND legacy_ep_id IS NOT NULL"
                       ).fetchall()
    for r in rows:
        ep = con.execute("SELECT ep_id, pub_id, ch_id FROM endpoint WHERE ep_id=?",
                         (r["legacy_ep_id"],)).fetchone()
        if ep is None:
            continue
        if r["legacy_pub_id"] != ep["pub_id"] or r["legacy_ch_id"] != ep["ch_id"]:
            fixed.append((r["source_id"], r["legacy_pub_id"], r["legacy_ch_id"],
                          ep["pub_id"], ep["ch_id"]))

    print("三件套不同链:", len(fixed))
    for f in fixed:
        print("  %-24s pub %s→%s  ch %s→%s" % f)

    orphans = con.execute("""
        SELECT p.pub_id, p.name FROM publisher p
        WHERE p.source LIKE 'v0.6.1%'
          AND NOT EXISTS (SELECT 1 FROM channel c WHERE c.pub_id = p.pub_id)
          AND NOT EXISTS (SELECT 1 FROM endpoint e WHERE e.pub_id = p.pub_id)
          AND NOT EXISTS (SELECT 1 FROM articles a WHERE a.pub_id = p.pub_id)
          AND NOT EXISTS (SELECT 1 FROM registry_sources r WHERE r.legacy_pub_id = p.pub_id)
    """).fetchall()
    print("孤儿 publisher:", [(o["pub_id"], o["name"]) for o in orphans])

    empty_channels = con.execute("""
        SELECT c.ch_id FROM channel c
        WHERE c.status='AUTO_REGISTRY'
          AND NOT EXISTS (SELECT 1 FROM endpoint e WHERE e.ch_id = c.ch_id)
          AND NOT EXISTS (SELECT 1 FROM articles a WHERE a.ch_id = c.ch_id)
          AND NOT EXISTS (SELECT 1 FROM registry_sources r WHERE r.legacy_ch_id = c.ch_id)
    """).fetchall()
    print("空 channel:", [c["ch_id"] for c in empty_channels])

    if not args.apply:
        print("\n(dry-run：未写入)")
        return 0

    for sid, _op, _oc, npub, nch in fixed:
        con.execute("UPDATE registry_sources SET legacy_pub_id=?, legacy_ch_id=? WHERE source_id=?",
                    (npub, nch, sid))
    for o in orphans:
        con.execute("DELETE FROM publisher WHERE pub_id=?", (o["pub_id"],))
    for c in empty_channels:
        con.execute("DELETE FROM channel WHERE ch_id=?", (c["ch_id"],))
    con.commit()
    print("\napplied: 修正 %d 行，删除 %d 个孤儿 publisher、%d 个空 channel"
          % (len(fixed), len(orphans), len(empty_channels)))
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
