"""删除 P1-2 遗留的孤儿骨架行（联邦储备委员会重复 publisher + 其空 channel）。"""
import sqlite3

DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row

PUB = "rgphmfpcife7quxu"
chans = [r["ch_id"] for r in con.execute(
    "SELECT ch_id FROM channel WHERE pub_id=?", (PUB,))]
print("channels to remove:", chans)
for ch in chans:
    n_ep = con.execute("SELECT COUNT(*) FROM endpoint WHERE ch_id=?", (ch,)).fetchone()[0]
    n_art = con.execute("SELECT COUNT(*) FROM articles WHERE ch_id=?", (ch,)).fetchone()[0]
    n_src = con.execute("SELECT COUNT(*) FROM registry_sources WHERE legacy_ch_id=?", (ch,)).fetchone()[0]
    print("  %s endpoints=%d articles=%d referenced_by_registry=%d" % (ch, n_ep, n_art, n_src))
    if n_ep == 0 and n_art == 0 and n_src == 0:
        con.execute("DELETE FROM channel WHERE ch_id=?", (ch,))
        print("  deleted channel", ch)
n_ep = con.execute("SELECT COUNT(*) FROM endpoint WHERE pub_id=?", (PUB,)).fetchone()[0]
n_art = con.execute("SELECT COUNT(*) FROM articles WHERE pub_id=?", (PUB,)).fetchone()[0]
n_src = con.execute("SELECT COUNT(*) FROM registry_sources WHERE legacy_pub_id=?", (PUB,)).fetchone()[0]
print("publisher %s endpoints=%d articles=%d referenced=%d" % (PUB, n_ep, n_art, n_src))
if n_ep == 0 and n_art == 0 and n_src == 0:
    con.execute("DELETE FROM publisher WHERE pub_id=?", (PUB,))
    print("deleted publisher", PUB)
con.commit()
print("\nremaining auto publishers:",
      [(r["pub_id"], r["name"]) for r in con.execute(
          "SELECT pub_id, name FROM publisher WHERE source LIKE 'v0.6.1%'")])
con.close()
