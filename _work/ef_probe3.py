import sqlite3, json, itertools, collections, hashlib
db="evidence/v0.3/eval_db.db"
c=sqlite3.connect(db)
ref=json.load(open("evidence/v0.3/reference_events.json",encoding="utf-8"))
gold={}
for g in ref["groups"]:
    for a in g["article_ids"]: gold[a]=g["group_id"]
singles=set(ref["singletons"]); ids=sorted(set(list(gold)+list(singles)))
pred={r[0]:r[1] for r in c.execute("select article_id,event_id from event_articles").fetchall() if r[0] in set(ids)}
jobs={r[0]:r[1] for r in c.execute("select article_id,decision from clustering_jobs where job_type='cluster'").fetchall()}
gp=[(a,b) for a,b in itertools.combinations(ids,2) if gold.get(a) and gold.get(b) and gold[a]==gold[b]]
dec=collections.Counter(jobs.get(b) for a,b in gp)
print("decisions on gold pairs:",dec)
print("EVENT_UPDATE/DUPLICATE:",sum(v for k,v in dec.items() if k in ("EVENT_UPDATE","DUPLICATE")))
print("SAME_EVENT or UPD:",sum(v for k,v in dec.items() if k in ("SAME_EVENT","EVENT_UPDATE","DUPLICATE")))
print("distinct b:",len({b for a,b in gp}),"distinct all:",len({x for p in gp for x in p}))
# articles-level
arts=set()
for a,b in gp: arts|={a,b}
print("articles involved",len(arts))
# sources per event
rows=c.execute("select ea.event_id, ea.article_id, a.pub_id, a.publisher_domain, a.primary_domain from event_articles ea join articles a on a.article_id=ea.article_id").fetchall()
by=collections.defaultdict(list)
for e,a,pub,dom,pd in rows: by[e].append((a,pub,dom))
print("events:",len(by))
multi={e:v for e,v in by.items() if len(v)>=2}
print("multi-article events:",len(multi))
src_ge2=[e for e,v in multi.items() if len({x[1] for x in v if x[1]})>=2]
dom_ge2=[e for e,v in multi.items() if len({(x[2] or "") for x in v if x[2]})>=2]
print("multi-article with >=2 pub_id:",len(src_ge2))
print("multi-article with >=2 publisher_domain:",len(dom_ge2))
print("multi-article single source:",sum(1 for e,v in multi.items() if len({x[1] for x in v if x[1]})<=1))
print("stored article_count>=2:",c.execute("select count(*) from events where article_count>=2").fetchone()[0])
print("stored isc>=2:",c.execute("select count(*) from events where independent_source_count>=2").fetchone()[0])
# gold groups: how many have >=2 pub_id
for g in ref["groups"]:
    pubs={r[0] for r in c.execute("select a.pub_id from articles a where a.article_id in (%s)"%",".join("?"*len(g["article_ids"])),g["article_ids"])}
    print(g["group_id"],"n=",len(g["article_ids"]),"pubs=",len(pubs),sorted(pubs)[:6])
# sha1
import os
for p in [db,"evidence/v0.3/reference_events.json"]:
    h=hashlib.sha1(open(p,"rb").read()).hexdigest(); print(p,h,os.path.getsize(p))
