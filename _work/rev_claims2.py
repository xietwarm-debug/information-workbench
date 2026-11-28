# -*- coding: utf-8 -*-
"""claims 现状逐条核查（面向第 4 项）"""
import sqlite3, json
c = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
c.row_factory = sqlite3.Row
cur = c.cursor()

print("快照时间:", cur.execute("select max(called_at) from ai_usage_logs").fetchone()[0], "(UTC)")
print("event_claims 行数:", cur.execute("select count(*) from event_claims").fetchone()[0])
print("状态分布:", cur.execute("select status,count(*) from event_claims group by 1").fetchall())
print("kind 分布:", cur.execute("select claim_kind,count(*) from event_claims group by 1").fetchall())
print("涉及事件数:", cur.execute("select count(distinct event_id) from event_claims").fetchone()[0])
print("无 support_article_ids 的主张数:",
      cur.execute("select count(*) from event_claims where support_article_ids is null").fetchone()[0])

print("\n== 逐条 claim ==")
rows = cur.execute("""select id,event_id,claim_kind,status,independent_support_count,
       support_article_ids,contradict_article_ids,claimant,substr(claim_text,1,70) t
       from event_claims order by id""").fetchall()
for r in rows:
    sup = r["support_article_ids"]
    try:
        sup_list = json.loads(sup) if sup else []
    except Exception:
        sup_list = []
    # 核查这些支持文章是否真的存在、来自哪些 pub
    pubs = []
    for aid in sup_list:
        row = cur.execute("select pub_id from articles where article_id=?", (aid,)).fetchone()
        pubs.append(row[0] if row else None)
    print("  #%s ev=%s kind=%s status=%s indep=%s sup=%s pubs=%s"
          % (r["id"], r["event_id"], r["claim_kind"], r["status"],
             r["independent_support_count"], sup_list, pubs))
    print("     text:", r["t"])
