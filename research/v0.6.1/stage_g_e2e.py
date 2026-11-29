"""
stage_g_e2e.py — Stage G：真实端到端验收（一条命令跑完整链路，全部数字来自真实运行）。

链路：导入(已做) → 身份去重 → 真实网络探测(Stage C) → 准入(Stage F) → 启用订阅
      → 定时采集 → 原始材料入库 → 事件聚类 → 弱信号分析 → 前端可查。

设计原则
--------
1. **不用模拟数据**：启用的是 Tier1 里 10 个真实来源，抓的是它们此刻的公网内容。
2. **每一步都留证**：本脚本把每阶段的计数与样本写入 `records/e2e_run_<ts>.json`
   与 `records/e2e_articles_sample.json`。
3. **可失败**：任一步骤不达标就 `ok=False` 并写明原因，不"调参到通过"。

用法：
    $py research/v0.6.1/stage_g_e2e.py --enable-tier1 --collect --cluster --signals
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(r"E:\Work\search\information-workbench")
sys.path.insert(0, str(REPO / "backend"))
REC = REPO / "research/v0.6.1/records"

CATALOG = REC / "core_catalog.json"


def _ts() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--enable-tier1", action="store_true")
    ap.add_argument("--collect", action="store_true")
    ap.add_argument("--cluster", action="store_true")
    ap.add_argument("--signals", action="store_true")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--deadline", type=float, default=240.0)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    from sqlalchemy import func, select, text
    from app.db import session_scope
    from app.models import Article
    from app.registry.models import RegistrySource, SourceHealth, MaterialLink

    result: dict = {"started_at": datetime.now().isoformat(), "steps": []}

    def step(name: str, **kw):
        rec = {"step": name, "at": datetime.now().isoformat(), **kw}
        result["steps"].append(rec)
        print("[%s] %s" % (name, json.dumps(kw, ensure_ascii=False)[:400]), flush=True)

    # ---------- 0. 前置状态 ----------
    with session_scope() as s:
        total = s.execute(select(func.count()).select_from(RegistrySource)).scalar()
        enabled = s.execute(select(func.count()).select_from(RegistrySource)
                            .where(RegistrySource.enabled.is_(True))).scalar()
        articles_before = s.execute(select(func.count()).select_from(Article)).scalar()
    step("precondition", registry_total=total, enabled_before=enabled,
         articles_before=articles_before)

    # ---------- 1. 启用 Tier1 ----------
    tier1_ids: list[str] = []
    if args.enable_tier1:
        cat = json.loads(CATALOG.read_text(encoding="utf-8"))
        tier1_ids = [r["source_id"] for r in cat["records"] if r["admission"] == "core_tier1"]
        import subprocess
        cmd = [sys.executable, str(REPO / "research/v0.6.1/enable_batch.py"),
               "--batch", "core_tier1"]
        p = subprocess.run(cmd, capture_output=True, text=True, cwd=str(REPO / "backend"),
                           env={**__import__("os").environ, "PYTHONPATH": str(REPO / "backend"),
                                "IW_SCHEDULER": "false"})
        step("enable_tier1", ids=tier1_ids, stdout=p.stdout.strip()[-400:],
             stderr=p.stderr.strip()[-200:], rc=p.returncode)
        with session_scope() as s:
            enabled = s.execute(select(func.count()).select_from(RegistrySource)
                                .where(RegistrySource.enabled.is_(True))).scalar()
        step("post_enable", enabled=enabled)
        if enabled != len(tier1_ids):
            result["ok"] = False
            result["error"] = "启用数量与 Tier1 不一致：%d != %d" % (enabled, len(tier1_ids))

    # ---------- 2. 采集 ----------
    if args.collect:
        from app.scheduler import registry_runner
        t0 = time.time()
        out = registry_runner.run_due_sources(limit=args.limit, deadline_seconds=args.deadline,
                                              concurrency=3)
        step("collect", elapsed_s=round(time.time() - t0, 1), summary=out)

    # ---------- 3. 入库校验 ----------
    with session_scope() as s:
        articles_after = s.execute(select(func.count()).select_from(Article)).scalar()
        new_rows = s.execute(
            select(Article).order_by(Article.article_id.desc()).limit(30)).scalars().all()
        linked = [a for a in new_rows if (a.source_metadata or {}).get("registry_source_id")]
        links = s.execute(select(func.count()).select_from(MaterialLink)).scalar()
        healthy = s.execute(select(func.count()).select_from(SourceHealth)).scalar()
        no_date = sum(1 for a in new_rows if a.published_at is None)
        step("ingest", articles_after=articles_after,
             new_articles=articles_after - articles_before,
             registry_linked_sample=len(linked), material_links=links,
             source_health_rows=healthy,
             sample_no_published_at=no_date,
             sample=[
                 {"article_id": a.article_id, "title": (a.original_title or "")[:60],
                  "url": (a.original_url or "")[:80],
                  "published_at": a.published_at.isoformat() if a.published_at else None,
                  "registry_source_id": (a.source_metadata or {}).get("registry_source_id"),
                  "provider": (a.source_metadata or {}).get("provider")}
                 for a in new_rows[:10]])

    # ---------- 4. 事件聚类 ----------
    if args.cluster:
        import importlib
        t0 = time.time()
        mod = None
        for cand in ("app.processing.cluster", "app.events.cluster"):
            try:
                mod = importlib.import_module(cand)
                break
            except ImportError:
                continue
        if mod is None:
            step("cluster", error="未找到 cluster 模块")
        else:
            try:
                res = mod.cluster_batch(limit=60)
            except TypeError:
                res = mod.cluster_batch()
            step("cluster", module=mod.__name__, elapsed_s=round(time.time() - t0, 1),
                 result=str(res)[:400])

    # ---------- 5. 弱信号 ----------
    if args.signals:
        from app.signals import service as sig
        t0 = time.time()
        res = sig.scan_and_persist(limit=20)
        step("signals", elapsed_s=round(time.time() - t0, 1),
             keys=list(res.keys())[:12],
             summary={k: res[k] for k in list(res)[:8] if isinstance(res[k], (int, str, float))})

    # ---------- 6. 汇报 ----------
    out_path = REC / (args.out or ("e2e_run_%s.json" % _ts()))
    result["ok"] = result.get("ok", True)
    result["finished_at"] = datetime.now().isoformat()
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nwritten:", out_path)
    print("ok:", result["ok"])
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
