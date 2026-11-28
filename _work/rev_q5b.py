# -*- coding: utf-8 -*-
"""编造日期检查 v2：更完备的日期模式匹配 + 4 个可疑项人工核对"""
import sqlite3, re

DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row
cur = c.cursor()

EN = ["January","February","March","April","May","June","July","August",
      "September","October","November","December"]
EN_AB = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"]

def norm(s):
    s = s or ""
    s = re.sub(r"[ \u3000]+", "", s)   # 去空格
    return s

def variants(dt, prec):
    y, m, d = dt[0:4], int(dt[5:7]), int(dt[8:10])
    vs = {}
    vs["ISO"] = "%s-%02d-%02d" % (y, m, d)
    vs["slashes"] = "%s/%02d/%02d" % (y, m, d)
    vs["zh"] = "%s年%d月%d日" % (y, m, d)
    vs["zhM"] = "%s年%d月" % (y, m)
    vs["ym"] = "%s-%02d" % (y, m)
    vs["ym_slash"] = "%s/%02d" % (y, m)
    vs["en_long"] = "%d %s %s" % (d, EN[m-1], y)
    vs["en_long2"] = "%s %d, %s" % (EN[m-1], d, y)
    vs["en_abbr"] = "%d %s %s" % (d, EN_AB[m-1], y)
    vs["en_month_year"] = "%s %s" % (EN[m-1], y)
    vs["wd_short"] = "%02d-%02d-%s" % (m, d, y)
    return vs

rows = cur.execute("""select event_id,title_zh,occurred_at,occurred_precision,summary
    from events where occurred_at is not null order by occurred_at""").fetchall()

res = []
for r in rows:
    dt = r["occurred_at"]
    art = cur.execute("""select a.article_id, coalesce(a.title_zh,'') t, coalesce(a.original_title,'') ot,
        coalesce(a.summary_zh,'') s, coalesce(a.clean_content,'') cc, a.published_at
        from event_articles ea join articles a on a.article_id=ea.article_id where ea.event_id=?""",
        (r["event_id"],)).fetchall()
    head = norm(" ".join(a["t"] + " " + a["ot"] + " " + a["s"] for a in art))
    full = norm(head + " " + " ".join(a["cc"] for a in art))
    vs = {k: norm(v) for k, v in variants(dt, r["occurred_precision"]).items()}
    hk = [k for k, v in vs.items() if v in head]
    fk = [k for k, v in vs.items() if v in full]
    res.append(dict(eid=r["event_id"], occ=dt[:10], prec=r["occurred_precision"],
                    title=(r["title_zh"] or "")[:50], head=hk, full=fk,
                    pubs=[str(a["published_at"])[:10] for a in art],
                    aids=[a["article_id"] for a in art]))

print("总 %d 个 occurred_at 非空事件\n" % len(res))
nh = [x for x in res if not x["head"]]
nf = [x for x in res if not x["full"]]
print("标题+摘要中找不到日期字符串：%d / %d" % (len(nh), len(res)))
print("全文（含 clean_content）中也找不到：%d / %d" % (len(nf), len(res)))
print("\n== 标题+摘要找不到的明细 ==")
for x in nh:
    cont = x["full"] and ("仅在正文出现:" + ",".join(x["full"])) or "正文也无"
    print("  %s occ=%s prec=%s n_art=%d 文章发布日=%s  %s\n     title=%s  [%s]"
          % (x["eid"], x["occ"], x["prec"], len(x["aids"]), x["pubs"], cont, x["title"], x["aids"]))
