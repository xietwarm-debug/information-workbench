"""
enable_batch.py —— v0.6.2 人工/批量启用入口（**唯一**允许打开 `enabled` 的脚本）。

这是 `research/v0.6.1/enable_batch.py` 的**副本 + 改造**（历史脚本一字未改）：
v0.6.1 的版本自己写 `row.enabled = True` / `row.status = "active"`，只校验了
`status == verified` —— 这正是审计 AUD-ADM-01 的"研究脚本当生产安全边界"缺口。
v0.6.2 起全部改走生产准入服务 `app.registry.admission`（与 API PATCH 同一套六项检查），
因此"脚本能启用"与"API 能启用"永远是同一个结论。

规则（写死，不允许为了凑数放宽）：
  * 只有 `admission.admit()` 通过（最近真实 probe + 可解析样本 + 质量 + 身份 + 访问 +
    弱信号安全门）的源才能被启用；
  * 启用 = `enabled=1` + 状态转 `active` + `next_run_at=now` + 准入回执（evidence）与
    `source_status_history` 留痕；
  * 被拒绝的源写复核队列（`ADMISSION_DENIED`），并打印结构化原因；
  * 默认动作是 `--reset`（全部关闭），任何启用都必须显式指定目标。

用法：
    $py research/v0.6.2/scripts/enable_batch.py --reset
    $py research/v0.6.2/scripts/enable_batch.py --batch core_tier1
    $py research/v0.6.2/scripts/enable_batch.py --ids src_a,src_b
    $py research/v0.6.2/scripts/enable_batch.py --status
    $py research/v0.6.2/scripts/enable_batch.py --ids src_a --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BACKEND = Path(os.environ.get("IW_REPRO_BACKEND") or (REPO / "backend"))
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

CATALOG = REPO / "research/v0.6.1/records/core_catalog.json"      # 只读历史清单
LOG = REPO / "research/v0.6.2/records/admission_log.jsonl"


def _load_catalog() -> dict:
    if not CATALOG.exists():
        return {"records": []}
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def _by_batch(batch: str) -> list[str]:
    return [r["source_id"] for r in _load_catalog().get("records", [])
            if r.get("admission") == batch]


def _append_log(entry: dict) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


# ============================================================ 核心（可被测试直接调用）
def enable_ids(ids, *, actor: str = "admission_cli", reason: str = "批量启用",
               dry_run: bool = False) -> dict:
    """
    按 `ids` 逐个走生产准入服务。返回
    `{"enabled": [...], "refused": [...], "decisions": {sid: 结论}}`。

    `dry_run=True` 只判定不落库（用于运维预演）。
    """
    from app.db import session_scope
    from app.registry import admission
    from app.registry.models import RegistrySource

    enabled: list[str] = []
    refused: list[str] = []
    decisions: dict[str, dict] = {}
    with session_scope() as s:
        for sid in ids:
            row = s.get(RegistrySource, sid)
            if row is None:
                decisions[sid] = {"ok": False, "code": "SOURCE_NOT_FOUND"}
                refused.append(sid)
                continue
            decision = admission.admit(s, sid, actor=actor, reason=reason,
                                       target_enabled=True)
            decisions[sid] = decision.as_dict()
            if not decision.ok:
                admission.enqueue_denial(s, decision)
                refused.append(sid)
                continue
            if dry_run:
                enabled.append(sid)              # 预演：只报"会启用"，不落库
                continue
            admission.apply_admission(s, row, decision, actor=actor, reason=reason)
            enabled.append(sid)
    return {"enabled": enabled, "refused": refused, "decisions": decisions,
            "dry_run": bool(dry_run)}


def reset_all(*, actor: str = "admission_cli") -> dict:
    """全部关闭（默认安全态）：关闭不需要任何证据，且立刻让调度器停止发新请求。"""
    from app.db import session_scope
    from app.registry import admission
    from app.registry.models import RegistrySource
    from sqlalchemy import select

    changed = 0
    with session_scope() as s:
        for row in s.execute(select(RegistrySource)
                             .where(RegistrySource.enabled.is_(True))).scalars().all():
            row.enabled = False
            row.next_run_at = None
            changed += 1
    admission.note_pause(None)                    # 全进程取消缓存
    return {"action": "reset_all_disabled", "changed": changed, "actor": actor}


def status_report() -> dict:
    from app.db import session_scope
    from app.registry.models import RegistrySource
    from sqlalchemy import select

    with session_scope() as s:
        rows = s.execute(select(RegistrySource)
                         .where(RegistrySource.soft_deleted.is_(False))).scalars().all()
    return {"total": len(rows),
            "enabled": sum(1 for r in rows if r.enabled),
            "active": sum(1 for r in rows if r.status == "active"),
            "by_status": {st: sum(1 for r in rows if r.status == st)
                          for st in sorted({r.status for r in rows})}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="全部关闭（默认安全态）")
    ap.add_argument("--batch", help="core_tier1 / core_tier2 …")
    ap.add_argument("--ids", help="逗号分隔的 source_id，仅用于定点复核")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="只判定不落库")
    ap.add_argument("--actor", default="admission_cli")
    args = ap.parse_args(argv)

    if args.status:
        print(json.dumps(status_report(), ensure_ascii=False, indent=2))
        return 0
    if args.reset:
        out = reset_all(actor=args.actor)
        _append_log(dict(out, at=datetime.utcnow().isoformat() + "Z"))
        print(json.dumps(out, ensure_ascii=False))
        return 0
    if args.batch:
        ids = _by_batch(args.batch)
    elif args.ids:
        ids = [x.strip() for x in args.ids.split(",") if x.strip()]
    else:
        print("必须指定 --reset / --batch / --ids / --status")
        return 2
    if not ids:
        print("没有匹配的来源（%s）" % (args.batch or "-"))
        return 1
    reason = "批次 %s" % args.batch if args.batch else "定点启用"
    out = enable_ids(ids, actor=args.actor, reason=reason, dry_run=args.dry_run)
    _append_log({"action": "enable", "ids": ids, "enabled": out["enabled"],
                 "refused": out["refused"], "actor": args.actor, "dry_run": out["dry_run"],
                 "at": datetime.utcnow().isoformat() + "Z"})
    print(json.dumps({"enabled": out["enabled"], "refused": out["refused"],
                      "codes": {k: v.get("code") for k, v in out["decisions"].items()}},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
