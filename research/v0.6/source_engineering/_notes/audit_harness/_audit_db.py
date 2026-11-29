"""Read-only live-DB integrity check (audit). Opens sqlite with mode=ro; never writes.

Run: PYTHONPATH=. ..\\.venv\\Scripts\\python.exe tests\\_audit_db.py
"""
from __future__ import annotations

import sqlite3

DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"

con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True, timeout=10)
con.row_factory = sqlite3.Row


def one(sql, *args):
    return con.execute(sql, args).fetchone()[0]


print("--- baseline (v0.5 expectation) ---")
for t in ("articles", "endpoint", "publisher", "event", "subscription"):
    try:
        print("  %-14s %s" % (t, one('SELECT COUNT(*) FROM "%s"' % t)))
    except sqlite3.Error as exc:
        print("  %-14s ERR %s" % (t, exc))

print("\n--- v0.6 registry tables ---")
for t in ("registry_sources", "organizations", "source_groups", "probe_runs", "probe_issues",
          "source_health", "import_batches", "review_queue", "source_status_history",
          "registry_channels", "material_links", "source_group_members"):
    try:
        print("  %-22s %s" % (t, one('SELECT COUNT(*) FROM "%s"' % t)))
    except sqlite3.Error as exc:
        print("  %-22s ERR %s" % (t, exc))

print("\n--- publisher_role distribution ---")
for r in con.execute("SELECT publisher_role, COUNT(*) c FROM registry_sources "
                     "GROUP BY publisher_role ORDER BY c DESC"):
    print("   %-12s %s" % (r[0], r[1]))

print("\n--- role (legacy column) distribution ---")
try:
    for r in con.execute("SELECT role, COUNT(*) c FROM registry_sources GROUP BY role "
                         "ORDER BY c DESC"):
        print("   %-12s %s" % (r[0], r[1]))
except sqlite3.Error as exc:
    print("   ERR", exc)

print("\n--- status / kind / soft-deleted ---")
for r in con.execute("SELECT status, COUNT(*) c FROM registry_sources GROUP BY status "
                     "ORDER BY c DESC"):
    print("   status %-12s %s" % (r[0], r[1]))
print("   soft_deleted=%s" % one("SELECT COUNT(*) FROM registry_sources WHERE soft_deleted=1"))
print("   claimed_at not null=%s" % one(
    "SELECT COUNT(*) FROM registry_sources WHERE claimed_at IS NOT NULL"))

print("\n--- schema sanity ---")
print("  registry_sources has publisher_role:",
      "publisher_role" in [c[1] for c in con.execute("PRAGMA table_info(registry_sources)")])
print("  publisher runtime_* cols:",
      [c[1] for c in con.execute("PRAGMA table_info(publisher)") if c[1].startswith("runtime_")])
print("  indexes on registry_sources:",
      [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='index' "
                                 "AND tbl_name='registry_sources'")])
print("  app_settings registry budget:",
      [dict(r) for r in con.execute("SELECT * FROM app_settings WHERE key LIKE '%registry%'")])
con.close()
