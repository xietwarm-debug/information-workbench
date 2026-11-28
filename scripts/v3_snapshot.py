#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v3_snapshot.py —— 生成**脱敏**的可复现数据库快照

删除/清空的内容：
  · notes（用户笔记正文）
  · user_article_state（收藏/已读等个人状态）
  · user_event_state（事件笔记/标签/关注）
  · app_settings 中含 key/token/secret/password 的项
  · ai_usage_logs.error 里的敏感片段（保留计数与 credits，删除原始报文）
保留：文章、机构、信源、分析结果、事件、证据、主张、进展、聚类审计 —— 这些是复现评测与
  验证事件档案所必需的公开信息（都来自公开发布的一手信源）。
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
SRC = ROOT / "data" / "runtime" / "workbench.db"
DST = ROOT / "evidence" / "v0.3" / "db_snapshot_desensitized.db"


def main() -> int:
    DST.parent.mkdir(parents=True, exist_ok=True)
    if DST.exists():
        DST.unlink()
    src = sqlite3.connect(str(SRC), timeout=60)
    dst = sqlite3.connect(str(DST))
    with dst:
        src.backup(dst)
    src.close()
    con = dst
    con.row_factory = sqlite3.Row
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    report = {}
    with con:
        if "notes" in tables:
            n = con.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
            con.execute("DELETE FROM notes")
            report["notes_deleted"] = n
        if "user_article_state" in tables:
            n = con.execute("SELECT COUNT(*) FROM user_article_state").fetchone()[0]
            con.execute("DELETE FROM user_article_state")
            report["user_article_state_deleted"] = n
        if "user_event_state" in tables:
            n = con.execute("SELECT COUNT(*) FROM user_event_state").fetchone()[0]
            con.execute("DELETE FROM user_event_state")
            report["user_event_state_deleted"] = n
        if "event_watchlist" in tables:
            con.execute("DELETE FROM event_watchlist")
        if "app_settings" in tables:
            cols = [r[1] for r in con.execute("PRAGMA table_info(app_settings)")]
            keycol = "key" if "key" in cols else cols[1]
            n = con.execute(
                "DELETE FROM app_settings WHERE lower(%s) LIKE '%%key%%' "
                "OR lower(%s) LIKE '%%token%%' OR lower(%s) LIKE '%%secret%%' "
                "OR lower(%s) LIKE '%%password%%'" % (keycol, keycol, keycol, keycol)).rowcount
            report["settings_secrets_deleted"] = n
        if "ai_usage_logs" in tables:
            con.execute("UPDATE ai_usage_logs SET error = '[redacted]' WHERE error IS NOT NULL")
            report["ai_error_redacted"] = True
    con.execute("VACUUM")
    size = DST.stat().st_size / 1048576.0
    print("snapshot:", DST)
    print("size MB: %.1f" % size)
    print("actions:", report)
    # 自检：确认没有笔记与密钥残留
    con2 = sqlite3.connect(str(DST))
    left = {}
    for t in ("notes", "user_article_state", "user_event_state"):
        if t in tables:
            left[t] = con2.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
    leaks = con2.execute(
        "SELECT COUNT(*) FROM ai_usage_logs WHERE error LIKE '%sk-%'").fetchone()[0] \
        if "ai_usage_logs" in tables else 0
    print("remaining personal rows:", left, "| key-like errors:", leaks)
    con2.close()
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
