"""检查/设置 registry_sources 的开关状态（Stage F：默认全关 → 分批准入）。"""
import sqlite3
import sys
from pathlib import Path

REPO = Path(r"E:\Work\search\information-workbench")
DB = REPO / "data/runtime/workbench.db"


def q(sql, *args):
    con = sqlite3.connect("file:%s?mode=ro" % DB.as_posix(), uri=True)
    try:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


if __name__ == "__main__":
    print("total:", q("SELECT COUNT(*) c FROM registry_sources")[0]["c"])
    print("enabled=1:", q("SELECT COUNT(*) c FROM registry_sources WHERE enabled=1")[0]["c"])
    print("next_run_at not null:", q("SELECT COUNT(*) c FROM registry_sources WHERE next_run_at IS NOT NULL")[0]["c"])
    print("by status:", {r["status"]: r["c"] for r in
                         q("SELECT status, COUNT(*) c FROM registry_sources GROUP BY status")})
    print("legacy_ep_id set:", q("SELECT COUNT(*) c FROM registry_sources WHERE legacy_ep_id IS NOT NULL")[0]["c"])
    print("sample enabled:", q("SELECT source_id, display_name, status, enabled, next_run_at "
                               "FROM registry_sources WHERE enabled=1 LIMIT 5"))
