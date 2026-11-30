"""id03_i2c.py — ID-03：用真实 material_links 文章验证独立性口径。"""
import os, sys, json, sqlite3
from pathlib import Path
ROOT = Path(r"E:\Work\search\iw-v062")
DB = Path(os.environ.get("ID03_DB") or (ROOT / "data/runtime/v062_i2_dom.db"))
os.environ["IW_DB_PATH"] = str(DB)
os.environ["IW_SCHEDULER"] = "false"
sys.path.insert(0, str(ROOT / "backend"))
from app.events import source_identity as si

c = sqlite3.connect("file:%s?mode=ro" % DB.as_posix(), uri=True)
c.row_factory = sqlite3.Row
q = ("SELECT ml.article_id, rs.source_id, rs.organization_id, rs.publisher_role, "
     "rs.source_group_id, rs.legacy_pub_id FROM material_links ml "
     "JOIN registry_sources rs ON rs.source_id = ml.source_id "
     "WHERE ml.article_id IS NOT NULL")
rows = [dict(r) for r in c.execute(q)]
print("linked rows", len(rows))
by_org = {}
for r in rows:
    by_org.setdefault(r["organization_id"], []).append(r)
multi = {k: v for k, v in by_org.items() if len({x["article_id"] for x in v}) >= 2}
print("orgs with >=2 linked articles:", len(multi))

out = {"linked_rows": len(rows), "orgs_with_2plus": len(multi)}
if multi:
    org, grp = max(multi.items(), key=lambda kv: len({x["article_id"] for x in kv[1]}))
    aids = sorted({x["article_id"] for x in grp})[:2]
    out["same_org"] = {"org": org, "article_ids": aids,
                       "sources": [{"source_id": x["source_id"],
                                    "role": x["publisher_role"]} for x in grp[:4]],
                       "independent_count": si.count_independent_sources_for_articles(aids),
                       "detail": si.count_independent_detail(aids)}
    # 跨机构：另一机构的一篇文章
    other = next((o for o in multi if o != org), None)
    if other:
        aid2 = sorted({x["article_id"] for x in by_org[other]})[0]
        out["cross_org"] = {"orgs": [org, other], "article_ids": [aids[0], aid2],
                            "independent_count": si.count_independent_sources_for_articles(
                                [aids[0], aid2])}
    # 单篇文章
    out["single"] = {"article_id": aids[0],
                     "count": si.count_independent_sources_for_articles([aids[0]])}
print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
