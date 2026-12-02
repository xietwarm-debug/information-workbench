"""Validate the incremental migration using a backup produced by the released 0018 build."""
import argparse
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from verify_migration import backup, cli, read

REV = "0019_review_corrections"
OLD = "0018_v064_derived_audit"


def same_rows(first, second, *, journal=True):
    with closing(read(first)) as c:
        c.execute("ATTACH ? AS reference", (second.resolve().as_uri() + "?mode=ro",))
        tables = [r[0] for r in c.execute("SELECT name FROM main.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        for t in tables:
            test = "" if journal or t != "v064_migration_audit" else f" WHERE run_id <> '{REV}'"
            left = f'SELECT * FROM main."{t}"{test}'
            right = f'SELECT * FROM reference."{t}"{test}'
            for a, b in ((left, right), (right, left)):
                assert not c.execute(a + " EXCEPT " + b + " LIMIT 1").fetchone(), t


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", required=True, type=Path)
    parser.add_argument("--output-copy", required=True, type=Path)
    args = parser.parse_args()
    source, dest = args.snapshot, args.output_copy
    with closing(read(source)) as c:
        assert c.execute("SELECT version_num FROM alembic_version").fetchone()[0] == OLD
        assert c.execute("SELECT count(*) FROM articles").fetchone()[0] == 2762
        assert c.execute("SELECT count(*) FROM articles WHERE article_id IN (425,426) AND content_grade='FULLTEXT'").fetchone()[0] == 2
    backup(source, dest)
    cli(dest, "upgrade", REV)
    with closing(read(dest)) as c:
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not c.execute("PRAGMA foreign_key_check").fetchall()
        shells = [tuple(row) for row in c.execute("SELECT article_id,length(clean_content),content_grade,extraction_status FROM articles WHERE article_id IN (425,426) ORDER BY article_id")]
        assert shells == [(425,218,"METADATA","failed"),(426,218,"METADATA","failed")]
        counts = dict(c.execute("SELECT entity_type,count(*) FROM v064_migration_audit WHERE run_id=? AND phase='correction_apply' GROUP BY entity_type", (REV,)))
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        restored = Path(tmp)/"restored.db"
        backup(dest, restored)
        cli(restored, "upgrade", REV)
        same_rows(restored, dest)
        cli(restored, "downgrade", OLD)
        same_rows(restored, source, journal=False)
        with closing(sqlite3.connect(restored)) as c:
            c.execute("CREATE TRIGGER fail_0019 BEFORE UPDATE ON articles WHEN NEW.article_id=425 BEGIN SELECT RAISE(ABORT,'injected interruption'); END")
        cli(restored, "upgrade", REV, fail=True)
        same_rows(restored, source, journal=False)
        with closing(sqlite3.connect(restored)) as c:
            assert c.execute("SELECT count(*) FROM v064_migration_audit WHERE run_id=? AND phase='correction_complete'",(REV,)).fetchone()[0] == 1
            c.execute("DROP TRIGGER fail_0019")
        cli(restored, "upgrade", REV)
        same_rows(restored, dest, journal=False)
    print(json.dumps({"revision":REV,"source_revision":OLD,"corrected_shells":shells,"journalled_rows":counts,
                      "checks":["online backup", "idempotent upgrade", "rollback all original fields", "atomic failure", "retry reproduces migrated rows"]}, indent=2))


if __name__ == "__main__":
    main()
