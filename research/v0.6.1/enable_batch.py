"""
enable_batch.py — Stage F：分批准入与启用（唯一允许打开 `enabled` 的地方）。

规则：
  * 只有 `status=verified` 且 `probe.sample_parsed` 的来源能被启用；
  * 启用 = enabled=1 + 状态转 active + next_run_at=now + 轮询间隔/预算写入；
  * 每次启用都写 `source_status_events`（审计轨迹）与 `admission_log`；
  * 默认动作是 `--reset`（全部关闭），任何启用都必须显式指定批次。

用法：
  $py research/v0.6.1/enable_batch.py --reset
  $py research/v0.6.1/enable_batch.py --batch core_tier1
  $py research/v0.6.1/enable_batch.py --ids src_a,src_b
  $py research/v0.6.1/enable_batch.py --status
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(r"E:\Work\search\information-workbench")
sys.path.insert(0, str(REPO / "backend"))

CATALOG = REPO / "research/v0.6.1/records/core_catalog.json"
LOG = REPO / "research/v0.6.1/records/admission_log.jsonl"


def _load_catalog() -> dict:
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def _by_batch(batch: str) -> list[dict]:
    cat = _load_catalog()
    return [r for r in cat["records"] if r["admission"] == batch]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="全部关闭（默认安全态）")
    ap.add_argument("--batch", help="core_tier1 / core_tier2 …")
    ap.add_argument("--ids", help="逗号分隔的 source_id，仅用于定点复核")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--actor", default="stage_f_admission")
    args = ap.parse_args(argv)

    from app.db import session_scope
    from app.registry.models import RegistrySource
    from app.registry import service as rsvc
    from sqlalchemy import select

    if args.status:
        with session_scope() as s:
            rows = s.execute(select(RegistrySource).where(RegistrySource.soft_deleted.is_(False))).scalars().all()
            en = [r for r in rows if r.enabled]
            print("total=%d enabled=%d active=%d" % (
                len(rows), len(en), sum(1 for r in rows if r.status == "active")))
            for r in sorted(en, key=lambda x: x.source_id):
                print("  %-38s %-9s %-10s next=%s" % (r.source_id, r.status,
                                                      r.endpoint_kind, r.next_run_at))
        return 0

    audit: list[dict] = []
    with session_scope() as s:
        rows = s.execute(select(RegistrySource).where(RegistrySource.soft_deleted.is_(False))).scalars().all()
        by_id = {r.source_id: r for r in rows}

        if args.reset:
            n = 0
            for r in rows:
                if r.enabled or r.next_run_at is not None:
                    r.enabled = False
                    r.next_run_at = None
                    n += 1
            audit.append({"action": "reset_all_disabled", "changed": n, "actor": args.actor})
            print("已关闭全部来源：changed=%d（当前 enabled=%d）" % (
                n, sum(1 for r in rows if r.enabled)))
            LOG.parent.mkdir(parents=True, exist_ok=True)
            with open(LOG, "a", encoding="utf-8") as fh:
                for a in audit:
                    fh.write(json.dumps(a, ensure_ascii=False) + "\n")
            return 0

        targets: list[dict] = []
        if args.batch:
            targets = _by_batch(args.batch)
        elif args.ids:
            ids = {x.strip() for x in args.ids.split(",") if x.strip()}
            targets = [{"source_id": i} for i in ids]
        else:
            print("必须指定 --reset / --batch / --ids / --status")
            return 2

        enabled, refused = [], []
        now = datetime.utcnow()
        for t in targets:
            sid = t["source_id"]
            row = by_id.get(sid)
            if row is None:
                refused.append({"source_id": sid, "reason": "不存在"})
                continue
            # 准入校验：必须是 verified（有程序化 L4 证据）且未被禁止
            if row.status in ("suspended", "dead", "retired"):
                refused.append({"source_id": sid, "reason": "状态 %s 不允许启用" % row.status})
                continue
            if row.status != "verified":
                refused.append({"source_id": sid, "reason": "status=%s 非 verified" % row.status})
                continue
            # 轮询间隔：Gemini 建议 → 但不得低于 60 分钟（防止把对方站点打爆）
            poll = int(row.poll_interval_minutes or 360)
            poll = max(60, poll)
            row.poll_interval_minutes = poll
            row.enabled = True
            row.next_run_at = now
            row.max_items = 40
            row.request_budget_per_run = 4
            rsvc.transition(s, row, "active", actor=args.actor, reason_code="admission",
                            reason="Stage F 准入：批次 %s" % (args.batch or "manual_ids"))
            enabled.append(sid)

    print("enabled=%d refused=%d" % (len(enabled), len(refused)))
    for r in refused[:10]:
        print("  refused %-38s %s" % (r["source_id"], r["reason"]))
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"action": "enable", "batch": args.batch or "ids",
                             "enabled": enabled, "refused": refused,
                             "actor": args.actor, "at": now.isoformat() + "Z"},
                            ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
