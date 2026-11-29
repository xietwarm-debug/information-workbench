"""
recollect_after_fix.py — 清掉 Stage G 第一轮"无正文"入库产物，修复后重新采集。

为什么必须清：第一轮采集时 `ingest_bridge` 没有详情页兜底，167 条材料的 `clean_content` 长度全为 0，
下游聚类/弱信号按"正文不足"直接跳过。修复后若不清理，这些行会因为 canonical URL / content_hash
命中而**永远不再重新抓正文**（去重把它们当成已入库）。

只删"本轮新增 + 无正文 + 带 registry_source_id"的行，v0.5 历史数据一行不动。
用原生 sqlite3 执行删除（SQLAlchemy 2.0 的 text() 不接受位置参数列表）。
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

DB = Path(r"E:\Work\search\information-workbench\data\runtime\workbench.db")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--baseline-id", type=int, default=2571)
    args = ap.parse_args(argv)

    con = sqlite3.connect(str(DB))
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT article_id, original_title, source_metadata FROM articles "
        "WHERE article_id > ?", (args.baseline_id,)).fetchall()
    ids = []
    for r in rows:
        meta = r["source_metadata"] or ""
        if "registry_source_id" not in str(meta):
            continue
        body_len = con.execute("SELECT length(COALESCE(clean_content,'')) n FROM articles "
                               "WHERE article_id=?", (r["article_id"],)).fetchone()["n"]
        if not body_len:
            ids.append(r["article_id"])

    print("total_new=%d empty_and_registry=%d" % (len(rows), len(ids)))
    if args.dry_run:
        for r in rows[:5]:
            if r["article_id"] in set(ids):
                print("  ", r["article_id"], (r["original_title"] or "")[:50])
        return 0
    if not ids:
        print("无需清理")
        return 0

    has_emb = con.execute("SELECT name FROM sqlite_master WHERE type='table' "
                          "AND name='article_analysis'").fetchone() is not None
    x = 0
    for aid in ids:
        con.execute("DELETE FROM articles_fts WHERE rowid=?", (aid,))
        con.execute("DELETE FROM user_article_state WHERE article_id=?", (aid,))
        con.execute("DELETE FROM material_links WHERE article_id=?", (aid,))
        con.execute("DELETE FROM event_articles WHERE article_id=?", (aid,))
        if has_emb:
            con.execute("DELETE FROM article_analysis WHERE article_id=?", (aid,))
        con.execute("DELETE FROM articles WHERE article_id=?", (aid,))
        x += 1
    con.commit()
    left = con.execute("SELECT COUNT(*) c FROM articles WHERE article_id > ?",
                       (args.baseline_id,)).fetchone()["c"]
    print("deleted=%d remaining_new=%d" % (x, left))
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
