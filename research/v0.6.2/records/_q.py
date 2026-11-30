"""临时查询脚本（不属于交付物，仅用于勘察副本数据）。"""
import os
import sqlite3
import sys

DB = sys.argv[1] if len(sys.argv) > 1 else r"E:\Work\search\iw-v062\data\runtime\v062_col.db"
SQL = sys.argv[2]
con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
for row in con.execute(SQL).fetchall():
    print(tuple(row))
