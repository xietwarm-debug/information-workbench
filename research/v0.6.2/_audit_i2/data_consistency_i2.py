"""data_consistency_i2.py — ID-01 / UI-01 / 迁移一致性 / content_grade 分布。只读。"""
import json
import sqlite3
from pathlib import Path

RT = Path(r"E:\Work\search\iw-v062\data\runtime")
OUT = Path(r"E:\Work\search\iw-v062\research\v0.6.2\_audit_i2\evidence")
OUT.mkdir(parents=True, exist_ok=True)
R = {}


def ro(p):
    c = sqlite3.connect("file:%s?mode=ro" % Path(p).as_posix(), uri=True)
    c.row_factory = sqlite3.Row
    return c


def cols(con, t):
    return [r[1] for r in con.execute("PRAGMA table_info(%s)" % t)]


# ---------------- 迁移版本 ----------------
R["alembic"] = {}
for name in ("workbench", "v062_acceptance", "v062_ident_empty", "v062_ident_upgraded",
             "v062_deploy_empty", "v062_audit2"):
    p = RT / (name + ".db")
    if not p.exists():
        R["alembic"][name] = "missing"
        continue
    con = ro(p)
    try:
        v = [r[0] for r in con.execute("SELECT version_num FROM alembic_version")]
    except Exception as exc:  # noqa: BLE001
        v = "ERR:%s" % exc
    R["alembic"][name] = v
    con.close()

# ---------------- ID-01：空库建 vs 升级库，逐源比较身份三列 ----------------
def snap(name):
    con = ro(RT / (name + ".db"))
    c = cols(con, "registry_sources")
    sel = [x for x in ("source_id", "organization_id", "source_group_id",
                       "publisher_key", "publisher_name", "independence_key",
                       "status", "enabled") if x in c]
    rows = {r["source_id"]: dict(r) for r in con.execute(
        "SELECT %s FROM registry_sources" % ",".join(sel))}
    con.close()
    return rows, sel


R["ID_01"] = {}
for pair in [("v062_ident_empty", "v062_ident_upgraded"),
             ("v062_deploy_empty", "v062_deploy"),
             ("v062_ident_empty", "v062_acceptance")]:
    a, b = pair
    if not (RT / (a + ".db")).exists() or not (RT / (b + ".db")).exists():
        R["ID_01"]["%s_vs_%s" % pair] = "missing db"
        continue
    A, sel = snap(a)
    B, _ = snap(b)
    only_a = sorted(set(A) - set(B))
    only_b = sorted(set(B) - set(A))
    diff = []
    for sid in sorted(set(A) & set(B)):
        d = {k: [A[sid][k], B[sid][k]] for k in sel
             if k != "source_id" and A[sid][k] != B[sid][k]}
        if d:
            diff.append({"source_id": sid, "diff": d})
    R["ID_01"]["%s_vs_%s" % pair] = {
        "rows_a": len(A), "rows_b": len(B), "only_a": len(only_a), "only_b": len(only_b),
        "identity_diff_count": len(diff),
        "org_diff": sum(1 for d in diff if "organization_id" in d["diff"]),
        "group_diff": sum(1 for d in diff if "source_group_id" in d["diff"]),
        "publisher_diff": sum(1 for d in diff if "publisher_key" in d["diff"]),
        "samples": diff[:8],
    }

# ---------------- UI-01：primary_domain 是否还有主机形态 ----------------
R["UI_01_primary_domain"] = {}
for name in ("v062_acceptance", "v062_audit2", "workbench"):
    p = RT / (name + ".db")
    if not p.exists():
        continue
    con = ro(p)
    try:
        tot = con.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        rows = con.execute(
            "SELECT primary_domain, COUNT(*) n FROM articles "
            "WHERE primary_domain IS NOT NULL AND primary_domain<>'' "
            "GROUP BY primary_domain ORDER BY n DESC").fetchall()
    except Exception as exc:  # noqa: BLE001
        R["UI_01_primary_domain"][name] = "ERR:%s" % exc
        con.close()
        continue
    doms = [{"domain": r[0], "n": r[1]} for r in rows]
    # 主机形态：含点、且不是已知领域短语；或以 www./.com/.org 等 TLD 结尾
    import re
    host_like = [d for d in doms
                 if d["domain"] and re.fullmatch(r"[a-z0-9.\-]+\.[a-z]{2,}", d["domain"])]
    R["UI_01_primary_domain"][name] = {
        "articles": tot, "distinct_domains": len(doms),
        "host_like_domains": host_like, "host_like_count": len(host_like),
        "top": doms[:8]}
    con.close()

# ---------------- content_grade 分布 ----------------
R["content_grade"] = {}
for name in ("v062_acceptance", "v062_audit2"):
    con = ro(RT / (name + ".db"))
    c = cols(con, "articles")
    key = next((k for k in ("content_grade", "grade", "body_grade") if k in c), None)
    if key is None:
        R["content_grade"][name] = {"error": "no grade column", "cols": c}
        con.close()
        continue
    tot = con.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    dist = {r[0]: r[1] for r in con.execute(
        "SELECT %s, COUNT(*) FROM articles GROUP BY %s ORDER BY 2 DESC" % (key, key))}
    # 分级与正文长度是否一致（粗查：FULLTEXT 应有实质正文）
    mismatch = con.execute(
        "SELECT COUNT(*) FROM articles WHERE %s='FULLTEXT' AND "
        "(clean_content IS NULL OR LENGTH(clean_content)<200)" % key).fetchone()[0]
    ft = dist.get("FULLTEXT", 0)
    R["content_grade"][name] = {"total": tot, "column": key, "distribution": dist,
                                "fulltext_with_thin_body": mismatch,
                                "fulltext_share_pct": round(100.0 * ft / tot, 2) if tot else None}
    con.close()

# ---------------- ID-01 附带：融合交付文件 org 是否与库一致 ----------------
merged = Path(r"E:\Work\search\iw-v062\research\v0.6.1/fusion/out/merged_registry.json")
if merged.exists():
    data = json.loads(merged.read_text(encoding="utf-8"))
    con = ro(RT / "v062_acceptance.db")
    db = {r[0]: r[1] for r in con.execute(
        "SELECT source_id, organization_id FROM registry_sources")}
    con.close()
    drift = [{"source_id": r["source_id"], "file_org": r.get("organization_id"),
              "db_org": db.get(r["source_id"])}
             for r in data if r["source_id"] in db
             and r.get("organization_id") != db.get(r["source_id"])]
    R["ID_01_merged_delivery_drift"] = {"merged_rows": len(data),
                                        "matched": sum(1 for r in data if r["source_id"] in db),
                                        "drift_count": len(drift), "samples": drift[:5]}
else:
    R["ID_01_merged_delivery_drift"] = "merged_registry.json missing"

json.dump(R, open(OUT / "data_consistency_i2.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=2, default=str)
print(json.dumps(R, ensure_ascii=False, indent=1, default=str))
