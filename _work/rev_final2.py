# -*- coding: utf-8 -*-
import sqlite3
c = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
c.row_factory = sqlite3.Row
cur = c.cursor()
print("快照 UTC:", cur.execute("select datetime('now')").fetchone()[0])

print("\n== occurred_at 在未来的事件 ==")
for r in cur.execute("""select event_id, coalesce(title_zh,title_original) t, occurred_at,
       occurred_precision from events where occurred_at > datetime('now') order by occurred_at"""):
    print("  %s | %s | %s | %s" % (r["event_id"], r["occurred_at"], r["occurred_precision"], r["t"][:60]))

n_link = cur.execute("select count(*) from event_articles").fetchone()[0]
n_nol = cur.execute("""select count(*) from event_articles ea where not exists
  (select 1 from clustering_jobs j where j.article_id=ea.article_id and j.event_id=ea.event_id)""").fetchone()[0]
print("\n== 审计可追溯性 ==")
print("  event_articles 总数:", n_link, " 无对应聚类决策记录:", n_nol,
      "(%.1f%%)" % (100.0*n_nol/n_link))
print("  这些链接的 added_at 范围:", cur.execute("""select min(ea.added_at),max(ea.added_at)
  from event_articles ea where not exists (select 1 from clustering_jobs j
  where j.article_id=ea.article_id and j.event_id=ea.event_id)""").fetchone())
print("  有 job 的链接 added_at 范围:", cur.execute("""select min(ea.added_at),max(ea.added_at)
  from event_articles ea where exists (select 1 from clustering_jobs j
  where j.article_id=ea.article_id and j.event_id=ea.event_id)""").fetchone())

print("\n== 误合并事件复核（version_rule 造成的 4 个事件）==")
for ev in ("EVdfbadeba88da164661", "EV98e58a0ab3a9b6d40b",
           "EV8a5bd752739b3b276a", "EV98667e8582a6da1b28", "EV3c2a5bfd42e84796fc"):
    r = cur.execute("select coalesce(title_zh,title_original) t, article_count, independent_source_count, review_status, last_material_update_at from events where event_id=?", (ev,)).fetchone()
    if not r:
        print("  ", ev, "不存在")
        continue
    print("  %s | %s | 文章数=%s 独立来源=%s 复核=%s" % (ev, r["t"][:58], r["article_count"],
                                                     r["independent_source_count"], r["review_status"]))
    for a in cur.execute("""select ea.article_id, ea.relation_type, ea.contribution_type,
           substr(coalesce(a.title_zh,a.original_title),1,64) t
           from event_articles ea join articles a on a.article_id=ea.article_id
           where ea.event_id=? order by ea.article_id""", (ev,)):
        print("      [%s/%s] %s" % (a["relation_type"], a["contribution_type"], a["t"]))
