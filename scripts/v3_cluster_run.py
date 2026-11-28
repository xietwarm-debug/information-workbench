"""v0.3 真实运行：清空事件索引后重新聚类（后台执行）"""
import json
import sys
import time

sys.path.insert(0, r"E:\Work\search\information-workbench\backend")

from app.db import raw_connect, session_scope          # noqa: E402
from app.events import cluster, service                # noqa: E402

WIPE = "--wipe" in sys.argv
LIMIT = int(next((a.split("=")[1] for a in sys.argv if a.startswith("--limit=")), "250"))
DAYS = int(next((a.split("=")[1] for a in sys.argv if a.startswith("--days=")), "0"))

if WIPE:
    con = raw_connect()
    for t in ("event_articles", "event_updates", "event_claims", "event_entities",
              "event_relations", "event_history", "clustering_jobs", "event_embeddings",
              "user_event_state", "event_watchlist"):
        con.execute("DELETE FROM %s" % t)
    con.execute("DELETE FROM events")
    con.execute("DELETE FROM entities")
    con.commit()
    con.close()
    print("wiped event index")

t0 = time.time()
ids = cluster.eligible_article_ids(limit=LIMIT, days=DAYS)
print("targets:", len(ids))
r = cluster.cluster_batch(ids, use_ai=True,
                          progress=lambda i, n, s: print(
                              "  %d/%d %s linked=%d updates=%d cr=%.2f"
                              % (i, n, s["decisions"], s["linked"], s["updates"],
                                 s["credits"]), flush=True))
r["elapsed_total_s"] = round(time.time() - t0, 1)
print(json.dumps({k: v for k, v in r.items() if k != "errors"}, ensure_ascii=False))
print("errors:", r["errors"][:5])
print("stats:", json.dumps(service.stats(), ensure_ascii=False))
open(r"E:\Work\search\information-workbench\evidence\v0.3\cluster_run.json", "w",
     encoding="utf-8").write(json.dumps({"run": r, "stats": service.stats()},
                                        ensure_ascii=False, indent=1))
