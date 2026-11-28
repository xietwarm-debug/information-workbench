#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
package.py —— 生成 v0.2.1 交付包（排除临时/缓存/本地数据）

用法：python scripts/package.py [--out D:\\path] [--name information-workbench-v0.4.1.zip]
"""
from __future__ import annotations

import argparse
import fnmatch
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 注意：**不能**排除 frontend/dist（它是构建产物，随包交付，否则解包即白屏）
EXCLUDE_DIRS = {
    ".git", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".vite", "backups", "_work", ".venv", "venv", "htmlcov", ".idea", ".vscode",
}
EXCLUDE_GLOBS = [
    "*.pyc", "*.pyo", "*.log", "*.tmp", "*.db-wal", "*.db-shm", "*.zip",
    "data/runtime/*.db", "data/runtime/*.json", "data/runtime/*.jsonl",
    "data/runtime/reprocess_progress.json", "evidence/**/*.log",
    # 本地私密与运行时文件，绝不进交付包
    ".env", ".env.local", "**/scheduler.lock", "**/*.pid",
    "data/runtime/exports/**", "data/runtime/backups/**", "**/__pycache__/**",
    "evidence/v0.3/eval_db.db",
    "evidence/v0.4/evalA_db.db",
    "evidence/v0.4.1/evalA_before.db",
    "evidence/v0.4.1/evalA_after.db",
    "evidence/v0.4/db_snapshot_desensitized.db",
    "evidence/v0.3/db_snapshot_desensitized.db",   # 实验 A 用的库副本（含真实内容）→ 不打包   # 评测库副本（含真实内容）→ 用脱敏快照代替
    "evidence/collected_sample.json", "config/adapters/_*.yaml",
]
KEEP = ["data/runtime/.gitkeep", "data/runtime/README.md", "frontend/dist/index.html"]


def included(p: Path) -> bool:
    rel = p.relative_to(ROOT).as_posix()
    if rel in KEEP:
        return True
    if any(part in EXCLUDE_DIRS for part in p.relative_to(ROOT).parts[:-1]):
        return False
    if p.name in EXCLUDE_DIRS:
        return False
    for g in EXCLUDE_GLOBS:
        if fnmatch.fnmatch(rel, g):
            return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT.parent))
    ap.add_argument("--name", default="information-workbench-v0.4.1.zip")
    a = ap.parse_args()
    out = Path(a.out) / a.name
    if out.exists():
        out.unlink()
    n = 0
    total = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(ROOT.rglob("*")):
            if not p.is_file():
                continue
            if not included(p):
                continue
            arc = Path("information-workbench") / p.relative_to(ROOT)
            z.write(p, arc.as_posix())
            n += 1
            total += p.stat().st_size
    size_mb = out.stat().st_size / 1024 / 1024
    print("打包完成：%s" % out)
    print("文件数 %d，原始 %.2f MB，压缩后 %.2f MB" % (n, total / 1024 / 1024, size_mb))
    # 自检：关键文件必须在包里
    need = ["docs/v0.4.1/00_RELEASE_SUMMARY.md",
            "docs/v0.4.1/01_SYSTEM_REALITY_AUDIT.md",
            "docs/v0.4.1/02_DEFECTS_AND_FIXES.md",
            "docs/v0.4.1/03_SEARCH_AND_CLUSTERING_QUALITY.md",
            "docs/v0.4.1/04_FIVE_REAL_EVENT_CASES.md",
            "docs/v0.4.1/05_AUTOMATED_RUNTIME_TEST.md",
            "docs/v0.4.1/06_INDEPENDENT_ACCEPTANCE.md",
            "docs/v0.4.1/07_KNOWN_LIMITATIONS.md",
            "docs/v0.4.1/00_RELEASE_SUMMARY.md",
            "docs/v0.4.1/01_SYSTEM_REALITY_AUDIT.md",
            "docs/v0.4.1/02_DEFECTS_AND_FIXES.md",
            "docs/v0.4.1/03_SEARCH_AND_CLUSTERING_QUALITY.md",
            "docs/v0.4.1/04_FIVE_REAL_EVENT_CASES.md",
            "docs/v0.4.1/05_AUTOMATED_RUNTIME_TEST.md",
            "docs/v0.4.1/06_INDEPENDENT_ACCEPTANCE.md",
            "docs/v0.4.1/07_KNOWN_LIMITATIONS.md",
            "docs/v0.4.1/00_RELEASE_SUMMARY.md",
            "docs/v0.4.1/01_SYSTEM_REALITY_AUDIT.md",
            "docs/v0.4.1/02_DEFECTS_AND_FIXES.md",
            "docs/v0.4.1/03_SEARCH_AND_CLUSTERING_QUALITY.md",
            "docs/v0.4.1/04_FIVE_REAL_EVENT_CASES.md",
            "docs/v0.4.1/05_AUTOMATED_RUNTIME_TEST.md",
            "docs/v0.4.1/06_INDEPENDENT_ACCEPTANCE.md",
            "docs/v0.4.1/07_KNOWN_LIMITATIONS.md",
            "docs/v0.4.1/00_RELEASE_SUMMARY.md",
            "docs/v0.4.1/01_SYSTEM_REALITY_AUDIT.md",
            "docs/v0.4.1/02_DEFECTS_AND_FIXES.md",
            "docs/v0.4.1/03_SEARCH_AND_CLUSTERING_QUALITY.md",
            "docs/v0.4.1/04_FIVE_REAL_EVENT_CASES.md",
            "docs/v0.4.1/05_AUTOMATED_RUNTIME_TEST.md",
            "docs/v0.4.1/06_INDEPENDENT_ACCEPTANCE.md",
            "docs/v0.4.1/07_KNOWN_LIMITATIONS.md",
            "docs/v0.4.1/00_RELEASE_SUMMARY.md",
            "docs/v0.4.1/01_SYSTEM_REALITY_AUDIT.md",
            "docs/v0.4.1/02_DEFECTS_AND_FIXES.md",
            "docs/v0.4.1/03_SEARCH_AND_CLUSTERING_QUALITY.md",
            "docs/v0.4.1/04_FIVE_REAL_EVENT_CASES.md",
            "docs/v0.4.1/05_AUTOMATED_RUNTIME_TEST.md",
            "docs/v0.4.1/06_INDEPENDENT_ACCEPTANCE.md",
            "docs/v0.4.1/07_KNOWN_LIMITATIONS.md",
            "docs/v0.4.1/00_RELEASE_SUMMARY.md",
            "docs/v0.4.1/01_SYSTEM_REALITY_AUDIT.md",
            "docs/v0.4.1/02_DEFECTS_AND_FIXES.md",
            "docs/v0.4.1/03_SEARCH_AND_CLUSTERING_QUALITY.md",
            "docs/v0.4.1/04_FIVE_REAL_EVENT_CASES.md",
            "docs/v0.4.1/05_AUTOMATED_RUNTIME_TEST.md",
            "docs/v0.4.1/06_INDEPENDENT_ACCEPTANCE.md",
            "docs/v0.4.1/07_KNOWN_LIMITATIONS.md",
            "docs/v0.4.1/00_RELEASE_SUMMARY.md",
            "docs/v0.4.1/01_SYSTEM_REALITY_AUDIT.md",
            "docs/v0.4.1/02_DEFECTS_AND_FIXES.md",
            "docs/v0.4.1/03_SEARCH_AND_CLUSTERING_QUALITY.md",
            "docs/v0.4.1/04_FIVE_REAL_EVENT_CASES.md",
            "docs/v0.4.1/05_AUTOMATED_RUNTIME_TEST.md",
            "docs/v0.4.1/06_INDEPENDENT_ACCEPTANCE.md",
            "docs/v0.4.1/07_KNOWN_LIMITATIONS.md",
            "docs/v0.4.1/00_RELEASE_SUMMARY.md",
            "docs/v0.4.1/01_SYSTEM_REALITY_AUDIT.md",
            "docs/v0.4.1/02_DEFECTS_AND_FIXES.md",
            "docs/v0.4.1/03_SEARCH_AND_CLUSTERING_QUALITY.md",
            "docs/v0.4.1/04_FIVE_REAL_EVENT_CASES.md",
            "docs/v0.4.1/05_AUTOMATED_RUNTIME_TEST.md",
            "docs/v0.4.1/06_INDEPENDENT_ACCEPTANCE.md",
            "docs/v0.4.1/07_KNOWN_LIMITATIONS.md",
            "docs/v0.4.1/00_RELEASE_SUMMARY.md",
            "docs/v0.4.1/01_SYSTEM_REALITY_AUDIT.md",
            "docs/v0.4.1/02_DEFECTS_AND_FIXES.md",
            "docs/v0.4.1/03_SEARCH_AND_CLUSTERING_QUALITY.md",
            "docs/v0.4.1/04_FIVE_REAL_EVENT_CASES.md",
            "docs/v0.4.1/05_AUTOMATED_RUNTIME_TEST.md",
            "docs/v0.4.1/06_INDEPENDENT_ACCEPTANCE.md",
            "docs/v0.4.1/07_KNOWN_LIMITATIONS.md",
            "docs/v0.4.1/00_RELEASE_SUMMARY.md",
            "docs/v0.4.1/01_SYSTEM_REALITY_AUDIT.md",
            "docs/v0.4.1/02_DEFECTS_AND_FIXES.md",
            "docs/v0.4.1/03_SEARCH_AND_CLUSTERING_QUALITY.md",
            "docs/v0.4.1/04_FIVE_REAL_EVENT_CASES.md",
            "docs/v0.4.1/05_AUTOMATED_RUNTIME_TEST.md",
            "docs/v0.4.1/06_INDEPENDENT_ACCEPTANCE.md",
            "docs/v0.4.1/07_KNOWN_LIMITATIONS.md",
            "docs/v0.4.1/00_RELEASE_SUMMARY.md",
            "docs/v0.4.1/01_SYSTEM_REALITY_AUDIT.md",
            "docs/v0.4.1/02_DEFECTS_AND_FIXES.md",
            "docs/v0.4.1/03_SEARCH_AND_CLUSTERING_QUALITY.md",
            "docs/v0.4.1/04_FIVE_REAL_EVENT_CASES.md",
            "docs/v0.4.1/05_AUTOMATED_RUNTIME_TEST.md",
            "docs/v0.4.1/06_INDEPENDENT_ACCEPTANCE.md",
            "docs/v0.4.1/07_KNOWN_LIMITATIONS.md",
            "docs/v0.4.1/00_RELEASE_SUMMARY.md",
            "docs/v0.4.1/01_SYSTEM_REALITY_AUDIT.md",
            "docs/v0.4.1/02_DEFECTS_AND_FIXES.md",
            "docs/v0.4.1/03_SEARCH_AND_CLUSTERING_QUALITY.md",
            "docs/v0.4.1/04_FIVE_REAL_EVENT_CASES.md",
            "docs/v0.4.1/05_AUTOMATED_RUNTIME_TEST.md",
            "docs/v0.4.1/06_INDEPENDENT_ACCEPTANCE.md",
            "docs/v0.4.1/07_KNOWN_LIMITATIONS.md",
            "docs/v0.4/00_RELEASE_SUMMARY.md", "docs/v0.4/21_KNOWN_LIMITATIONS.md",
            "docs/v0.4/02_ACTIVE_RESEARCH_ARCHITECTURE.md",
            "docs/v0.4/15_REAL_EVENT_EXPERIMENTS.md",
            "docs/v0.4/16_SEARCH_QUALITY_BENCHMARK.md",
            "docs/v0.3/04_EVENT_CLUSTERING_ARCHITECTURE.md",
            "docs/v0.3/11_CLUSTERING_BENCHMARK.md",
            "docs/v0.3/12_REAL_WORLD_EVENT_CASES.md",
            "docs/v0.2.3/01_FIXES.md", "docs/v0.2.3/04_VALIDATION_500.md",
            "docs/v0.2.2/01_AI_ACCESS_AND_SECURITY.md",
            "docs/v0.2.2/03_MODEL_EVALUATION_200.md",
            "backend/migrations/versions/0003_value_time_lang.py",
            "backend/migrations/versions/0005_ai_stages.py",
            "backend/app/quality/numcheck.py",
            "backend/app/analysis/pipeline.py",
            "scripts/queue_drain.py", "scripts/v3_cluster_run.py", "scripts/v3_real_run.py",
            "scripts/v3_eval.py", "scripts/v4_experiment.py", "scripts/v4_real_research.py",
            "scripts/v4_real_research_fast.py", "scripts/v41_audit.py", "scripts/v41_live_test.py",
            "scripts/v41_five_cases.py", "scripts/v41_search_bench.py",
            "scripts/v41_repair_provenance.py", "scripts/v41_repair_tasks.py",
            "scripts/v41_onboard_source.py", "scripts/v41_docs.py",
            "scripts/v41_docs2.py", "scripts/v41_docs3.py",
            "scripts/v41_audit.py", "scripts/v41_live_test.py",
            "scripts/v41_five_cases.py", "scripts/v41_search_bench.py",
            "scripts/v41_repair_provenance.py", "scripts/v41_repair_tasks.py",
            "scripts/v41_onboard_source.py", "scripts/v41_docs.py",
            "scripts/v41_docs2.py", "scripts/v41_docs3.py",
            "scripts/v41_audit.py", "scripts/v41_live_test.py",
            "scripts/v41_five_cases.py", "scripts/v41_search_bench.py",
            "scripts/v41_repair_provenance.py", "scripts/v41_repair_tasks.py",
            "scripts/v41_onboard_source.py", "scripts/v41_docs.py",
            "scripts/v41_docs2.py", "scripts/v41_docs3.py",
            "scripts/v41_audit.py", "scripts/v41_live_test.py",
            "scripts/v41_five_cases.py", "scripts/v41_search_bench.py",
            "scripts/v41_repair_provenance.py", "scripts/v41_repair_tasks.py",
            "scripts/v41_onboard_source.py", "scripts/v41_docs.py",
            "scripts/v41_docs2.py", "scripts/v41_docs3.py",
            "scripts/v41_audit.py", "scripts/v41_live_test.py",
            "scripts/v41_five_cases.py", "scripts/v41_search_bench.py",
            "scripts/v41_repair_provenance.py", "scripts/v41_repair_tasks.py",
            "scripts/v41_onboard_source.py", "scripts/v41_docs.py",
            "scripts/v41_docs2.py", "scripts/v41_docs3.py",
            "scripts/v41_audit.py", "scripts/v41_live_test.py",
            "scripts/v41_five_cases.py", "scripts/v41_search_bench.py",
            "scripts/v41_repair_provenance.py", "scripts/v41_repair_tasks.py",
            "scripts/v41_onboard_source.py", "scripts/v41_docs.py",
            "scripts/v41_docs2.py", "scripts/v41_docs3.py",
            "scripts/v41_audit.py", "scripts/v41_live_test.py",
            "scripts/v41_five_cases.py", "scripts/v41_search_bench.py",
            "scripts/v41_repair_provenance.py", "scripts/v41_repair_tasks.py",
            "scripts/v41_onboard_source.py", "scripts/v41_docs.py",
            "scripts/v41_docs2.py", "scripts/v41_docs3.py",
            "scripts/v41_audit.py", "scripts/v41_live_test.py",
            "scripts/v41_five_cases.py", "scripts/v41_search_bench.py",
            "scripts/v41_repair_provenance.py", "scripts/v41_repair_tasks.py",
            "scripts/v41_onboard_source.py", "scripts/v41_docs.py",
            "scripts/v41_docs2.py", "scripts/v41_docs3.py",
            "scripts/v41_audit.py", "scripts/v41_live_test.py",
            "scripts/v41_five_cases.py", "scripts/v41_search_bench.py",
            "scripts/v41_repair_provenance.py", "scripts/v41_repair_tasks.py",
            "scripts/v41_onboard_source.py", "scripts/v41_docs.py",
            "scripts/v41_docs2.py", "scripts/v41_docs3.py",
            "scripts/v41_audit.py", "scripts/v41_live_test.py",
            "scripts/v41_five_cases.py", "scripts/v41_search_bench.py",
            "scripts/v41_repair_provenance.py", "scripts/v41_repair_tasks.py",
            "scripts/v41_onboard_source.py", "scripts/v41_docs.py",
            "scripts/v41_docs2.py", "scripts/v41_docs3.py",
            "scripts/v41_audit.py", "scripts/v41_live_test.py",
            "scripts/v41_five_cases.py", "scripts/v41_search_bench.py",
            "scripts/v41_repair_provenance.py", "scripts/v41_repair_tasks.py",
            "scripts/v41_onboard_source.py", "scripts/v41_docs.py",
            "scripts/v41_docs2.py", "scripts/v41_docs3.py",
            "scripts/v41_audit.py", "scripts/v41_live_test.py",
            "scripts/v41_five_cases.py", "scripts/v41_search_bench.py",
            "scripts/v41_repair_provenance.py", "scripts/v41_repair_tasks.py",
            "scripts/v41_onboard_source.py", "scripts/v41_docs.py",
            "scripts/v41_docs2.py", "scripts/v41_docs3.py",
            "scripts/v4_finalize.py",
            "backend/app/research/providers.py", "backend/app/api/research.py",
            "scripts/v3_finalize.py", "backend/tests/test_stability_v023.py",
            "backend/tests/test_events_v030.py", "backend/tests/test_research_v040.py",
            "backend/tests/test_v041_state_machine.py",
            "backend/tests/test_v041_state_machine.py",
            "backend/tests/test_v041_state_machine.py",
            "backend/tests/test_v041_state_machine.py",
            "backend/tests/test_v041_state_machine.py",
            "backend/tests/test_v041_state_machine.py",
            "backend/tests/test_v041_state_machine.py",
            "backend/tests/test_v041_state_machine.py",
            "backend/tests/test_v041_state_machine.py",
            "backend/tests/test_v041_state_machine.py",
            "backend/tests/test_v041_state_machine.py",
            "backend/tests/test_v041_state_machine.py",
            "scripts/ai_setup.py", "scripts/ai_benchmark.py",
            "scripts/ai_audit.py", "scripts/ai_production_run.py",
            "backend/migrations/versions/0004_domain_method.py",
            "scripts/reprocess.py", "scripts/baseline_audit.py", "scripts/benchmark_eval.py",
            "scripts/regression_compare.py", "scripts/perf_check.py",
            "scripts/source_optimization.py", "scripts/ai_eval.py",
            "backend/app/quality/value.py", "backend/app/quality/time_model.py",
            "backend/app/quality/lang.py", "backend/app/api/homepage.py",
            "evidence/v0.4/db_snapshot_desensitized.db",
            "evidence/v0.4.1/stage0_audit.json",
            "evidence/v0.4.1/live_scheduler_test.json",
            "evidence/v0.4.1/five_cases_summary.json",
            "evidence/v0.4.1/search_benchmark_20q.json",
            "evidence/v0.4.1/provenance_repair.json",
            "evidence/v0.4.1/task_repair.json",
            "evidence/v0.4.1/cluster_diagnosis.json",
            "evidence/v0.4.1/cluster_before_after.json",
            "evidence/v0.4.1/reference_review.json",
            "evidence/v0.4.1/source_onboarding.json",
            "evidence/v0.4.1/ux_clickthrough.md",
            "evidence/v0.4.1/real_research_batch.json",
            "evidence/v0.4/clustering_benchmark_v03_baseline.json",
            "evidence/v0.4/clustering_benchmark_v04_A.json",
            "evidence/v0.4/experiment_C.json",
            "evidence/v0.4/final_facts.json",
            "evidence/v0.4/search_provider_probe.json",
            "evidence/v0.3/clustering_benchmark.json",
            "evidence/v0.3/reference_events.json",
            "evidence/v0.3/real_run.json",
            "evidence/v0.3/embedding_eval.json",
            "evidence/v0.3/eval_set.json",
            "evidence/v0.3/independent_review.md",
            "evidence/v0.3/event_review_10.md",
            "evidence/v0.3/false_positive_pairs.json",
            "evidence/v0.2.3/final_snapshot.json",
            "evidence/v0.2.3/queue_drain_drain520b.json",
            "evidence/v0.2.2/ai_benchmark_summary.json",
            "evidence/v0.2.2/ai_audit_production.json",
            "evidence/v0.2.2/ai_briefs.json",
            "evidence/v0.2.1/benchmark_set.json",
            "frontend/dist/index.html"]
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
    missing = [x for x in need if ("information-workbench/" + x) not in names]
    print("关键文件缺失：", missing or "无")
    print("生成时间：", datetime.now().isoformat(timespec="seconds"))
    return 0 if not missing else 1


if __name__ == "__main__":
    raise SystemExit(main())
