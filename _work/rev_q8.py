# -*- coding: utf-8 -*-
"""枚举全部自动/模型合并（SAME_EVENT），逐条判定是否错聚"""
import sqlite3
DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(DB); c.row_factory = sqlite3.Row; cur = c.cursor()

rows = cur.execute("""select job_type, article_id, event_id, confidence, reason
    from clustering_jobs where decision='SAME_EVENT' order by event_id""").fetchall()
print("SAME_EVENT 决策总数:", len(rows))
for r in rows:
    a = cur.execute("select coalesce(title_zh, original_title) t, pub_id, published_at from articles where article_id=?",
                    (r["article_id"],)).fetchone()
    e = cur.execute("select coalesce(title_zh, title_original) t from events where event_id=?",
                    (r["event_id"],)).fetchone()
    rel = cur.execute("select relation_type, contribution_type from event_articles where event_id=? and article_id=?",
                      (r["event_id"], r["article_id"])).fetchone()
    print("-" * 100)
    print("job=%s aid=%s ev=%s conf=%s" % (r["job_type"], r["article_id"], r["event_id"], r["confidence"]))
    print("  事件标题:", (e["t"] if e else None))
    print("  并入文章:", (a["t"] if a else None), "|", (a["pub_id"] if a else None),
          "|", (a["published_at"] if a else None))
    print("  关系:", dict(rel) if rel else None)
    print("  理由:", (r["reason"] or "")[:150])
