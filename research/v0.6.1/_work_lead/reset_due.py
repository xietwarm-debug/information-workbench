"""把已启用来源的 next_run_at 归零，便于立即重跑一轮采集（Stage G 重采）。"""
import sqlite3

DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
con = sqlite3.connect(DB)
n = con.execute("UPDATE registry_sources SET next_run_at = datetime('now','-1 minute'), "
                "claimed_at = NULL WHERE enabled = 1").rowcount
con.commit()
print("reset next_run_at for", n, "enabled sources")
for r in con.execute("SELECT source_id, status, poll_interval_minutes, request_budget_per_run "
                     "FROM registry_sources WHERE enabled=1"):
    print("  ", r)
con.close()
