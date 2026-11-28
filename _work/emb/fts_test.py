# -*- coding: utf-8 -*-
"""对比几种 FTS5(trigram) 查询方式的命中率"""
import sys, sqlite3, re, time
sys.path.insert(0, r"E:\Work\search\information-workbench")
sys.stdout.reconfigure(encoding="utf-8")
from backend.app.events import embedding as E

pool = E._load_pool()
con = sqlite3.connect(str(E._db_path()))
con.row_factory = sqlite3.Row

CJK = re.compile(r"[\u4e00-\u9fa5]{2,}")
WORD = re.compile(r"[A-Za-z][A-Za-z0-9_\-]{2,}")

def trigrams(t, k=6):
    out = []
    for run in CJK.findall(t or ""):
        for i in range(max(0, len(run) - 2)):
            g = run[i:i+3]
            if g not in out:
                out.append(g)
        if len(out) >= k:
            break
    return out[:k]

def run_query(q):
    hits = set()
    terms = trigrams(q["title_zh"], 4) + WORD.findall(q["title_zh"] or "")[:2]
    terms = [t for t in terms if len(t) >= 3][:6]
    if terms:
        expr = " OR ".join('"%s"' % t for t in terms)
        try:
            for r in con.execute("SELECT article_id FROM articles_fts WHERE articles_fts MATCH ? LIMIT 120", (expr,)):
                hits.add(int(r[0]))
        except Exception as e:
            print("   ERR", e, expr)
    return hits

t0 = time.time()
hit_n = 0
sizes = []
for q in pool:
    h = run_query(q)
    h.discard(q["article_id"])
    if h:
        hit_n += 1
        sizes.append(len(h))
print("OR 3-gram: 命中查询 %d/%d, 平均命中数 %.1f, 耗时 %.2fs" % (
    hit_n, len(pool), sum(sizes)/max(1,len(sizes)), time.time()-t0))

# 当前实现的命中率复核
t0 = time.time()
hit2 = 0
for q in pool:
    h = E._fts_candidates(con, q); h.discard(q["article_id"])
    if h: hit2 += 1
print("当前实现(整片段短语): 命中查询 %d/%d, 耗时 %.2fs" % (hit2, len(pool), time.time()-t0))
con.close()
