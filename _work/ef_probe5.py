import sqlite3, json, itertools, collections
c=sqlite3.connect("file:evidence/v0.3/eval_db.db?mode=ro",uri=True)
ref=json.load(open("evidence/v0.3/reference_events.json",encoding="utf-8"))
gold={}
for g in ref["groups"]:
    for a in g["article_ids"]: gold[a]=g["group_id"]
singles=[int(x) for x in ref["singletons"]]
ids_all=sorted(set(list(gold)+singles))
marks=",".join("?"*len(ids_all))
jobs={r[0]:r[1] for r in c.execute("select article_id,decision from clustering_jobs where job_type='cluster' and article_id in (%s)"%marks,ids_all).fetchall()}
gp_orig=set()
def variant(order_sql,label):
    ids=[r[0] for r in c.execute(order_sql%marks,ids_all).fetchall()]
    rank={a:i for i,a in enumerate(ids)}
    gp=[(a,b) for a,b in itertools.combinations(ids,2) if gold.get(a) and gold.get(b) and gold[a]==gold[b]]
    gp=[(a,b) for a,b in gp]  # a appears earlier in ids
    dec=collections.Counter(jobs.get(b) for a,b in gp)
    newrule=sum(v for k,v in dec.items() if k in ("EVENT_UPDATE","DUPLICATE"))
    oldrule=sum(v for k,v in dec.items() if k in ("SAME_EVENT","EVENT_UPDATE","DUPLICATE"))
    print(label,"pairs",len(gp),"old_rule",oldrule,"new_rule",newrule, dict(dec))
    return ids
variant("select article_id from articles where article_id in (%s) order by published_at desc","DESC only")
variant("select article_id from articles where article_id in (%s) order by published_at desc, article_id desc","DESC+id DESC")
variant("select article_id from articles where article_id in (%s) order by published_at asc","ASC")
