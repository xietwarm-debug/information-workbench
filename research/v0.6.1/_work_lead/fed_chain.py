import sqlite3

con = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
con.row_factory = sqlite3.Row
r = con.execute("SELECT source_id, legacy_pub_id, legacy_ch_id, legacy_ep_id FROM registry_sources "
                "WHERE source_id='src_bz6jjorth5qgnumq'").fetchone()
print("registry:", dict(r))
ep = con.execute("SELECT ep_id, pub_id, ch_id, kind FROM endpoint WHERE ep_id=?", (r["legacy_ep_id"],)).fetchone()
print("endpoint:", dict(ep) if ep else None)
ch = con.execute("SELECT ch_id, pub_id, channel_name FROM channel WHERE ch_id=?", (ep["ch_id"],)).fetchone()
print("channel:", dict(ch) if ch else None)
pub = con.execute("SELECT pub_id, name, source FROM publisher WHERE pub_id=?", (ep["pub_id"],)).fetchone()
print("publisher:", dict(pub) if pub else None)
print("articles for Fed registry source:",
      con.execute("SELECT COUNT(*) FROM articles WHERE json_extract(source_metadata,'$.registry_source_id')"
                  "='src_bz6jjorth5qgnumq'").fetchone()[0])
print("auto rows still unused:")
for row in con.execute("SELECT p.pub_id, p.name, p.source, "
                       "(SELECT COUNT(*) FROM articles a WHERE a.pub_id=p.pub_id) art "
                       "FROM publisher p WHERE p.source LIKE 'v0.6.1%'"):
    print("  ", dict(row))
