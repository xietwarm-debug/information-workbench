#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
reprocess.py —— 批量重算文章的价值分层 / 时间状态 / 语言识别（断点续跑）

用法：
  python scripts/reprocess.py --stats            # 只看当前分布
  python scripts/reprocess.py --all              # 全量重算（可重复执行）
  python scripts/reprocess.py --limit 200        # 只处理前 200 条
  python scripts/reprocess.py --article 1234     # 单条
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings                       # noqa: E402
from app.db import raw_connect                         # noqa: E402
from app.quality import assess_service                 # noqa: E402


def show_stats() -> None:
    con = raw_connect()
    try:
        print("文章总数:", con.execute("SELECT COUNT(*) FROM articles").fetchone()[0])
        for col, name in (("value_tier", "价值层级"), ("time_state", "时间状态"),
                          ("content_kind", "内容类型"), ("original_language", "语言")):
            rows = con.execute("SELECT COALESCE(%s,'(NULL)'), COUNT(*) FROM articles "
                               "GROUP BY 1 ORDER BY 2 DESC" % col).fetchall()
            print("%s: %s" % (name, dict(rows)))
        null_tier = con.execute("SELECT COUNT(*) FROM articles WHERE value_tier IS NULL"
                                ).fetchone()[0]
        print("尚未评估:", null_tier)
    finally:
        con.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--article", type=int, default=0)
    ap.add_argument("--stats", action="store_true")
    a = ap.parse_args()
    if a.stats or (not a.all and not a.limit and not a.article):
        show_stats()
        if not (a.all or a.limit or a.article):
            return 0
    if a.article:
        r = assess_service.assess_article_id(a.article)
        print(json.dumps(r, ensure_ascii=False, indent=1, default=str))
        return 0
    prog = settings.data_dir / "reprocess_progress.json"
    if a.all and prog.exists():
        prog.unlink()      # 全量重算：从头开始
    r = assess_service.reprocess(limit=a.limit or None, only_missing=False, progress_path=prog)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    show_stats()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
