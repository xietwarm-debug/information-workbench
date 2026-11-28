# -*- coding: utf-8 -*-
"""编造日期检查：occurred_at 的日期字符串是否出现在对应文章标题/摘要正文中"""
import sqlite3, re

DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row
cur = c.cursor()

rows = cur.execute("""select event_id, title_zh, occurred_at, occurred_precision, summary
   from events where occurred_at is not null order by occurred_at""").fetchall()
print("occurred_at 非空事件数 =", len(rows))

def variants(dt):
    y, m, d = dt[:4], dt[5:7], dt[8:10]
    return {
        "ISO": "%s-%s-%s" % (y, m, d),
        "slash": "%s/%s/%s" % (y, m, d),
        "zh": "%s年%d月%d日" % (y, int(m), int(d)),
        "zh_month": "%s年%d月" % (y, int(m)),
        "zh_nopad": "%s年%s月%s日" % (y, m.lstrip('0'), d.lstrip('0')),
        "month_iso": "%s-%s" % (y, m),
    }

miss = 0
hit = 0
details = []
for r in rows:
    dt = r["occurred_at"]
    art = cur.execute("""select a.article_id, coalesce(a.title_zh,'') t,
          coalesce(a.original_title,'') ot, coalesce(a.summary_zh,'') s,
          coalesce(a.clean_content,'') cc
        from event_articles ea join articles a on a.article_id=ea.article_id
        where ea.event_id=?""", (r["event_id"],)).fetchall()
    blob_titles = " ".join((a["t"] + " " + a["ot"]) for a in art)
    blob_sum = " ".join(a["s"] for a in art)
    blob_all = blob_titles + " " + blob_sum + " " + " ".join(a["cc"][:4000] for a in art)
    vs = variants(dt)
    # 标题/摘要级别
    found_ts = [k for k, v in vs.items() if v in blob_titles or v in blob_sum]
    found_any = [k for k, v in vs.items() if v in blob_all]
    if found_any:
        hit += 1
    else:
        miss += 1
    details.append((r["event_id"], dt[:10], r["occurred_precision"],
                    (r["title_zh"] or "")[:44], ",".join(found_ts) or "NONE",
                    ",".join(found_any) or "NONE", len(art)))

print("\n%-24s %-11s %-7s %-46s %-18s %-18s %s" % ("event_id","occurred","prec","title","in_title/summary","in_full_text","n_art"))
for d in details:
    print("%-24s %-11s %-7s %-46s %-18s %-18s %d" % d)

print("\n=== 汇总：全文都找不到该日期字符串的事件数 = %d / %d（%.0f%%）" % (miss, len(rows), 100.0*miss/len(rows)))
ts_miss = sum(1 for d in details if d[4] == "NONE")
print("=== 标题+摘要中找不到的 = %d / %d" % (ts_miss, len(rows)))
