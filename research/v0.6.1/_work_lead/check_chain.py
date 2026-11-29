"""P1-2 检查：自动创建的 legacy 三件套是否成链、是否留下孤儿 publisher。"""
import sqlite3

DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row

print("== registry_sources 里有 legacy 三件套的行 ==")
rows = con.execute(
    "SELECT source_id, legacy_pub_id, legacy_ch_id, legacy_ep_id FROM registry_sources "
    "WHERE legacy_ep_id IS NOT NULL AND legacy_ep_id != ''").fetchall()
print("count:", len(rows))
bad = []
for r in rows:
    ep = con.execute("SELECT ep_id, pub_id, ch_id FROM endpoint WHERE ep_id=?",
                     (r["legacy_ep_id"],)).fetchone()
    if ep is None:
        bad.append((r["source_id"], "endpoint_missing", r["legacy_ep_id"]))
        continue
    ch = con.execute("SELECT ch_id, pub_id FROM channel WHERE ch_id=?", (ep["ch_id"],)).fetchone()
    if ch is None:
        bad.append((r["source_id"], "channel_missing", ep["ch_id"]))
        continue
    if ep["pub_id"] != ch["pub_id"]:
        bad.append((r["source_id"], "ep.pub != ch.pub", "%s vs %s" % (ep["pub_id"], ch["pub_id"])))
    if r["legacy_ch_id"] and r["legacy_ch_id"] != ep["ch_id"]:
        bad.append((r["source_id"], "legacy_ch != ep.ch", "%s vs %s" % (r["legacy_ch_id"], ep["ch_id"])))
    if r["legacy_pub_id"] and r["legacy_pub_id"] != ch["pub_id"]:
        bad.append((r["source_id"], "legacy_pub != ch.pub", "%s vs %s" % (r["legacy_pub_id"], ch["pub_id"])))

print("broken chains:", len(bad))
for b in bad[:12]:
    print("  ", b)

print("\n== 自动创建 publisher 的孤儿情况 ==")
for r in con.execute(
        "SELECT p.pub_id, p.name, "
        " (SELECT COUNT(*) FROM channel c WHERE c.pub_id=p.pub_id) n_ch, "
        " (SELECT COUNT(*) FROM endpoint e WHERE e.pub_id=p.pub_id) n_ep, "
        " (SELECT COUNT(*) FROM articles a WHERE a.pub_id=p.pub_id) n_art "
        "FROM publisher p WHERE p.source LIKE ?", ("v0.6.1%",)):
    print("  %-22s %-30s ch=%d ep=%d articles=%d" % (r["pub_id"], (r["name"] or "")[:30],
                                                     r["n_ch"], r["n_ep"], r["n_art"]))

print("\n== 自动 channel/endpoint 的孤儿情况 ==")
print("channels with 0 endpoints:",
      con.execute("SELECT COUNT(*) FROM channel c WHERE c.status='AUTO_REGISTRY' AND NOT EXISTS "
                  "(SELECT 1 FROM endpoint e WHERE e.ch_id=c.ch_id)").fetchone()[0])
print("endpoints on missing publisher:",
      con.execute("SELECT COUNT(*) FROM endpoint e WHERE e.status='AUTO_REGISTRY' AND NOT EXISTS "
                  "(SELECT 1 FROM publisher p WHERE p.pub_id=e.pub_id)").fetchone()[0])
con.close()
