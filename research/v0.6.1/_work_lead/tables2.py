import sqlite3

con = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
q = "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
names = [r[0] for r in con.execute(q)]
keys = ("publish", "channel", "endpoint", "signal", "event", "material", "article")
print([n for n in names if any(k in n for k in keys)])
