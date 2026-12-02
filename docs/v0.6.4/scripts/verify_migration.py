"""Verify the fixed snapshot and write row-level impact without exporting private notes or body text."""
import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "docs/v0.6.4/evidence/followup/impact"
SNAP_HASH = "656ad79439191a818a8fca9984de09cbf8f2c4f624690e1109dc1a12c87313ae"


def dump(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def read(path):
    con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def backup(src, dest):
    if dest.exists():
        raise FileExistsError(dest)
    a = read(src)
    b = sqlite3.connect(dest)
    a.backup(b)
    b.close()
    a.close()


def cli(path, *cmd, fail=False):
    r = subprocess.run([sys.executable, "-m", "alembic", *cmd], cwd=ROOT / "backend",
                       env=dict(os.environ, IW_DB_PATH=str(path.resolve())), capture_output=True, text=True, errors="replace")
    print(*cmd, "exit", r.returncode, r.stderr[-600:], flush=True)
    assert bool(r.returncode) == fail


def fingerprint(con, table, cols):
    h = hashlib.sha256()
    info = con.execute(f'pragma table_info("{table}")').fetchall()
    order = ",".join(r[1] for r in sorted(info,key=lambda r:r[5]) if r[5]) or "rowid"
    for row in con.execute(f'SELECT {",".join(cols)} FROM "{table}" ORDER BY {order}'):
        for value in row:
            b = repr(value).encode()
            h.update(len(b).to_bytes(8, "big") + b)
    return h.hexdigest()


def original_schema(con):
    tables = con.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")
    return {t: [c[1] for c in con.execute(f'pragma table_info("{t}")')] for (t,) in tables}


def compare(a, b, skip=None):
    skip = skip or {}
    for t, cols in original_schema(a).items():
        kept = [c for c in cols if c not in skip.get(t, set())]
        if kept:
            assert fingerprint(a,t,kept) == fingerprint(b,t,kept), t


def impact(src, path):
    sys.path.insert(0,str(ROOT / "backend"))
    os.environ["IW_DB_PATH"] = str(path.resolve())
    from app.db import session_scope
    from app.models import Article
    from app.events.source_identity import _load_registry, independence_of_article
    from app.material_evidence import classify_material
    from sqlalchemy import select
    roles, old, rules, impact_counts = Counter(), Counter(), Counter(), Counter()
    with session_scope() as s, (OUT / "materials.jsonl").open("w",encoding="utf8") as f:
        lookup = _load_registry(s)
        for a in s.scalars(select(Article).order_by(Article.article_id)):
            identity = independence_of_article(a, lookup=lookup)
            prior = bool(identity.independent and not identity.uncertain)
            m = classify_material(a)
            roles[m["role"]] += 1
            old[str(prior)] += 1
            rules[m["rule_id"]] += 1
            if prior and not m["is_primary"]:
                impact_counts["removed_from_primary"] += 1
                impact_counts["previously_primary_unknown" if m["is_unknown"] else "confirmed_nonprimary_previously_primary"] += 1
            f.write(json.dumps(dict(article_id=a.article_id, prior_primary=prior, publisher_role=identity.publisher_role,
                                    value_tier=a.value_tier, **{k:m[k] for k in ("role","rule_id","basis","evidence","method","review_required")}),ensure_ascii=False)+"\n")
    with closing(read(path)) as b:
        tables, changed = Counter(), Counter()
        changed_cols = {"alembic_version":{"version_num"}}
        with (OUT / "derived.jsonl").open("w",encoding="utf8") as f:
            for r in b.execute("select entity_type,entity_id,before_json,after_json from v064_migration_audit where phase in ('apply','correction_apply') order by id"):
                table, key, before, after = r
                before, after = json.loads(before),json.loads(after)
                changed_cols.setdefault(table,set()).update(after)
                if table == "articles":
                    continue
                tables[table] += 1
                delta = [k for k in before if before[k]!=after[k]]
                if table == "events" and any(k in delta for k in ("article_count","primary_material_count","independent_source_count","verified_evidence_count")):
                    changed["events_legacy_metrics_changed"] += 1
                f.write(json.dumps(dict(table=table,id=key,before=before,after=after),ensure_ascii=False)+"\n")
        # Protect every original field outside the explicitly journalled write set.
        compare(src, b, changed_cols)
        # Also verify each exact original row's metadata outside the added key.
        original_meta = dict(src.execute("select article_id,source_metadata from articles"))
        for aid,raw in b.execute("select article_id,source_metadata from articles"):
            new=json.loads(raw)
            prev=json.loads(original_meta[aid] or "{}") or {}
            for k in set(new)|set(prev):
                if k!="material_evidence_role":
                    assert prev[k] == new[k]
        assert not b.execute("pragma foreign_key_check").fetchall()
        assert b.execute("pragma integrity_check").fetchone()[0]=="ok"
        imported, enabled = b.execute("select count(*),coalesce(sum(enabled),0) from registry_sources where created_by='import_round2'").fetchone()
        candidates = json.loads((ROOT/"research/v0.6.2/round2/data/round2_normalized.json").read_text(encoding="utf8"))
        ids = {row["source_id"] for row in candidates}
        assert len(ids) == 107
        placeholders = ",".join("?" for _ in ids)
        present, active_candidates = b.execute(
            f"SELECT count(*),coalesce(sum(enabled),0) FROM registry_sources WHERE source_id IN ({placeholders})",
            sorted(ids)).fetchone()
        assert active_candidates == enabled == 0
        return dict(snapshot_sha256=SNAP_HASH, articles=sum(old.values()), legacy_primary=old, new_roles=roles, rule_hits=rules,
                    explicit_classification=sum(roles.values())-roles["UNKNOWN"], **impact_counts, journalled_entities=tables,
                    **changed, untouched_original_columns_verified=True, r2_imported=imported,r2_enabled=enabled, r2_candidate_ids=len(ids), r2_snapshot_rows=present)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--snapshot",type=Path,required=True)
    p.add_argument("--output-copy",type=Path,required=True)
    args=p.parse_args()
    OUT.mkdir(exist_ok=True, parents=True)
    assert hashlib.sha256(args.snapshot.read_bytes()).hexdigest()==SNAP_HASH
    target=args.output_copy.resolve()
    backup(args.snapshot,target)
    cli(target,"upgrade","head")
    source=read(args.snapshot)
    summary=impact(source,target)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        tmp=Path(tmp)
        restored=tmp/"restored.db"
        backup(target,restored)
        cli(restored,"upgrade","head")
        with closing(read(target)) as a, closing(read(restored)) as b:
            compare(a,b)
        cli(restored,"downgrade","0017_v063_evidence_version")
        with closing(read(restored)) as b:
            compare(source,b)
            versions = {r[0] for r in b.execute("select run_id from v064_migration_audit where phase in ('rolled_back','correction_rolled_back')")}
            assert versions == {"v0.6.4", "0019_review_corrections"}
        cli(restored,"upgrade","head")
        with closing(read(target)) as a, closing(read(restored)) as b:
            compare(a,b,{"v064_migration_audit":set(original_schema(a)["v064_migration_audit"])})
        interrupted=tmp/"interrupted.db"
        backup(args.snapshot,interrupted)
        c=sqlite3.connect(interrupted)
        c.execute("CREATE TRIGGER interrupt_migration BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'injected interruption'); END")
        c.close()
        cli(interrupted,"upgrade","head",fail=True)
        with closing(read(interrupted)) as b:
            compare(source,b)
        c=sqlite3.connect(interrupted)
        c.execute("DROP TRIGGER interrupt_migration")
        c.close()
        cli(interrupted,"upgrade","head")
        fresh=tmp/"fresh.db"
        subprocess.run([sys.executable, str(ROOT/"scripts/migrate_v062.py"), "--db", str(fresh),
                        "--steps", "schema", "--apply"], cwd=ROOT, check=True)
        with closing(read(fresh)) as b:
            assert b.execute("select count(*) from articles").fetchone()[0]==0
            assert b.execute("select phase from v064_migration_audit where entity_type='migration'").fetchone()[0]=="complete"
    source.close()
    summary["checks"]=["fresh initialization","0017 upgrade","repeat upgrade identical","online backup and restored upgrade",
                       "downgrade equals every original field","reapply identical current business data","injected interruption atomic","retry succeeds",
                       "SQLite integrity and foreign keys","unchanged source governance, bodies, URLs, notes and quotes"]
    dump("summary.json",summary)
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
