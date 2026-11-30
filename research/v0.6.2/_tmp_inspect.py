import sqlite3, json, sys

con = sqlite3.connect(r"E:\Work\search\iw-v062\data\runtime\workbench.db")
rows = list(con.execute("SELECT name, sql FROM sqlite_master WHERE type='table'"))
for name, sql in rows:
    print("===", name, "|", (sql or "").replace("\n", " ")[:400])
print()
print("--- registry_sources count:", list(con.execute("SELECT COUNT(*) FROM registry_sources"))[0])
print("--- columns:")
for r in con.execute("PRAGMA table_info(registry_sources)"):
    print("   ", r[1], r[2])
