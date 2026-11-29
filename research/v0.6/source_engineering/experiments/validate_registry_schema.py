"""
validate_registry_schema.py — 用 06_SOURCE_REGISTRY_SCHEMA.json 校验 07 登记表，
并对同一份数据跑一遍 Stage G 批量校验器（自测闭环）。

用法：
    python experiments/validate_registry_schema.py
退出码：0 = 全部通过；1 = 有 schema/语义错误。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import jsonschema  # noqa: E402

from se_v06 import gemini_validate  # noqa: E402

DOCS = ROOT.parents[2] / "docs" / "v0.6" / "source_engineering"
SCHEMA_PATH = DOCS / "06_SOURCE_REGISTRY_SCHEMA.json"
REGISTRY_PATH = DOCS / "07_VALIDATED_EXPERIMENTAL_SOURCES.json"


def main() -> int:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    source_schema = {
        "$schema": schema.get("$schema"),
        "$ref": "#/$defs/source",
        "$defs": schema.get("$defs", {}),
    }
    validator = jsonschema.Draft202012Validator(source_schema)

    failing = 0
    for rec in data["sources"]:
        errs = sorted(validator.iter_errors(rec), key=lambda e: list(e.path))
        if errs:
            failing += 1
            if failing <= 8:
                print("SCHEMA FAIL %s" % rec.get("source_id"))
                for e in errs[:4]:
                    print("   /%s: %s" % ("/".join(str(p) for p in e.path), e.message[:160]))
    print("[schema] records=%d failing=%d excluded=%d"
          % (len(data["sources"]), failing, len(data.get("excluded") or [])))

    # Stage G 自测：把 07 当作"外部交付物"校验一遍
    outcome = gemini_validate.validate_records(data["sources"], SCHEMA_PATH)
    errors = [i for i in outcome.issues if i.severity == "error"]
    warnings = [i for i in outcome.issues if i.severity == "warning"]
    print("[stageG] errors=%d warnings=%d probe_tasks=%d duplicates=%d conflicts=%d"
          % (len(errors), len(warnings), len(outcome.probe_tasks),
             len(outcome.duplicates), len(outcome.identity_conflicts)))
    for e in errors[:10]:
        print("   ERROR %s %s: %s" % (e.code, e.candidate_id, e.message[:120]))
    for w in warnings[:10]:
        print("   WARN  %s %s: %s" % (w.code, w.candidate_id, w.message[:120]))

    ok = failing == 0 and len(errors) == 0
    print("[result]", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
