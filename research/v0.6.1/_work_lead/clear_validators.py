"""清掉已启用来源的 ETag/Last-Modified/cursor，强制下一轮重新取全文（Stage G 重采）。"""
import sqlite3

DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
con = sqlite3.connect(DB)
n = con.execute(
    "UPDATE registry_sources SET etag=NULL, last_modified=NULL, cursor=NULL, "
    "next_run_at=datetime('now','-1 minute'), claimed_at=NULL WHERE enabled=1").rowcount
con.commit()
print("cleared validators + reset due for", n, "sources")
con.close()
