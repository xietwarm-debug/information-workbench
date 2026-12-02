"""Apply or roll back the versioned hotfix on an explicitly selected SQLite file."""
import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--apply", action="store_true")
    operation.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    if not args.db.is_file():
        parser.error("select an existing database copy")
    command = ["downgrade", "0017_v063_evidence_version"] if args.rollback else ["upgrade", "0018_v064_derived_audit"]
    subprocess.run([sys.executable, "-m", "alembic", *command], cwd=ROOT / "backend",
                   env=dict(os.environ, IW_DB_PATH=str(args.db.resolve())), check=True)


if __name__ == "__main__":
    main()
