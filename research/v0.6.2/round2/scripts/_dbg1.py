import os
print(os.environ.get("IW_DB_PATH", "<unset>"))
import sqlite3
p = os.environ.get("IW_DB_PATH") or r"E:\Work\search\iw-v062\data\runtime\workbench.db"
print("DB:", p, os.path.exists(p))
c = sqlite3.connect("file:" + p.replace("\\", "/") + "?mode=ro", uri=True)
tabs = [r[0] for r in c.execute("select name from sqlite_master where type='table' order by name")]
print("tables:", len(tabs))
print(tabs)
for t in ("registry_sources", "organizations", "source_groups"):
    if t in tabs:
        cols = [r[1] for r in c.execute("pragma table_info(%s)" % t)]
        print("\n==", t, len(cols), "cols")
        print(cols)
try:
    print("\nregistry_sources rows:", c.execute("select count(*) from registry_sources").fetchone()[0])
    print("enabled:", c.execute("select count(*) from registry_sources where enabled=1").fetchone()[0])
except Exception as e:
    print("ERR", e)
print("\norgs:", c.execute("select count(*) from organizations").fetchone()[0])
print("groups:", c.execute("select count(*) from source_groups").fetchone()[0])
