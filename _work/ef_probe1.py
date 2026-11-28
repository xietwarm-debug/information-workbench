import sqlite3, json, itertools, collections
c=sqlite3.connect("evidence/v0.3/eval_db.db")
ref=json.load(open("evidence/v0.3/reference_events.json",encoding="utf-8"))
gold={}
for g in ref["groups"]:
    for a in g["article_ids"]: gold[a]=g["group_id"]
print("grouped",len(gold),"groups",len(ref["groups"]))
singles=set(ref["singletons"]); print("singles",len(singles),"overlap",len(singles & set(gold)))
ids=sorted(set(list(gold)+list(singles))); print("ids",len(ids))
rows=c.execute("select article_id,event_id,relation_type,clustering_version from event_articles").fetchall()
print("event_articles total",len(rows),"in eval", sum(1 for r in rows if r[0] in set(ids)))
print("relation types", collections.Counter(r[2] for r in rows))
print("clustering versions", collections.Counter(r[3] for r in rows))
pred={r[0]:r[1] for r in rows if r[0] in set(ids)}
missing=[i for i in ids if i not in pred]
print("no pred:",len(missing),missing)
print("their gold:",[(i,gold.get(i)) for i in missing])
predsets=collections.defaultdict(list)
for a,e in pred.items(): predsets[e].append(a)
print("pred clusters",len(predsets),"size dist",collections.Counter(len(v) for v in predsets.values()))
print("events table",c.execute("select count(*) from events").fetchone(), "merged",c.execute("select count(*) from events where COALESCE(merged_into,'')<>''").fetchone())
print("events with article_count>=2", c.execute("select count(*) from events where article_count>=2").fetchone())
print("events with isc>=2", c.execute("select count(*) from events where independent_source_count>=2").fetchone())
# jobs
jobs=c.execute("select article_id,decision from clustering_jobs where job_type='cluster' and article_id in (%s)"%",".join("?"*len(ids)),ids).fetchall()
print("jobs in eval",len(jobs),"decisions",collections.Counter(d for _,d in jobs))
print("jobs distinct articles",len(set(a for a,_ in jobs)))
