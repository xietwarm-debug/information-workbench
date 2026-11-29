import sqlite3

DB = r"E:/Work/search/information-workbench/data/runtime/workbench.db"
con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
con.row_factory = sqlite3.Row
print("source_health rows with backoff_until:",
      con.execute("SELECT COUNT(*) FROM source_health WHERE backoff_until IS NOT NULL").fetchone()[0])
for r in con.execute("SELECT source_id, backoff_until, breaker_state, consecutive_failures "
                     "FROM source_health WHERE backoff_until IS NOT NULL LIMIT 10"):
    print("  ", dict(r))
print("breaker open:", con.execute(
    "SELECT COUNT(*) FROM source_health WHERE breaker_state='open'").fetchone()[0])
print("next_half_open not null:", con.execute(
    "SELECT COUNT(*) FROM source_health WHERE next_half_open_at IS NOT NULL").fetchone()[0])
print("sample rows:", [dict(r) for r in con.execute(
    "SELECT source_id, backoff_until, next_half_open_at, last_error_at, breaker_state "
    "FROM source_health LIMIT 3")])
con.close()
