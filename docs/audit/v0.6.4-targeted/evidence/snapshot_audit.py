"""Offline audit of the fixed release. Run from audit worktree after verify_migration.py."""
import hashlib
import itertools
import json
import sqlite3
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

ROOT = Path.cwd()
OUT = ROOT / "docs/audit/v0.6.4-targeted/evidence"
DOC = ROOT / "docs/v0.6.4"
sys.path.insert(0, str(ROOT / "backend"))
from app.material_evidence import classify_material, reviewed_direct_claim

def save(name, data):
    (OUT/name).write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf8")

def read(path):
    conn = sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)
    conn.row_factory = sqlite3.Row
    return conn

def lines(path):
    return [json.loads(line) for line in path.read_text("utf8").splitlines()]

sha = "8bc0763a033f1e2d5cebf510c016eda5e7893d50"
manifest = json.loads((DOC/"04_RELEASE_SNAPSHOT_MANIFEST.json").read_text("utf8"))
paths = set(subprocess.check_output(["git","diff","--name-only",sha+"^",sha]).decode().splitlines())
assert paths == {x["path"] for x in manifest["files"]} | {"docs/v0.6.4/04_RELEASE_SNAPSHOT_MANIFEST.json"}
for item in manifest["files"]:
    blob = subprocess.check_output(["git","show",sha+":"+item["path"]])
    assert len(blob)==item["bytes"] and hashlib.sha256(blob).hexdigest()==item["sha256"]
baseline, current = read(sys.argv[1]), read(sys.argv[2])
arts = {}
roles = {}
orgs = {}
primary = {"PRIMARY_RECORD","PRIMARY_STATEMENT","ORIGINAL_RESEARCH"}
analysis = {"NEWS_REPORT","INDEPENDENT_ANALYSIS"}
sources = {r["source_id"]: r for r in baseline.execute("select * from registry_sources")}
legacy, links = defaultdict(list), defaultdict(set)
for r in sources.values():
    legacy[r["legacy_pub_id"]].append(r)
for aid,sid in baseline.execute("select article_id, source_id from material_links where is_primary_material=1 and source_id is not null"):
    links[aid].add(sid)
expected = {r["article_id"]:r for r in lines(DOC/"evidence/impact/materials.jsonl")}
strata = defaultdict(list)
transitions = Counter()
for row in baseline.execute("select * from articles order by article_id"):
    a = SimpleNamespace(**dict(row))
    a.source_metadata = json.loads(a.source_metadata or '{}') or {}
    aid = a.article_id
    hits = links[aid].copy()
    if a.source_metadata.get("registry_source_id"):
        hits.add(a.source_metadata["registry_source_id"])
    rows = [sources.get(sid) for sid in hits] if hits else legacy.get(a.pub_id, [])
    org = None
    if rows and all(rows) and (hits or len(rows)==1):
        identity = {(r["organization_id"],r["publisher_role"],r["source_group_id"]) for r in rows}
        if len(identity)==1 and (rows[0]["publisher_role"] or rows[0]["role"])=="primary":
            org = rows[0]["organization_id"]
    m = classify_material(a)
    role = m["role"]
    assert (bool(org),role,m["rule_id"]) == (expected[aid]["prior_primary"],expected[aid]["role"],expected[aid]["rule_id"]),aid
    transitions["old_"+str(bool(org))+"__new_"+str(role in primary)] += 1
    roles[aid], arts[aid], orgs[aid] = role, a, org
    if role in primary:
        strata[m["rule_id"]].append({"id":aid,"newly_primary":not bool(org),"url":a.original_url,
            "title":a.original_title,"grade":a.content_grade, "body_chars":len(a.clean_content or ""),
            "excerpt":(a.clean_content or "")[:180],"metadata":{k:a.source_metadata[k] for k in
                ("doi","resource_type","type","zenodo_id","server","version","registry_source_id") if k in a.source_metadata}})

samples = {}
for rule, rows in strata.items():
    new = [r for r in rows if r["newly_primary"]]
    pool = new or rows
    selected = {pool[i]["id"]:pool[i] for i in (0,len(pool)//2,len(pool)-1)}
    for r in rows:
        if r["id"] in (136,425,426,2699,2759,2236,1177,1295):
            selected[r["id"]] = r
    samples[rule] = {"all":len(rows),"new":len(new),"content_grades":Counter(r["grade"] for r in rows),
                     "sample":list(selected.values())}
save("stratified-sample.json",samples)

fields = ["article_count","deduped_material_count","primary_material_count","analysis_material_count",
          "unknown_role_material_count","independent_organization_count","independent_source_count","verified_evidence_count"]
event_links = defaultdict(list)
for eid,aid in baseline.execute("select event_id, article_id from event_articles"):
    event_links[eid].append(aid)
assert not any(a.source_metadata.get("reviewed_direct_claims") for a in arts.values())
events = list(current.execute("select * from events"))
changed = 0
for ev in events:
    eid = ev["event_id"]
    ids = event_links[eid]
    keys = [(arts[i].source_identity, orgs[i]) for i in ids if orgs[i]]
    matching = 0
    for n in range(1,len(keys)+1):
        if any(len({v[0] for v in group})==len({v[1] for v in group})==n for group in itertools.combinations(keys,n)):
            matching = n
    def distinct(selected):
        assert all(arts[i].source_identity for i in selected)
        return len({arts[i].source_identity for i in selected})
    counts = [len(ids),distinct(ids),distinct([i for i in ids if roles[i] in primary]),
              distinct([i for i in ids if roles[i] in analysis]),distinct([i for i in ids if roles[i]=="UNKNOWN"]),
              len({orgs[i] for i in ids if orgs[i]}),matching,0]
    assert counts == [ev[f] for f in fields],(eid,counts)
    old = baseline.execute("select * from events where event_id=?",(eid,)).fetchone()
    changed += any(old[k]!=ev[k] for k in ("article_count","primary_material_count","independent_source_count","verified_evidence_count"))

regen=ROOT/".audit-runtime/regression/docs/v0.6.4/evidence/impact"
for name in ("materials.jsonl","derived.jsonl"):
    assert lines(DOC/"evidence/impact"/name)==lines(regen/name),name
status={}
for table in ("weak_signals","signal_snapshots","daily_briefs","research_reports","opportunity_hypotheses","search_tasks"):
    status[table]=[dict(r) for r in current.execute(f"select review_status,taxonomy_version,count(*) as n from {table} group by 1,2")]
status["counter_impacts"]=[dict(r) for r in current.execute("select impact,count(*) as n from signal_counter_evidence group by 1")]
signal_rows = []
for old in baseline.execute("select * from weak_signals order by id"):
    sid = old["signal_id"]
    ids = set(json.loads(old["linked_article_ids"] or "[]"))
    ids.update(r[0] for r in baseline.execute(
        "select article_id from signal_evidence_links where signal_id=? and role='SUPPORTING'", (sid,)))
    ids.intersection_update(arts)
    row = current.execute("select * from weak_signals where signal_id=?", (sid,)).fetchone()
    pairs = {(arts[i].source_identity, orgs[i]) for i in ids if orgs[i]}
    matching = 0
    for n in range(1, len({p[1] for p in pairs}) + 1):
        if any(len({p[0] for p in group}) == len({p[1] for p in group}) == n
               for group in itertools.combinations(pairs, n)):
            matching = n
    measures = {
        "deduped_material_count": len({arts[i].source_identity for i in ids}),
        "primary_material_count": len({arts[i].source_identity for i in ids if roles[i] in primary}),
        "analysis_material_count": len({arts[i].source_identity for i in ids if roles[i] in analysis}),
        "unknown_role_material_count": len({arts[i].source_identity for i in ids if roles[i] == "UNKNOWN"}),
        "independent_organization_count": len({x[1] for x in pairs}),
        "independent_source_count": matching, "counter_evidence_count": 0,
        "state": "ARCHIVED" if old["state"] == "ARCHIVED" else "PENDING_VERIFICATION",
        "review_status": "NEEDS_REVIEW"
    }
    assert all(row[k] == value for k, value in measures.items()), sid
    signal_rows.append({"signal": sid, "old_state": old["state"], **measures})
counter_rows = []
for old in baseline.execute("select * from signal_counter_evidence order by id"):
    now = current.execute("select * from signal_counter_evidence where id=?", (old["id"],)).fetchone()
    expected_impact = "PENDING_REVIEW" if old["impact"] in {"WEAKENS","FALSIFIES","SUPPORTS","STRENGTHENS"} else old["impact"]
    assert now["impact"] == expected_impact and all(old[k] == now[k] for k in old.keys() if k != "impact")
    counter_rows.append({"id": old["id"], "before": old["impact"], "after": now["impact"]})
save("signals-and-counters.json", {"signals":signal_rows, "counter_evidence":counter_rows})
save("snapshot-audit.json",{"commit":sha,"verified_hashes":len(manifest["files"]),"articles":len(arts),
    "roles":dict(Counter(roles.values())),"transitions":transitions,"events_checked":len(events),
    "legacy_counts_changed":changed,"history_statuses":status,"impact_files_equal":True,
    "note":"Old flags reconstructed from registry tables. New classifier run on pre-migration rows. Event aggregates independently computed by enumeration of distinct keys and maximum disjoint pairs."})

# Trust contract at the article classifier boundary. Only inert in-memory records.
quote = "The committee expects to publish a decision next year."
url = "https://example.invalid/commentary"
a = SimpleNamespace(article_id=9901,pub_id=None,original_url=url,clean_content=quote,source_metadata={})
claim = "The regulation took effect yesterday."
case={}
case["unreviewed"]=classify_material(a)["role"]
a.source_metadata={"material_role_candidate":{"suggested_role":"PRIMARY_RECORD"}}
case["model_candidate_only"]=classify_material(a)["role"]
case["untrusted_dataset_label_on_unrelated_publication"] = classify_material(SimpleNamespace(
    article_id=9902, pub_id=None, original_url="https://example.invalid/records/99",
    source_metadata={"resource_type":"Dataset","doi":"10.5281/zenodo.99"}))["role"]
case["repository_url_and_dataset_label_without_controlled_publisher"] = classify_material(SimpleNamespace(
    article_id=9903, pub_id=None, original_url="https://zenodo.org/records/99",
    source_metadata={"resource_type":"Dataset","doi":"10.5281/zenodo.99"}))["role"]
a.source_metadata["material_evidence_role"]={"role":"PRIMARY_RECORD","method":"manual-review-v064","evidence":url,"basis":"unverified input"}
case["self_declared_review_without_authorization"]=classify_material(a)["role"]
case["wrong_claim_without_pair"]=reviewed_direct_claim(a,claim,quote)
a.source_metadata["reviewed_direct_claims"]=[{"method":"manual-review-v064","url":url,"basis":"unverified input","claim":claim,"quote":quote}]
case["self_declared_pair_future_quote_past_claim"]=reviewed_direct_claim(a,claim,quote)
case["snapshot_articles_with_untrusted_review_records"]=sum(bool(v.source_metadata.get("material_evidence_role")) for v in arts.values())
save("review-boundary.json",case)
print(json.dumps(case,ensure_ascii=False))
