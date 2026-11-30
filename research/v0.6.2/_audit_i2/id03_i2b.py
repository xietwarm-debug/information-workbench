"""id03_i2.py 鈥?鐢ㄧ湡瀹炶縼绉诲簱楠岃瘉 ID-03锛氱嫭绔嬫€ф寜 organization_id + 瑙掕壊锛岃€岄潪 legacy pub_id銆?""
import os, sys, json, sqlite3
from pathlib import Path
ROOT = Path(r"E:\Work\search\iw-v062")
DB = ROOT / "data/runtime/v062_i2_dom.db"
os.environ["IW_DB_PATH"] = str(DB)
os.environ["IW_SCHEDULER"] = "false"
sys.path.insert(0, str(ROOT / "backend"))

from types import SimpleNamespace
from app.events import source_identity as si

c = sqlite3.connect("file:%s?mode=ro" % DB.as_posix(), uri=True)
c.row_factory = sqlite3.Row

# 鎵惧悓涓€鏈烘瀯涓嬬殑澶氭潯鏉ユ簮锛堣法 publisher锛変笌涓嶅悓鏈烘瀯
rows = [dict(r) for r in c.execute(
    "SELECT source_id, organization_id, publisher_key, publisher_role, source_group_id, "
    "legacy_pub_id FROM registry_sources")]
by_org = {}
for r in rows:
    by_org.setdefault(r["organization_id"], []).append(r)
multi = {k: v for k, v in by_org.items() if len(v) >= 3}
print("orgs", len(by_org), "sources", len(rows), "orgs_with_3plus", len(multi))

out = {"orgs": len(by_org), "sources": len(rows)}
if multi:
    org, group = max(multi.items(), key=lambda kv: len(kv[1]))
    sample = group[:3]
    out["same_org_sample"] = [
        {k: s[k] for k in ("source_id", "publisher_key", "publisher_role",
                           "source_group_id", "legacy_pub_id")} for s in sample]
    # 鏋勯€犱笁鏉?鍚屾満鏋勪笉鍚屾潵婧?鐨勫亣鏂囩珷
    arts = [SimpleNamespace(article_id=i, pub_id=s["legacy_pub_id"] or s["source_id"],
                            canonical_url=None, original_url="https://x/%s" % s["source_id"],
                            original_title="t", clean_content="", source_metadata={
                                "registry_source_id": s["source_id"]})
            for i, s in enumerate(sample)]
    keys = [si.publisher_key_of(a) for a in arts]
    out["same_org_keys"] = keys
    out["same_org_distinct_keys"] = len(set(keys))
    out["same_org_independent_count"] = si.count_independent_sources_for_articles(
        [a.article_id for a in arts])

    # 涓や釜涓嶅悓鏈烘瀯
    others = [o for o in by_org if o != org][:1]
    if others:
        o2 = others[0]
        a4 = SimpleNamespace(article_id=99, pub_id=None, canonical_url=None,
                             original_url="https://y", original_title="t",
                             clean_content="", source_metadata={
                                 "registry_source_id": o2 and by_org[o2][0]["source_id"]})
        out["cross_org_keys"] = [keys[0], si.publisher_key_of(a4)]
        out["cross_org_independent_count"] = si.count_independent_sources_for_articles([0, 99])

# 鍙嶄緥锛氬悓鏈烘瀯 + 鍚?legacy_pub_id锛堟棫鍙ｅ緞浼氱畻鎴?2锛?print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
