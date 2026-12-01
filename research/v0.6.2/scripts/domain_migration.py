#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
domain_migration.py —— UI-01 数据迁移：把"站点主机"从 `articles.primary_domain` 里拆出去

## 缺陷复现（v0.6.1 审计 UI-01）

`ingest_bridge` 把 `registrable_domain(url)` 直接赋给 `articles.primary_domain`，
于是领域菜单里出现 `www.gov.uk`(43) / `microsoft.com`(5) / `ourworldindata.org`(5) /
`carbonbrief.org`(4) —— 审计副本实测 **57 条**主机名被当成研究领域
（`evidence/ui-domain-recount.json`）。前端只能靠 `looksLikeHostname()` 把它们折叠成
「未分类」，数据本身依然是错的：领域筛选、领域活跃度、个人关注排序全部失真。

## 这个脚本做什么（三步，全部幂等）

1. **补主机列**：`articles.source_host` = `registrable_domain(host_of(url))`
   （列由 alembic `0014_v062_fulltext` 建立；若副本没跑过 alembic，这里用等价 DDL 兜底）。
   全量回填（不只是被污染的行）——"站点主机"是事实字段，每条材料都该有。
2. **搬走主机名**：被污染成主机形态的 `primary_domain` → 主机值写 `source_host`，
   `primary_domain` 重新映射成**受控研究领域**：
     来源受控分类 `registry_sources.domain_category`（文章 → 注册中心来源：`articles.ep_id`
     == `registry_sources.legacy_ep_id`）→ 分类码经 `domain_taxonomy` 翻译成 12 个领域之一；
     来源分类不承载领域语义（research/other）或缺失时 → 用现有内容推断
     （`quality.value.infer_domain`，置信度 ≥ 0.5）；
     仍判不出 → `UNKNOWN`（**绝不**回落成主机名，也不静默留空）。
3. **校验**：迁移后对 `primary_domain` 做受控词表断言（`assert_legal_domains`），
   并把迁移前后分布写进 `research/v0.6.2/records/domain_migration.json`（含逐行映射与原始值，
   这就是回滚依据）。

## 用法

    python research/v0.6.2/scripts/domain_migration.py --dry-run      # 只算不写（默认）
    python research/v0.6.2/scripts/domain_migration.py --apply
    python research/v0.6.2/scripts/domain_migration.py --rollback --apply

`scripts/migrate_v062.py --steps domain` 会以插件方式调用同一份实现
（`run_migration(...)` / `rollback(...)`），两者口径完全一致。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent                  # research/v0.6.2/scripts
REPO = HERE.parents[2]                                  # <repo>
BACKEND = REPO / "backend"
RECORD = REPO / "research" / "v0.6.2" / "records" / "domain_migration.json"
STEP = "domain"
STEP_VERSION = "1"


def _bootstrap(db_path: str | None = None) -> str:
    if db_path:
        os.environ["IW_DB_PATH"] = str(Path(db_path).resolve())
    os.environ.setdefault("IW_SCHEDULER", "false")
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))
    return str(Path(os.environ.get(
        "IW_DB_PATH", str(REPO / "data" / "runtime" / "workbench.db"))).resolve())


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------- schema 兜底
def ensure_source_host(session) -> list[str]:
    """幂等补齐 `articles.source_host`（等价于 alembic 0014 的那两行 DDL）。"""
    from sqlalchemy import inspect, text
    insp = inspect(session.connection())
    cols = {c["name"] for c in insp.get_columns("articles")}
    done: list[str] = []
    if "source_host" not in cols:
        session.execute(text("ALTER TABLE articles ADD COLUMN source_host VARCHAR(160)"))
        done.append("add column articles.source_host")
    idx = {i["name"] for i in insp.get_indexes("articles")}
    if "ix_articles_source_host" not in idx:
        session.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_articles_source_host ON articles (source_host)"))
        done.append("add index ix_articles_source_host")
    return done


# --------------------------------------------------------------------- 判定
def _source_category(session, ep_id: str | None, ch_id: str | None,
                     host: str | None) -> tuple[str | None, str | None]:
    """文章 → 注册中心来源的 `domain_category`（先按 legacy_ep_id，再按通道，最后按主机）。"""
    from sqlalchemy import select
    from app.registry.models import RegistrySource

    if ep_id:
        row = session.execute(select(RegistrySource).where(
            RegistrySource.legacy_ep_id == ep_id)).scalars().first()
        if row is not None:
            return row.domain_category, row.source_id
    if ch_id:
        row = session.get(RegistrySource, ch_id)
        if row is not None:
            return row.domain_category, row.source_id
    if host:
        for row in session.execute(select(RegistrySource).limit(2000)).scalars():
            from app.registry.identity import host_of, registrable_domain
            if registrable_domain(host_of(row.endpoint or "")) == host:
                return row.domain_category, row.source_id
    return None, None


def _infer(title: str, body: str, publisher_domain: str | None) -> tuple[str | None, float]:
    """内容推断（复用 `quality.value.infer_domain`，不另写一套）。"""
    try:
        from app.quality import value as value_mod
        dom, _sec, method, conf, _tags = value_mod.infer_domain(
            title or "", body or "", publisher_domain=publisher_domain,
            channel_domain=publisher_domain)
        if method == "content":
            return dom, float(conf or 0.0)
    except Exception:  # noqa: BLE001 - 推断失败只影响"依据"，不影响迁移可执行性
        pass
    return None, 0.0


# --------------------------------------------------------------------- 主流程
def run_migration(*, apply: bool = True, actor: str = "deploy", commit: bool | None = None,
                  db_path: str | None = None, record_path: Path | None = None,
                  limit: int | None = None) -> dict:
    """执行 UI-01 数据迁移；返回可审计报告（同时写入 records/domain_migration.json）。

    `commit=None`（默认）表示"apply 就提交、dry-run 就回滚"——本函数自带独立 Session，
    因此它自己负责事务边界（`scripts/migrate_v062.py` 只读它的返回值写台账）。
    """
    db = _bootstrap(db_path)
    return _run_impl(apply=apply, actor=actor, commit=(apply if commit is None else commit),
                     db=db, record_path=record_path or RECORD, limit=limit)


def _run_impl(*, apply: bool, actor: str, commit: bool, db: str,
              record_path: Path, limit: int | None = None) -> dict:
    from sqlalchemy import select, text
    from app.db import SessionLocal
    from app.models import Article
    from app.registry import domain_taxonomy as T
    from app.registry.identity import host_of, registrable_domain

    t0 = time.monotonic()
    session = SessionLocal()
    report: dict = {"generated_at": _now(), "step": STEP, "step_version": STEP_VERSION,
                    "mode": "apply" if apply else "dry-run", "actor": actor, "db": db,
                    "schema_fallback": [], "policy": {
                        "host_field": "articles.source_host",
                        "domain_field": "articles.primary_domain",
                        "vocabulary": sorted(T.LEGAL_DOMAINS),
                        "precedence": "来源受控分类 → 内容推断(conf>=0.5) → UNKNOWN",
                    }}
    try:
        report["schema_fallback"] = ensure_source_host(session) if apply else []
        session.flush()

        # ---- 分布快照（before）
        def _dist() -> dict:
            rows = session.execute(text(
                "SELECT COALESCE(primary_domain,'(NULL)') d, COUNT(*) c FROM articles"
                " GROUP BY 1 ORDER BY c DESC")).all()
            return {r[0]: int(r[1]) for r in rows}

        report["distribution_before"] = _dist()
        report["articles_total"] = int(session.execute(
            text("SELECT COUNT(*) FROM articles")).scalar_one())

        # ---- 1) 全量回填 source_host
        host_backfill = 0
        missing_host = 0
        arts = session.execute(select(Article).order_by(Article.article_id)).scalars().all()
        for a in arts:
            url = a.canonical_url or a.original_url or ""
            host = registrable_domain(host_of(url)) if url else ""
            if not host:
                missing_host += 1
                continue
            if (a.source_host or "") == host:
                continue
            if apply:
                a.source_host = host
            host_backfill += 1
        report["source_host_backfilled"] = host_backfill
        report["source_host_unavailable"] = missing_host
        session.flush()

        # ---- 2) 被污染的 primary_domain：主机名搬走 + 领域重新映射
        moved: list[dict] = []
        basis_counter: Counter = Counter()
        for a in arts:
            cur = (a.primary_domain or "").strip()
            if not cur or T.is_legal_article_domain(cur):
                continue
            host = a.source_host or registrable_domain(host_of(
                a.canonical_url or a.original_url or "")) or T.host_candidate(cur)
            cat, src_id = _source_category(session, a.ep_id, a.ch_id, host)
            if cur in T.REGISTRY_CATEGORIES:
                cat = cur
            elif not T.looks_like_hostname(cur):
                cat = None
            inferred, conf = (None, 0.0)
            if T.looks_like_hostname(cur) and T.domain_for_category(cat) == T.UNKNOWN:
                inferred, conf = _infer(a.original_title or "", a.clean_content or "",
                                        host)
            dom, basis = T.resolve_migrated_domain(cat, inferred, confidence=conf)
            T.assert_legal_domain(dom, where="articles.primary_domain")
            basis_counter[basis] += 1
            moved.append({"article_id": a.article_id,
                          "old_primary_domain": cur,
                          "new_primary_domain": dom,
                          "source_host": host,
                          "domain_category": cat,
                          "source_id": src_id,
                          "basis": basis,
                          "inferred_confidence": round(conf, 2),
                          "old_domain_method": a.domain_method})
            if apply:
                a.primary_domain = dom
                a.source_host = host
                a.domain_method = "inherited" if basis == "source_category" else (
                    "content" if basis == "content_inference" else "unknown")
                meta = dict(a.source_metadata or {})
                meta["domain_migration"] = {
                    "step": STEP, "version": STEP_VERSION, "at": _now(),
                    "old_primary_domain": cur, "basis": basis,
                    "domain_category": cat, "source_id": src_id}
                a.source_metadata = meta
        session.flush()

        report["rows_changed"] = len(moved)
        report["host_form_rows"] = len(moved)
        report["basis"] = dict(basis_counter)
        report["moved"] = moved[:2000]
        report["host_values"] = sorted({m["old_primary_domain"] for m in moved})

        # ---- 3) 校验：迁移后 primary_domain 必须全部落在受控词表内
        if apply:
            report["distribution_after"] = _dist()
        else:
            # dry-run：库没动，按"将被改写的行"推算迁移后分布（数字是真的，写库是假的）
            projected = Counter()
            for a in arts:
                projected[(a.primary_domain or "(NULL)")] += 1
            for m in moved:
                projected[m["old_primary_domain"]] -= 1
                projected[m["new_primary_domain"]] += 1
            report["distribution_after"] = {k: v for k, v in
                                            projected.most_common() if v > 0}
        values = [r[0] for r in session.execute(text(
            "SELECT DISTINCT primary_domain FROM articles")).all()]
        if not apply:
            # dry-run：用"迁移后的推算取值集合"做同样的校验（不写库也要证明会合法）
            replaced = {m["old_primary_domain"]: m["new_primary_domain"] for m in moved}
            values = sorted({replaced.get(v, v) for v in values},
                           key=lambda x: (x is None, str(x)))
        # NULL 不算"污染"：NULL 的语义是"还没判定（pending）"，UNKNOWN 是"判定过但归不了类"。
        illegal = [v for v in values if v is not None and not T.is_legal_article_domain(v)]
        report["validation"] = {"distinct_values": len(values),
                                "legal": len(values) - len(illegal),
                                "null_pending": sum(1 for v in values if v is None),
                                "illegal": illegal}
        if illegal:
            raise SystemExit("[ABORT] 迁移后仍有非法领域值（拒绝提交）：%s" % illegal[:10])

        report["elapsed_s"] = round(time.monotonic() - t0, 2)
        report["rollback"] = ("python research/v0.6.2/scripts/domain_migration.py "
                              "--rollback --apply")
        if apply:
            session.flush()
            # 记录文件是**回滚依据**：只有真的改了行才覆盖主记录。
            # 重复执行（0 改动）时只覆盖一条固定的 noop 记录（不按时间戳堆文件），
            # 绝不把上一次的逐行映射冲掉。
            target = record_path
            if not moved and Path(record_path).exists():
                target = Path(record_path).with_name("%s_noop.json" % Path(record_path).stem)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                              encoding="utf-8")
            report["record_path"] = str(target)
        if commit:
            session.commit()
        return report
    finally:
        session.close()


def rollback(*, apply: bool = True, actor: str = "deploy", commit: bool = False,
             db_path: str | None = None, record_path: Path | None = None) -> dict:
    """按迁移记录把 `primary_domain` 还原成迁移前的值（幂等：只还原当前仍是迁移结果的行）。"""
    db = _bootstrap(db_path)
    rec_path = record_path or RECORD
    if not Path(rec_path).exists():
        raise SystemExit("[ABORT] 缺少迁移记录 %s，无法回滚（可从备份库恢复）" % rec_path)
    rec = json.loads(Path(rec_path).read_text(encoding="utf-8"))
    from app.db import SessionLocal
    from app.models import Article

    session = SessionLocal()
    out = {"step": STEP, "rollback": True, "db": db, "record": str(rec_path),
           "reverted": 0, "skipped": 0, "conflicts": []}
    try:
        for item in rec.get("moved") or []:
            a = session.get(Article, item["article_id"])
            if a is None:
                out["skipped"] += 1
                continue
            if (a.primary_domain or "") != item["new_primary_domain"]:
                out["conflicts"].append(item["article_id"])   # 之后又被改过，不动
                continue
            a.primary_domain = item["old_primary_domain"]
            a.domain_method = item.get("old_domain_method")
            if apply:
                out["reverted"] += 1
        if commit or apply:
            session.commit()
        return out
    finally:
        session.close()


# --------------------------------------------------------------------- CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="UI-01 领域污染数据迁移（幂等/dry-run/可回滚）")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true", help="只算不写（默认）")
    g.add_argument("--apply", action="store_true", help="真正写库")
    ap.add_argument("--rollback", action="store_true",
                    help="按记录文件还原 primary_domain（与 --dry-run/--apply 组合使用）")
    ap.add_argument("--db", default=None, help="sqlite 路径（默认 IW_DB_PATH）")
    ap.add_argument("--actor", default="deploy")
    ap.add_argument("--record", default=str(RECORD))
    args = ap.parse_args(argv)

    if args.rollback:
        out = rollback(apply=bool(args.apply), actor=args.actor, db_path=args.db,
                       record_path=Path(args.record))
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    rep = run_migration(apply=bool(args.apply), actor=args.actor, commit=bool(args.apply),
                        db_path=args.db, record_path=Path(args.record))
    print("\n== domain_migration %s ==" % ("APPLY" if args.apply else "DRY-RUN"))
    print("库            : %s" % rep["db"])
    print("文章数        : %d" % rep["articles_total"])
    print("回填 source_host: %d 条（无 URL 不可判定 %d 条）"
          % (rep["source_host_backfilled"], rep["source_host_unavailable"]))
    print("主机形态领域  : %d 条 → %s" % (rep["host_form_rows"], rep["basis"]))
    print("主机取值      : %s" % rep["host_values"])
    print("迁移前后分布  :")
    print("  before: %s" % json.dumps(rep["distribution_before"], ensure_ascii=False))
    print("  after : %s" % json.dumps(rep["distribution_after"], ensure_ascii=False))
    print("受控词表校验  : %s 个取值，非法 %s"
          % (rep["validation"]["distinct_values"], rep["validation"]["illegal"] or "无"))
    if args.apply:
        print("记录          : %s" % rep.get("record_path"))
    else:
        print("\n[DRY-RUN] 未写库；加 --apply 执行。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
