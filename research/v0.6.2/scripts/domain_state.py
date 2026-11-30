from __future__ import annotations

import os
import sqlite3
import sys

sys.stdout.reconfigure(encoding="utf-8")
db = os.environ.get("IW_DB_PATH") or r"E:\Work\search\iw-v062\data\runtime\v062_deploy.db"
con = sqlite3.connect(db)
q = "select count(*) from articles where primary_domain like '%.%'"
print("db", db)
print("host-form primary_domain:", con.execute(q).fetchone()[0])
print("articles with source_host:", con.execute(
    "select count(*) from articles where source_host is not null").fetchone()[0])
print("distinct primary_domain:", con.execute(
    "select count(distinct primary_domain) from articles").fetchone()[0])
