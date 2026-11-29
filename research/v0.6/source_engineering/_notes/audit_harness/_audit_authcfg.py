import sqlite3

DB = "file:E:/Work/search/information-workbench/data/runtime/workbench.db?mode=ro"
con = sqlite3.connect(DB, uri=True)
con.row_factory = sqlite3.Row
rows = con.execute("SELECT source_id, adapter, adapter_config FROM registry_sources").fetchall()
qk = [dict(r) for r in rows if r["adapter_config"] and "query_key" in str(r["adapter_config"])]
print("sources with adapter_config.query_key:", len(qk))
print("adapters in use:", sorted({str(r["adapter"]) for r in rows}))
auths = [dict(r) for r in rows if r["adapter_config"] and "auth" in str(r["adapter_config"])]
print("sources with any auth_* config:", len(auths))
print("auth_ref not null:", con.execute(
    "SELECT COUNT(*) FROM registry_sources WHERE auth_ref IS NOT NULL").fetchone()[0])
con.close()
