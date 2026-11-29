import sqlite3

con = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
for t in ("publisher", "channel", "endpoint"):
    cols = [r[1] for r in con.execute("PRAGMA table_info(%s)" % t)]
    print(t, [c for c in cols if c in ("source", "status", "status_reason", "adapter_hint", "kind")])

q1 = "SELECT COUNT(*) FROM publisher WHERE source LIKE ?"
print("auto publishers:", con.execute(q1, ("v0.6.1%",)).fetchone()[0])
print("auto channels:", con.execute("SELECT COUNT(*) FROM channel WHERE status='AUTO_REGISTRY'").fetchone()[0])
print("auto endpoints:", con.execute("SELECT COUNT(*) FROM endpoint WHERE status='AUTO_REGISTRY'").fetchone()[0])
print("sample auto publisher:", con.execute(
    "SELECT pub_id, name, source FROM publisher WHERE source LIKE ? LIMIT 3", ("v0.6.1%",)).fetchall())
