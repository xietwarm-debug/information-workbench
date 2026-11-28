"""v43_link_backfill.py —— 把已有"有效证据"文章挂回事件（修复 v0.4.1 早期只写证据不挂文章的缺陷）"""
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
sys.path.insert(0, str(ROOT / "backend"))
from app.db import raw_connect                       # noqa: E402
from app.events import cluster as ev_cluster         # noqa: E402
from app.research import ingest                      # noqa: E402

EFF = ("NEW_FACT_EVIDENCE", "INDEPENDENT_CORROBORATION", "CONTRADICTING_EVIDENCE",
       "CORRECTION_EVIDENCE", "HISTORICAL_EVIDENCE")

con = raw_connect()
rows = [dict(r) for r in con.execute(
    "SELECT d.event_id, d.article_id, COALESCE(d.evidence_class, d.discovery_type) cls, "
    "d.is_independent, COALESCE(d.note,'') note FROM evidence_discoveries d "
    "WHERE d.event_id IS NOT NULL AND d.article_id IS NOT NULL").fetchall()]
con.close()

done, skipped, errors = [], [], []
affected = set()
for r in rows:
    eid, aid = r["event_id"], r["article_id"]
    if r["cls"] not in EFF:
        skipped.append({"event_id": eid, "article_id": aid, "class": r["cls"],
                        "why": "非有效证据类，不挂事件"})
        continue
    try:
        res = ingest.link_to_event(
            eid, aid, relation=("PRIMARY" if r["is_independent"] else "EVIDENCE"),
            confidence=0.7, reason=("证据回挂（%s）：%s" % (r["cls"], r["note"][:120])),
            contribution=r["cls"], is_manual=False)
        done.append({"event_id": eid, "article_id": aid, "class": r["cls"],
                     "already": bool(res.get("already"))})
        affected.add(eid)
    except Exception as e:  # noqa: BLE001
        errors.append({"event_id": eid, "article_id": aid, "error": str(e)[:200]})

for eid in affected:
    try:
        ev_cluster.recompute_event_stats(eid)
    except Exception:  # noqa: BLE001
        pass

con = raw_connect()
after = [dict(r) for r in con.execute(
    "SELECT event_id, article_count, independent_source_count, claim_count, update_count, "
    "material_update_count FROM events WHERE event_id IN (%s)"
    % ",".join("?" * len(affected)), tuple(affected)).fetchall()] if affected else []
con.close()

out = {"linked": len(done), "already": sum(1 for d in done if d["already"]),
       "skipped": len(skipped), "errors": errors,
       "events_touched": len(affected), "items": done[:40], "events_after": after}
(ROOT / "evidence" / "v0.4.1" / "evidence_relink.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({k: out[k] for k in ("linked", "already", "skipped", "events_touched")},
                 ensure_ascii=False))
for e in after[:10]:
    print("  %s art=%s src=%s claims=%s upd=%s mat=%s"
          % (e["event_id"][:14], e["article_count"], e["independent_source_count"],
             e["claim_count"], e["update_count"], e["material_update_count"]))
