"""fulltext_repair.py —— D4：受影响数据修复（对既有"无正文/仅摘要"材料补齐全文）

用法（**只在副本上跑**，绝不碰 `data/runtime/workbench.db`）：

    python research/v0.6.2/scripts/fulltext_repair.py \
        --db data/runtime/v062_col_repair.db --dry-run --limit 40
    python research/v0.6.2/scripts/fulltext_repair.py \
        --db data/runtime/v062_col_repair.db --apply --limit 40 --max-requests 120

设计要点：
  * **幂等**：只处理 `content_grade != FULLTEXT` 的材料；已补齐的下次直接跳过；
    队列有唯一键 `(article_id)`，版本表有唯一键 `(article_id, version_no)`；
  * **不改** 原发布时间 / `time_state` / 溯源字段（`apply_fulltext()` 只动正文相关列，
    并在版本记录里写 `published_at_snapshot / time_state_snapshot / provenance_snapshot` 供复核）；
  * **每篇写正文版本记录**（`article_content_versions`：旧正文 + 旧指纹 + 前后分级/字符数 +
    引用重定位统计），可逐篇回滚审计；
  * **请求纪律**：同主机 ≥2s 间隔、总量 ≤120 次、每次请求写 `records/http_ledger.jsonl`；
  * 报告中给出：尝试数 / 成功数 / 失败原因分布 / 请求消耗（按主机）/ before-after 计数。

注意：预算语义由 B 组统一（`registry_runner` 的 `RequestBudget`）；本脚本只是在**离线修复**场景
里显式声明自己的请求上限，不修改运行时的预算定义。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _http_ledger import LedgerBudgetExceeded, RateLimitedFetcher  # noqa: E402

RECORDS = ROOT / "research" / "v0.6.2" / "records"
RECORDS.mkdir(parents=True, exist_ok=True)

#: 受保护的数据目录：任何情况下都不允许把修复指向运行库
FORBIDDEN = ("information-workbench/data/runtime", "iw-v062/data/runtime/workbench.db")


def _as_iso(value) -> str | None:
    """把 datetime / 字符串统一成 `YYYY-MM-DDTHH:MM:SS`（秒级，丢弃时区差异）。"""
    if value is None:
        return None
    if isinstance(value, str):
        return value.replace(" ", "T")[:19]
    try:
        return value.replace(tzinfo=None).isoformat()[:19]
    except Exception:  # noqa: BLE001
        return str(value)[:19]


def _guard_db(path: Path, *, grade_only: bool = False) -> None:
    """保护最终验收主副本。

    * `--grade-only`（纯离线、幂等、只写 content_grade 一列）：**允许**作用于主副本——
      这正是"旧库升级"必做的一步，没有它安装完分级仍是 NULL（独立审计新问题 2）。
    * 联网抓取（`--apply` 的常规模式）：仍严格禁止碰主副本，避免演练污染验收数据。
    """
    if grade_only:
        return
    p = str(path.resolve()).lower()
    if p.endswith("workbench.db"):
        raise SystemExit("拒绝在 workbench.db 上做修复演练（那是最终验收主副本）")
    if "information-workbench\\data\\runtime" in p or "/information-workbench/data/runtime" in p:
        raise SystemExit("拒绝触碰 information-workbench/data/runtime")


def _counts(session) -> dict:
    from sqlalchemy import text
    row = session.execute(text(
        "SELECT COUNT(*) AS total, "
        "SUM(CASE WHEN COALESCE(clean_content,'')='' THEN 1 ELSE 0 END) AS empty_body, "
        "SUM(CASE WHEN LENGTH(COALESCE(clean_content,'')) BETWEEN 1 AND 199 THEN 1 ELSE 0 END)"
        " AS short_body, "
        "SUM(CASE WHEN content_grade='FULLTEXT' THEN 1 ELSE 0 END) AS fulltext, "
        "SUM(CASE WHEN content_grade='SUMMARY' THEN 1 ELSE 0 END) AS summary_only, "
        "SUM(CASE WHEN content_grade IN ('METADATA','MISSING') THEN 1 ELSE 0 END) AS metadata_only "
        "FROM articles WHERE COALESCE(processing_status,'') != 'FILTERED'")).fetchone()
    keys = ("total", "empty_body", "short_body", "fulltext", "summary_only", "metadata_only")
    return {k: int(v or 0) for k, v in zip(keys, tuple(row))}


def main(argv: list[str] | None = None) -> dict:
    ap = argparse.ArgumentParser(description="D4 正文补全修复（副本专用，幂等）")
    ap.add_argument("--db", default=str(ROOT / "data" / "runtime" / "v062_col_repair.db"))
    ap.add_argument("--dry-run", action="store_true", help="只统计计划，不发任何真实请求")
    ap.add_argument("--grade-only", action="store_true",
                    help="纯离线：只用现有正文重算 content_grade（不发任何网络请求）")
    ap.add_argument("--apply", action="store_true", help="真正抓取并版本化回填")
    ap.add_argument("--limit", type=int, default=40, help="本次最多处理多少条材料")
    ap.add_argument("--max-requests", type=int, default=120, help="本次真实请求上限（≤120）")
    ap.add_argument("--min-interval", type=float, default=2.0, help="同主机最小间隔（秒）")
    ap.add_argument("--max-attempts", type=int, default=3)
    ap.add_argument("--hosts", default="", help="只在这些主机上补（逗号分隔，演练常用）")
    ap.add_argument("--report", default=None)
    args = ap.parse_args(argv)
    if not args.dry_run and not args.apply:
        raise SystemExit("必须显式指定 --dry-run 或 --apply")

    # ---- 先绑定目标库，再做任何 app.* 导入（否则 ORM 会绑到默认库，见审计新问题 2）----
    db = Path(args.db)
    _guard_db(db, grade_only=bool(args.grade_only))
    if not db.exists():
        raise SystemExit("副本不存在：%s" % db)
    os.environ["IW_DB_PATH"] = str(db)
    os.environ["IW_DATA_DIR"] = str(db.parent)
    os.environ["IW_SCHEDULER"] = "false"
    os.environ["IW_AI_ENABLED"] = "false"

    if args.grade_only:
        # ---- 纯离线分级回填：不发任何真实请求（迁移/安装流程用这个）----
        from sqlalchemy import inspect as _inspect
        from sqlalchemy import select as _sel

        from app.db import engine, session_scope
        from app.models import Article as _Art
        from app.registry import fulltext_backfill as fb

        _cols = {c["name"] for c in _inspect(engine).get_columns("articles")}
        if "content_grade" not in _cols:
            raise SystemExit(
                "目标库没有 articles.content_grade 列（alembic 未到 0014/0015）。"
                "请先跑 `scripts/migrate_v062.py --apply --steps schema`，"
                "否则这里会静默不落库。库=%s" % db)

        with session_scope() as session:
            rows = session.execute(_sel(_Art)).scalars().all()
            dist: dict[str, int] = {}
            changed = 0
            for art in rows:
                chars = len(art.clean_content or "")
                grade = fb.grade_of(
                    extraction_status=art.extraction_status, chars=chars,
                    from_summary=bool(chars) and (art.extraction_status or "").lower() != "ok",
                    structured=False, has_title=bool(art.original_title))
                dist[grade] = dist.get(grade, 0) + 1
                if getattr(art, "content_grade", None) != grade:
                    changed += 1
                    if args.apply:
                        # 必须走 ORM 映射列；若模型没映射，这里会立刻 AttributeError，
                        # 而不是像之前那样"改了 2758 条但一行没落库"。
                        if not hasattr(type(art), "content_grade"):
                            raise SystemExit(
                                "models.Article 缺少 content_grade 映射，拒绝静默不落库")
                        art.content_grade = grade
        report = {"mode": "grade_only", "articles": len(rows), "changed": changed,
                  "distribution": dist, "applied": bool(args.apply)}
        out = Path(args.report) if args.report else (RECORDS / "fulltext_grade_only.json")
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return report

    from sqlalchemy import text
    from app.db import session_scope
    from app.registry import fulltext_backfill as fb

    started = datetime.now(timezone.utc)
    report: dict = {"db": str(db), "mode": "apply" if args.apply else "dry-run",
                    "started_at": started.isoformat(), "limit": args.limit,
                    "max_requests": min(int(args.max_requests), 120),
                    "min_interval_sec": args.min_interval}

    with session_scope() as s:
        grades = fb.backfill_content_grades(s)
        before = _counts(s)
        host_filter = [h.strip() for h in (args.hosts or "").split(",") if h.strip()]
        plan = fb.enqueue_missing(s, limit=args.limit, write=bool(args.apply),
                                  hosts=host_filter or None)
        q_before = fb.queue_stats(s)
    report["before"] = before
    report["grade_backfill"] = grades
    report["host_filter"] = host_filter
    report["plan"] = plan
    report["queue_after_enqueue"] = q_before

    if not args.apply:
        sample = plan.get("sample") or []
        hosts: dict[str, int] = {}
        for row in sample:
            u = row.get("url") or ""
            h = (u.split("//")[-1].split("/")[0] or "unknown").lower()
            hosts[h] = hosts.get(h, 0) + 1
        report["candidates"] = sample
        report["candidate_hosts"] = hosts
        report["would_spend"] = min(int(args.max_requests), 120, len(sample))
        report["finished_at"] = datetime.now(timezone.utc).isoformat()
        _write(report, args.report or str(RECORDS / "d4_repair_dryrun.json"))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return report

    # ---------------- apply ----------------
    from app.registry.fetch import default_client
    fetcher = RateLimitedFetcher(default_client(), min_interval_sec=args.min_interval,
                                 max_requests=min(int(args.max_requests), 120),
                                 script="d4_fulltext_repair")
    rounds: list[dict] = []
    attempted = succeeded = failed = improved_partial = 0
    reasons: dict[str, int] = {}
    try:
        while fetcher.requests < fetcher.max_requests:
            with session_scope() as s:
                due = fb.queue_stats(s)["due"]
            if due <= 0:
                break
            stats = fb.backfill_round(fetcher.text, min(10, fetcher.max_requests -
                                                        fetcher.requests),
                                      max_attempts=args.max_attempts,
                                      retry_delay_sec=2 * 3600)
            rounds.append(stats)
            attempted += stats["fetched"]
            succeeded += stats["filled"]
            improved_partial += stats["improved_partial"]
            failed += stats["failed"]
            for k, v in (stats.get("reasons") or {}).items():
                reasons[k] = reasons.get(k, 0) + int(v)
            if stats["fetched"] == 0:
                break
    except LedgerBudgetExceeded as exc:
        report["stopped"] = "BUDGET_EXCEEDED: %s" % exc
    except KeyboardInterrupt:
        report["stopped"] = "INTERRUPTED"

    with session_scope() as s:
        after = _counts(s)
        q_after = fb.queue_stats(s)
        versions = int(s.execute(text("SELECT COUNT(*) FROM article_content_versions")).scalar()
                       or 0)
        versions_new = int(s.execute(text(
            "SELECT COUNT(*) FROM article_content_versions WHERE created_at >= :t"),
            {"t": started.isoformat()}).scalar() or 0)
        touched = int(s.execute(text(
            "SELECT COUNT(DISTINCT article_id) FROM article_content_versions "
            "WHERE created_at >= :t"), {"t": started.isoformat()}).scalar() or 0)
        # ---- 受保护字段复核（在 Python 侧比较，避免 SQLite 字符串格式差异造成假报警）----
        drift = {"published_at_changed": 0, "provenance_missing": 0, "checked": 0}
        rows = s.execute(text(
            "SELECT v.article_id, v.published_at_snapshot, v.provenance_snapshot, "
            "a.published_at, a.source_metadata FROM article_content_versions v JOIN articles a "
            "ON a.article_id=v.article_id WHERE v.created_at >= :t"),
            {"t": started.isoformat()}).fetchall()
        import json as _json
        for _aid, snap, prov, pub, meta in rows:
            drift["checked"] += 1
            # 原始 SQL 拿到的 published_at 是字符串（没有 ORM DateTime 转换），两侧统一成秒级字符串
            pub_s = _as_iso(pub)
            snap_s = _as_iso(snap)
            if snap_s and pub_s and snap_s != pub_s:
                drift["published_at_changed"] += 1
            try:
                meta_d = _json.loads(meta) if isinstance(meta, str) else (meta or {})
                prov_d = _json.loads(prov) if isinstance(prov, str) else (prov or {})
            except Exception:  # noqa: BLE001
                continue
            for k, v in (prov_d or {}).items():
                if meta_d.get(k) != v:
                    drift["provenance_missing"] += 1
                    break
    report.update({"after": after, "queue_after": q_after, "rounds": rounds,
                   "attempted": attempted, "succeeded": succeeded,
                   "succeeded_partial": improved_partial, "failed": failed,
                   "failure_reasons": reasons, "versions_total": versions,
                   "versions_written": versions_new, "articles_versioned": touched,
                   "protected_field_drift": drift, "http": fetcher.summary(),
                   "finished_at": datetime.now(timezone.utc).isoformat(),
                   "success_rate": round((succeeded + improved_partial) / attempted, 3)
                   if attempted else 0.0,
                   "fulltext_rate": round(succeeded / attempted, 3) if attempted else 0.0})
    _write(report, args.report or str(RECORDS / "d4_repair_apply.json"))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def _write(report: dict, path: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
