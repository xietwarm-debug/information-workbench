#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
fix_cma_mhra_publisher.py —— v0.6.1 审计 P0-3 数据修正（CMA 的 40 条材料归属）

## 修什么（问题陈述）

`ingest_bridge._resolve_publisher()` 在 v0.6 里只要"同域名只命中 1 行"就复用该 publisher：
UK CMA 与 UK MHRA 的入口都在 `www.gov.uk`（`https://www.gov.uk/cma-cases.atom` /
`https://www.gov.uk/drug-safety-update.atom`），MHRA 先入库造了 `pub_id=rgpy5ymwkdmfkypv`，
CMA 随后**直接复用了它** —— 于是 80 条材料的 `articles.pub_id` 全是 MHRA，其中 40 条
其实来自竞争与市场管理局。v0.5 按 publisher 计独立信源时会**少算一家**。

代码修法见 `backend/app/registry/ingest_bridge.py::_resolve_publisher`（域名命中 ×
机构名相似 + 平台域禁止复用）。本脚本负责**已落库数据的回填**：

  1. 为 CMA 建/复用正确的 publisher 行（ID 由 `publisher_skeleton_id()` 确定性派生，
     与"修好代码后再采一次"完全一致 → 可复算）；
  2. 把 CMA 那条 channel（`url …/cma-cases.atom`）与它的 endpoint 挂到新 publisher 下
     （channel 本身没错，错的是它的 `pub_id/pub_name`）；
  3. 把**确实属于 CMA** 的材料的 `pub_id` 改到新 publisher（`ch_id/ep_id` 不变：
     它们本来就指向 CMA 的那个通道/入口）；
  4. 同步 `registry_sources` 的 `legacy_pub_id / legacy_ch_id`，让下次采集走早返回分支；
  5. 重算 MHRA/CMA 两行的 `n_channels / n_endpoints` 计数。

## 只改"确实属于 CMA"的行

判定依据（写死在 SQL 里，不猜）：
`json_extract(articles.source_metadata, '$.registry_source_id') = 'src_zk6mtbgkivwdxi24'`
—— `src_zk6mtbgkivwdxi24` 是 CMA 在 `registry_sources` 里的登记 ID（display_name
"英国竞争与市场管理局案件库 (UK CMA Cases)"，endpoint `https://www.gov.uk/cma-cases.atom`）。
`source_metadata.registry_source_id` 由 `provenance_shell()` 在入库时写入，是**逐条材料**
可查证的溯源字段，比"按 URL 猜"可靠。

## 用法

    cd backend
    PYTHONPATH=. ../.venv/Scripts/python.exe ../research/v0.6.1/fixes/fix_cma_mhra_publisher.py --dry-run
    PYTHONPATH=. ../.venv/Scripts/python.exe ../research/v0.6.1/fixes/fix_cma_mhra_publisher.py --apply

幂等：第二次跑时 `moved_articles = 0`（材料已在新 publisher 下），不新建行、不改计数。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
BACKEND = REPO / "backend"
for p in (str(BACKEND),):
    if p not in sys.path:
        sys.path.insert(0, p)

DB_PATH = REPO / "data" / "runtime" / "workbench.db"
BACKUP_DIR = REPO / "data" / "runtime" / "backups"
OUT_RECORD = REPO / "research" / "v0.6.1" / "records" / "cma_mhra_publisher_after_fix.json"
FIX_TAG = "v0.6.1/P0-3/fix_cma_mhra_publisher"

CMA_SOURCE_ID = "src_zk6mtbgkivwdxi24"       # 竞争与市场管理局（材料被记成 MHRA 的那 40 条）
MHRA_SOURCE_ID = "src_ynmnhfs2ss2qfyo3"      # MHRA（先入库、占了 www.gov.uk 的那一行）
WRONG_PUB_ID = "rgpy5ymwkdmfkypv"            # v0.6 里 CMA 与 MHRA 共用的 pub_id（名字是 MHRA）


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def backup_db(db_path: Path) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dest = BACKUP_DIR / ("workbench_pre_cmafix_%s.db" % datetime.now().strftime("%Y%m%d_%H%M%S"))
    src = sqlite3.connect(str(db_path))
    try:
        dst = sqlite3.connect(str(dest))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return dest


def counts(session) -> dict:
    """before/after 计数（全部来自库内实际查询，不估算）。"""
    from sqlalchemy import text
    q = """
      SELECT COALESCE(json_extract(source_metadata,'$.registry_source_id'),'<none>') rs,
             pub_id, COUNT(*) n
        FROM articles
       WHERE json_extract(source_metadata,'$.registry_source_id') IN (:cma, :mhra)
       GROUP BY 1,2 ORDER BY 1,3 DESC
    """
    rows = session.execute(text(q), {"cma": CMA_SOURCE_ID, "mhra": MHRA_SOURCE_ID}).all()
    per_source: dict[str, dict[str, int]] = {CMA_SOURCE_ID: {}, MHRA_SOURCE_ID: {}}
    for rs, pub_id, n in rows:
        per_source.setdefault(rs, {})[pub_id] = int(n)
    wrong = int(session.execute(text(
        "SELECT COUNT(*) FROM articles WHERE pub_id = :p AND json_extract("
        "source_metadata,'$.registry_source_id') = :cma"), {"p": WRONG_PUB_ID,
                                                            "cma": CMA_SOURCE_ID}).scalar() or 0)
    return {
        "articles_by_source_and_pub": per_source,
        "cma_articles_under_wrong_pub": wrong,
        "publisher_rows_total": int(session.execute(text("SELECT COUNT(*) FROM publisher")).scalar() or 0),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="P0-3: CMA 材料归属回填")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--apply", action="store_true")
    ap.add_argument("--db", default=str(DB_PATH))
    ap.add_argument("--no-backup", action="store_true")
    ap.add_argument("--no-records", action="store_true")
    args = ap.parse_args(argv)
    apply_changes = bool(args.apply)

    from sqlalchemy import select, text
    from app.db import SessionLocal
    from app.models import Article, Channel, Endpoint, Publisher
    from app.registry import identity
    from app.registry import ingest_bridge as ib
    from app.registry.models import RegistrySource

    if apply_changes and not args.no_backup:
        print("[backup] %s" % backup_db(Path(args.db)))

    report = {"generated_at": _now(), "mode": "apply" if apply_changes else "dry-run",
              "fix": FIX_TAG, "cma_source_id": CMA_SOURCE_ID,
              "mhra_source_id": MHRA_SOURCE_ID, "wrong_pub_id": WRONG_PUB_ID}

    session = SessionLocal()
    try:
        report["before"] = counts(session)
        src = session.get(RegistrySource, CMA_SOURCE_ID)
        if src is None:
            print("!! 找不到 %s，终止（库可能不是 v0.6.1 生产库）" % CMA_SOURCE_ID)
            return 2
        domain = identity.registrable_domain(identity.host_of(src.endpoint or ""))
        name = (src.publisher_name or "").strip() or "Competition and Markets Authority (CMA)"
        new_pub_id = ib.publisher_skeleton_id(domain, name)
        report.update({"domain": domain, "publisher_name": name, "new_pub_id": new_pub_id,
                       "old_pub_id": src.legacy_pub_id, "old_ch_id": src.legacy_ch_id,
                       "old_ep_id": src.legacy_ep_id})

        # ---- 1. CMA 的 publisher 行
        pub = session.get(Publisher, new_pub_id)
        created_pub = False
        if pub is None:
            # 若库里已有一行"同名机构、非本平台域"的 publisher，按 p0-3 的 name 复用规则接管
            existing = [p for p in session.execute(select(Publisher)).scalars()
                        if ib.names_match(p.name, name)]
            if len(existing) == 1:
                pub = existing[0]
                report["reused_existing_publisher"] = pub.pub_id
            else:
                pub = ib.create_publisher_row(
                    session, pub_id=new_pub_id, name=name, domain=domain,
                    country=(src.country or None),
                    lang=(src.languages[0] if isinstance(src.languages, list) and src.languages else None),
                    registry_source_id=src.source_id, endpoint=src.endpoint)
                created_pub = True
        # 平台域名写回 publisher.domain 会留下"下一条同域源又按域名命中"的隐患，
        # 平台域不该出现在 publisher.domain（它是复用键的输入）→ 保持 NULL，机构名才是键。
        if ib.is_platform_host(pub.domain or ""):
            pub.domain = None
        pub.name = name if not pub.name or ib.names_match(pub.name, name) else pub.name
        report["publisher_created"] = created_pub

        # ---- 2. channel / endpoint 改挂
        ch = session.get(Channel, src.legacy_ch_id) if src.legacy_ch_id else None
        if ch is None:
            ch = session.execute(select(Channel).where(Channel.url == src.endpoint)).scalars().first()
        ep = session.get(Endpoint, src.legacy_ep_id) if src.legacy_ep_id else None
        if ch is not None:
            report["channel_repointed"] = (ch.pub_id != pub.pub_id)
            ch.pub_id = pub.pub_id
            ch.pub_name = pub.name
            if ib.is_platform_host(ch.domain or ""):
                ch.domain = None
        if ep is not None:
            report["endpoint_repointed"] = (ep.pub_id != pub.pub_id or ep.ch_id != (ch.ch_id if ch else None))
            ep.pub_id = pub.pub_id
            ep.pub_name = pub.name
            if ch is not None:
                ep.ch_id = ch.ch_id
                ep.channel_name = ch.channel_name
            if ib.is_platform_host(ep.domain or ""):
                ep.domain = None
        session.flush()

        # ---- 3. 材料回填（只动 registry_source_id = CMA 的行）
        moved = session.execute(text(
            "UPDATE articles SET pub_id = :new "
            "WHERE json_extract(source_metadata,'$.registry_source_id') = :cma "
            "AND pub_id <> :new"), {"new": pub.pub_id, "cma": CMA_SOURCE_ID}).rowcount
        report["moved_articles"] = int(moved or 0)
        guarded = session.execute(text(
            "SELECT COUNT(*) FROM articles WHERE pub_id = :new AND COALESCE("
            "json_extract(source_metadata,'$.registry_source_id'),'') <> :cma"),
            {"new": pub.pub_id, "cma": CMA_SOURCE_ID}).scalar()
        report["publisher_articles_from_other_sources"] = int(guarded or 0)

        # ---- 4. registry_sources 三件套同步
        src.legacy_pub_id = pub.pub_id
        src.legacy_ch_id = ch.ch_id if ch is not None else src.legacy_ch_id
        src.legacy_ep_id = ep.ep_id if ep is not None else src.legacy_ep_id
        session.flush()

        # ---- 5. 重算计数（按实际挂载行数，不用 +-1）
        for p in session.execute(select(Publisher).where(Publisher.pub_id.in_(
                [pub.pub_id, WRONG_PUB_ID]))).scalars():
            p.n_channels = int(session.execute(text(
                "SELECT COUNT(*) FROM channel WHERE pub_id = :p"), {"p": p.pub_id}).scalar() or 0)
            p.n_endpoints = int(session.execute(text(
                "SELECT COUNT(*) FROM endpoint WHERE pub_id = :p"), {"p": p.pub_id}).scalar() or 0)
        session.flush()

        report["after"] = counts(session)
        report["publisher_row"] = {"pub_id": pub.pub_id, "name": pub.name,
                                  "domain": pub.domain, "source": pub.source,
                                  "status": pub.publisher_status,
                                  "n_channels": pub.n_channels, "n_endpoints": pub.n_endpoints}
        report["mhra_publisher_now"] = dict(
            session.execute(text("SELECT pub_id,name,n_channels,n_endpoints FROM publisher "
                                 "WHERE pub_id = :p"), {"p": WRONG_PUB_ID}).mappings().first() or {})
        if apply_changes:
            session.commit()
        else:
            session.rollback()
    finally:
        session.close()

    print("\n=== before ===")
    print(json.dumps(report["before"], ensure_ascii=False, indent=2))
    print("=== after ===")
    print(json.dumps(report["after"], ensure_ascii=False, indent=2))
    print("\n新 publisher=%s (%s) domain=%r 新建=%s；channel 改挂=%s；endpoint 改挂=%s"
          % (report["new_pub_id"], report["publisher_name"], report.get("domain"),
             report.get("publisher_created"), report.get("channel_repointed"),
             report.get("endpoint_repointed")))
    print("回填材料 %d 条；新 publisher 下来自其它源的材料 %d 条（必须为 0）；MHRA 现在 %s"
          % (report["moved_articles"], report["publisher_articles_from_other_sources"],
             report["mhra_publisher_now"]))
    if not args.no_records and apply_changes:
        OUT_RECORD.parent.mkdir(parents=True, exist_ok=True)
        OUT_RECORD.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("[records] %s" % OUT_RECORD)
    if not apply_changes:
        print("\n[dry-run] 未写库。确认无误后加 --apply 重跑。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
