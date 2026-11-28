# -*- coding: utf-8 -*-
"""抽查 3+ 个事件的文章标题，判断是否同一件事"""
import sqlite3

DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(DB)
cur = c.cursor()

print("== articles 表列 ==")
cols = [r[1] for r in cur.execute("PRAGMA table_info(articles)")]
print(cols)

target = ['EV3c2a5bfd42e84796fc','EVdfbadeba88da164661','EV98e58a0ab3a9b6d40b',
          'EV88338778f7d67d8e42','EVd49469a180d1716992','EV50dedf6c02eee15c1e']

for ev in target:
    e = cur.execute("""select event_id,title_zh,title_original,event_type,summary,
        occurred_at,occurred_precision,first_reported_at,article_count,independent_source_count
        from events where event_id=?""", (ev,)).fetchone()
    print("\n" + "=" * 100)
    print("EVENT:", e[0], "|", e[3])
    print("  title_zh:", e[1])
    print("  occurred_at:", e[5], "precision:", e[6], "first_reported:", e[7])
    print("  article_count:", e[8], "indep_src:", e[9])
    s = (e[4] or "")[:300]
    print("  summary:", s)
    print("  -- articles --")
    for a in cur.execute("""select ea.relation_type, ea.contribution_type, a.article_id,
        a.pub_id, substr(coalesce(a.title_zh, a.original_title),1,95), a.published_at
        from event_articles ea join articles a on a.article_id=ea.article_id
        where ea.event_id=? order by a.article_id""", (ev,)):
        print("   [%s/%s] id=%s pub=%s %s | %s" % a)
