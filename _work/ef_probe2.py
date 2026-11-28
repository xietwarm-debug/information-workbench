import sqlite3, json, itertools, collections
c=sqlite3.connect("evidence/v0.3/eval_db.db")
ref=json.load(open("evidence/v0.3/reference_events.json",encoding="utf-8"))
gold={}
for g in ref["groups"]:
    for a in g["article_ids"]: gold[a]=g["group_id"]
singles=set(ref["singletons"])
ids=sorted(set(list(gold)+list(singles)))
pred={r[0]:r[1] for r in c.execute("select article_id,event_id from event_articles").fetchall() if r[0] in set(ids)}
byp=collections.defaultdict(list)
for a,e in pred.items(): byp[e].append(a)
# bcubed
byg=collections.defaultdict(list)
for a in ids:
    byg[gold.get(a) or ("S_%d"%a)].append(a)
P=[];R=[]
for a in ids:
    pc=set(byp.get(pred.get(a), [a]) if pred.get(a) else [a])
    gc=set(byg[gold.get(a) or ("S_%d"%a)])
    P.append(len(pc&gc)/len(pc)); R.append(len(pc&gc)/len(gc))
p=sum(P)/len(P); r=sum(R)/len(R)
print("B3 P=%.4f R=%.4f F1=%.4f n=%d"%(p,r,2*p*r/(p+r),len(P)))
# counts of precision values
print("prec dist", collections.Counter(round(x,4) for x in P))
print("rec dist", collections.Counter(round(x,4) for x in R))
# pairwise
pair=list(itertools.combinations(ids,2))
gp={(a,b) for a,b in pair if gold.get(a) and gold.get(b) and gold[a]==gold[b]}
pp={(a,b) for a,b in pair if pred.get(a) and pred.get(b) and pred[a]==pred[b]}
tp=len(gp&pp)
print("pairs total",len(pair),"gold",len(gp),"pred",len(pp),"tp",tp,"P=%.4f R=%.4f"%(tp/len(pp),tp/len(gp)))
# wrong merge classes
cat=collections.Counter(); ex=collections.defaultdict(list)
for a,b in pp-gp:
    ga,gb=gold.get(a),gold.get(b)
    if ga and gb: k="merge_two_gold_groups"
    elif (ga and not gb) or (gb and not ga): k="merge_group_with_singleton"
    else: k="merge_two_singletons"
    cat[k]+=1
    if len(ex[k])<3: ex[k].append({"a":a,"b":b,"gold_a":ga,"gold_b":gb,"pred_event":pred[a]})
print(cat)
for k,v in ex.items(): print(k,v)
# gold group sizes
print("gold group sizes",[len(g["article_ids"]) for g in ref["groups"]], "sum", sum(len(g["article_ids"]) for g in ref["groups"]))
