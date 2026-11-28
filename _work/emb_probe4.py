# -*- coding: utf-8 -*-
"""看 38 条 duplicate_of 标注的跨机构情况（能否作为真实同事件对）"""
import sqlite3, sys
sys.stdout.reconfigure(encoding="utf-8")
con = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
con.row_factory = sqlite3.Row
rows = con.execute("""select a.article_id, a.duplicate_of, a.pub_id p1, b.pub_id p2,
   substr(a.title_zh,1,50) t1, substr(b.title_zh,1,50) t2, a.primary_domain d1, b.primary_domain d2,
   length(coalesce(a.clean_content,'')) l1, length(coalesce(b.clean_content,'')) l2
 from articles a left join articles b on b.article_id=a.duplicate_of
 where a.duplicate_of is not null""").fetchall()
cross = 0
for r in rows:
    same = "同机构" if r["p1"] == r["p2"] else "跨机构"
    if r["p1"] != r["p2"]:
        cross += 1
    print("%s %s->%s | %s | %s | len %s/%s" % (same, r["article_id"], r["duplicate_of"], r["t1"], r["t2"], r["l1"], r["l2"]))
print("跨机构重复:", cross, "/", len(rows))
