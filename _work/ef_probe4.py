import sqlite3, json, itertools, collections
c=sqlite3.connect("evidence/v0.3/eval_db.db")
ref=json.load(open("evidence/v0.3/reference_events.json",encoding="utf-8"))
gold={}
for g in ref["groups"]:
    for a in g["article_ids"]: gold[a]=g["group_id"]
singles=set(ref["singletons"]); ids=sorted(set(list(gold)+list(singles)))
pred={r[0]:r[1] for r in c.execute("select article_id,event_id from event_articles").fetchall() if r[0] in set(ids)}
rel={r[0]:r[1] for r in c.execute("select article_id,relation_type from event_articles").fetchall()}
jobs={r[0]:(r[1],r[2]) for r in c.execute("select article_id,decision,event_id from clustering_jobs where job_type='cluster'").fetchall()}
by=collections.defaultdict(list)
for a,e in pred.items(): by[e].append(a)
print("pred pairs:")
for e,v in sorted(by.items()):
    if len(v)>1:
        a,b=sorted(v)
        print(e,v,"gold:",gold.get(a),gold.get(b),"rel:",rel.get(a),rel.get(b),"dec:",jobs.get(a),jobs.get(b))
gp={(a,b) for a,b in itertools.combinations(ids,2) if gold.get(a) and gold.get(b) and gold[a]==gold[b]}
print("gold pairs subset of pred pairs:",sorted(gp & {(a,b) for a,b in itertools.combinations(ids,2) if pred.get(a) and pred.get(b) and pred[a]==pred[b]}))
# which gold pairs have decision upd
dec=collections.Counter()
for a,b in sorted(gp):
    d=jobs.get(b,(None,None))[0]
    dec[d]+=1
    if d in ("EVENT_UPDATE","DUPLICATE","SAME_EVENT"):
        print("gold pair upd:",a,b,gold.get(a),d,"pred:",pred.get(a),pred.get(b))
