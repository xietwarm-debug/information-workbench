import sqlite3

DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
con = sqlite3.connect(DB)
n = con.execute(
    "UPDATE registry_sources SET etag=NULL, last_modified=NULL, cursor=NULL, "
    "next_run_at=datetime('now','-1 minute') WHERE source_id='src_s5znskllgcdyisjr'"
).rowcount
con.commit()
print("cleared:", n)
con.close()
