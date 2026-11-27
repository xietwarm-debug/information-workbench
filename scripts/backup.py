#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
backup.py —— 数据库备份与恢复（SQLite 在线备份 API，WAL 安全）

用法：
  python scripts/backup.py                       # 备份到 data/runtime/backups/
  python scripts/backup.py --list                # 列出备份
  python scripts/backup.py --restore <file>      # 恢复（先自动备份当前库）
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings  # noqa: E402


def do_backup(target: str | None = None) -> Path:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = Path(target) if target else settings.data_dir / "backups" / ("workbench_%s.db" % ts)
    out.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(str(settings.db_path))
    dst = sqlite3.connect(str(out))
    try:
        with dst:
            src.backup(dst)
    finally:
        src.close()
        dst.close()
    print("备份完成：%s（%.1f KB）" % (out, out.stat().st_size / 1024))
    return out


def do_restore(src: str) -> None:
    p = Path(src)
    if not p.exists():
        raise SystemExit("备份文件不存在：%s" % src)
    safety = do_backup()
    for suffix in ("-wal", "-shm"):
        f = Path(str(settings.db_path) + suffix)
        if f.exists():
            f.unlink()
    shutil.copy2(p, settings.db_path)
    print("已从 %s 恢复；恢复前的库已备份到 %s" % (p, safety))


def do_list() -> None:
    d = settings.data_dir / "backups"
    if not d.exists():
        print("还没有备份")
        return
    for f in sorted(d.glob("*.db"), reverse=True):
        print("%-60s %.1f KB" % (f.name, f.stat().st_size / 1024))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--restore")
    a = ap.parse_args()
    if a.list:
        do_list()
    elif a.restore:
        do_restore(a.restore)
    else:
        do_backup(a.target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
