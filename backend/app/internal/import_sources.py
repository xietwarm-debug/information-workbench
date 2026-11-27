"""
import_sources.py —— Phase 1 信源库导入（幂等）

流程：
1. 以 data/imports/phase1_source_registry.sqlite 为主数据源；
2. 用 publishers/channels/endpoints/adapters CSV 做交叉核对（行数、ID 集合、枚举）；
3. 用 source_registry.json 再核一次行数；
4. upsert 到本系统（按主键 INSERT ... ON CONFLICT DO UPDATE，不删除任何行）；
5. 生成导入报告 data/runtime/import_report.json（供 /api/v1/collections 与文档引用）；
6. 依据 core_sources.json 建立初始订阅（默认只启用可自动采集的 P0/P1）。

约束（任务书 §8）：
- 不覆盖 Phase 1 原始文件（只读 data/imports/）；
- 幂等：重复运行不产生重复记录；
- 有争议的机构合并只记录到 publisher_alias(confirmed=0)，不自动合并；
- 原始验证状态（endpoint.status）与运行时采集状态（endpoint.collection_state）分开。
"""
from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from ..config import settings
from ..db import session_scope
from ..models import Adapter, Channel, Endpoint, Evidence, ImportMeta, Publisher, Subscription
from .schema import create_all, ensure_defaults

IMPORTS = settings.config_dir.parent / "data" / "imports"
CORE = IMPORTS / "core_sources.json"

FREQ_BY_UPDATE = {"realtime": 30, "daily": 240, "weekly": 720, "monthly": 2880,
                  "quarterly": 10080, "annual": 43200, "irregular": 1440}


def _checksum(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_csv(name: str) -> list[dict]:
    p = IMPORTS / name
    with open(p, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


# 运行时状态列：**只能在首次插入时初始化**，重复导入绝不能覆盖
# （否则 "再跑一次 setup/import" 会把 collected/OK/失败计数全部抹掉，采集管理统计失真）
RUNTIME_ONLY_COLS = {
    "collection_state", "consecutive_failures", "last_run_at", "last_success_at",
    "last_error", "etag", "last_modified", "cursor",
}


def _upsert_rows(session, model, rows: list[dict], pk: str, allowed: set[str],
                 insert_only: set[str] | None = None) -> tuple[int, int]:
    """按主键逐行 upsert；忽略模型里不存在的列。

    返回 (插入数, 更新数)。`insert_only` 中的列只在新建对象时写入；
    对已存在的对象一律跳过，保证导入幂等且不破坏运行时数据。
    """
    inserted = updated = 0
    cols = {c.name for c in model.__table__.columns}
    ins_only = set(insert_only or ())
    for r in rows:
        data = {k: (v if v != "" else None) for k, v in r.items() if k in cols and k in allowed}
        if not data.get(pk):
            continue
        obj = session.get(model, data[pk])
        if obj is None:
            session.add(model(**data))
            inserted += 1
        else:
            for k, v in data.items():
                if k in ins_only or k == pk:
                    continue
                if k == "imported_at":
                    continue
                setattr(obj, k, v)
            updated += 1
    session.flush()
    return inserted, updated


def _float_cols(rows: list[dict], cols: list[str]) -> list[dict]:
    for r in rows:
        for c in cols:
            if c in r and r[c] not in (None, ""):
                try:
                    r[c] = float(r[c])
                except ValueError:
                    r[c] = None
            elif c in r:
                r[c] = None
    return rows


def run_import(seed_subscriptions: bool = True, max_subscriptions: int = 55) -> dict:
    create_all()
    ensure_defaults()
    db = IMPORTS / "phase1_source_registry.sqlite"
    if not db.exists():
        raise FileNotFoundError("找不到 Phase 1 SQLite：%s" % db)

    # ---------- 1. 读 SQLite（主源）
    con = sqlite3.connect(str(db))
    con.row_factory = sqlite3.Row

    def q(sql: str) -> list[dict]:
        return [dict(r) for r in con.execute(sql).fetchall()]

    sql_pub = q("SELECT * FROM publisher")
    sql_ch = q("SELECT * FROM channel")
    sql_ep = q("SELECT * FROM endpoint")
    sql_ad = q("SELECT * FROM adapter")
    sql_ev = q("SELECT * FROM evidence")
    con.close()

    # ---------- 2. CSV 交叉核对
    csv_pub = _read_csv("publishers.csv")
    csv_ch = _read_csv("channels.csv")
    csv_ep = _read_csv("endpoints.csv")
    csv_ad = _read_csv("adapters.csv")
    reg = json.load(open(IMPORTS / "source_registry.json", encoding="utf-8"))

    xcheck = {}
    for name, sql_rows, csv_rows, key, json_key in (
            ("publisher", sql_pub, csv_pub, "pub_id", "publishers"),
            ("channel", sql_ch, csv_ch, "ch_id", "channels"),
            ("endpoint", sql_ep, csv_ep, "ep_id", "endpoints"),
            ("adapter", sql_ad, csv_ad, "adapter_id", "adapters")):
        s_ids = {r[key] for r in sql_rows}
        c_ids = {r[key] for r in csv_rows}
        j_ids = {r[key] for r in (reg.get(json_key) or []) if key in r}
        xcheck[name] = {
            "sqlite": len(sql_rows), "csv": len(csv_rows), "json": len(reg.get(json_key) or []),
            "ids_equal_sqlite_csv": s_ids == c_ids,
            "ids_equal_sqlite_json": s_ids == j_ids if j_ids else None,
            "only_in_csv": sorted(list(c_ids - s_ids))[:5],
            "only_in_sqlite": sorted(list(s_ids - c_ids))[:5],
        }

    valid_status = {"VERIFIED_ACTIVE", "VERIFIED_LOW_FREQUENCY", "VERIFIED_MANUAL", "AUTH_REQUIRED",
                    "PAID_REQUIRED", "ADAPTER_REQUIRED", "ACCESS_RESTRICTED", "UNVERIFIED",
                    "INACTIVE", "INVALID"}
    valid_tier = {"L1", "L2", "L3", "L4", "L5"}
    problems = []
    bad_status = [r["ep_id"] for r in sql_ep if r.get("status") not in valid_status]
    bad_tier = [r["ch_id"] for r in sql_ch if r.get("tier") not in valid_tier]
    missing_reason = [r["ch_id"] for r in sql_ch if not (r.get("tier_reason") or "").strip()]
    if bad_status:
        problems.append("状态枚举非法 %d 条" % len(bad_status))
    if bad_tier:
        problems.append("等级枚举非法 %d 条" % len(bad_tier))
    if missing_reason:
        problems.append("缺 tier_reason %d 条" % len(missing_reason))
    dup_url = [k for k, v in Counter((r["url"], r["kind"]) for r in sql_ep).items() if v > 1]
    if dup_url:
        problems.append("入口 URL 重复 %d 组" % len(dup_url))

    # 有争议的机构合并（只记录，不自动合并）
    alias_candidates = []
    name_counter = Counter((r.get("name") or "").strip().lower() for r in sql_pub)
    for name, cnt in name_counter.items():
        if cnt > 1 and name:
            alias_candidates.append({"name": name, "count": cnt,
                                     "pub_ids": [r["pub_id"] for r in sql_pub
                                                 if (r.get("name") or "").strip().lower() == name]})

    # ---------- 3. 写入本系统（幂等 upsert）
    for rows, cols in ((sql_pub, ["score", "best_channel_score"]),
                       (sql_ch, ["s_original", "s_authority", "s_update", "s_verifiable",
                                 "s_unique", "s_collect", "s_stability", "s_access", "score"]),
                       (sql_ep, ["http_status", "item_count"])):
        _float_cols(rows, cols)
    # 注意：不要在导入时重置 collection_state / consecutive_failures。
    # 这两个是运行时字段，由采集器维护；首次插入时由模型默认值初始化即可。
    for r in sql_pub:
        r["imported_at"] = datetime.now(timezone.utc)
    for r in sql_ep:
        for k in ("http_status", "item_count"):
            if r.get(k) is not None:
                r[k] = int(r[k])
    for r in sql_ch:
        for k in ("n_endpoints", "n_ok_endpoints"):
            if r.get(k) is not None:
                r[k] = int(r[k])
    for r in sql_pub:
        for k in ("n_channels", "n_endpoints", "n_verified_channels", "n_manual_channels"):
            if r.get(k) is not None:
                r[k] = int(r[k])

    with session_scope() as s:
        n_pub, u_pub = _upsert_rows(s, Publisher, sql_pub, "pub_id", set(sql_pub[0].keys()),
                                    insert_only={"imported_at"})
        n_ch, u_ch = _upsert_rows(s, Channel, sql_ch, "ch_id", set(sql_ch[0].keys()))
        n_ep, u_ep = _upsert_rows(s, Endpoint, sql_ep, "ep_id", set(sql_ep[0].keys()),
                                  insert_only=RUNTIME_ONLY_COLS)
        n_ad, u_ad = _upsert_rows(s, Adapter, sql_ad, "adapter_id", set(sql_ad[0].keys()))
        n_ev, u_ev = _upsert_rows(s, Evidence, sql_ev, "ev_id",
                                  {"ev_id", "entity_type", "entity_id", "source_url", "claim",
                                   "checked_at", "note"})
        for name, cnt in (("publisher", len(sql_pub)), ("channel", len(sql_ch)),
                          ("endpoint", len(sql_ep)), ("adapter", len(sql_ad)),
                          ("evidence", len(sql_ev))):
            row = s.query(ImportMeta).filter_by(table_name=name).one_or_none()
            if row is None:
                row = ImportMeta(table_name=name)
                s.add(row)
            row.rows_in_source = cnt
            row.rows_imported = cnt
            row.imported_at = datetime.now(timezone.utc)

    # ---------- 4. 初始订阅（默认只启用可自动采集的入口）
    seeded = 0
    skipped_reasons = Counter()
    if seed_subscriptions:
        core = json.load(open(CORE, encoding="utf-8"))
        from ..collectors.api_adapters import adapter_for_url
        order = {"P0": 0, "P1": 1, "P2": 2}
        picks = []
        for item in sorted(core["sources"], key=lambda x: (order.get(x["priority"], 9), -x["score"])):
            chosen = None
            for e in item.get("endpoints", []):
                if e["kind"] == "rss" and e["status"] in ("VERIFIED_ACTIVE",
                                                          "VERIFIED_LOW_FREQUENCY"):
                    chosen = e
                    break
                if e["kind"] == "api" and e["status"] in ("VERIFIED_ACTIVE",
                                                          "VERIFIED_LOW_FREQUENCY") \
                        and adapter_for_url(e["url"]) is not None:
                    chosen = e
                    break
            if chosen is None:
                skipped_reasons["无可用采集器/适配器"] += 1
                continue
            picks.append((item, chosen))
        with session_scope() as s:
            # 已存在的订阅也算入上限，避免重复导入不断新增订阅
            seeded = s.query(Subscription).count()
            for item, e in picks:
                if seeded >= max_subscriptions:
                    skipped_reasons["达到上限"] += 1
                    continue
                # 按 url+kind 找端点（core_sources 里存的是 url，不是 ep_id）
                ep = s.query(Endpoint).filter(Endpoint.url == e["url"],
                                              Endpoint.kind == e["kind"]).one_or_none()
                if ep is None:
                    skipped_reasons["端点不存在"] += 1
                    continue
                if s.query(Subscription).filter_by(ep_id=ep.ep_id).one_or_none():
                    skipped_reasons["已订阅"] += 1
                    continue
                freq = FREQ_BY_UPDATE.get(item.get("update_freq") or "irregular", 720)
                ad = adapter_for_url(e["url"]) if e["kind"] == "api" else None
                s.add(Subscription(ep_id=ep.ep_id, ch_id=ep.ch_id, pub_id=ep.pub_id,
                                   enabled=True, frequency_minutes=freq,
                                   priority=order.get(item["priority"], 2),
                                   collector=("rss" if e["kind"] == "rss" else "api"),
                                   adapter=(ad.adapter_key if ad else None),
                                   config=(dict(ad.default_config) if ad else None),
                                   note="初始订阅（core_sources.%s, score=%s）" % (item["priority"],
                                                                                  item["score"])))
                ep.collection_state = "SEEDED"
                seeded += 1

    # ---------- 5. 报告
    report = {
        "imported_at": datetime.now(timezone.utc).isoformat(),
        "source_sqlite": str(db),
        "source_checksum": _checksum(db),
        "cross_check": xcheck,
        "problems": problems,
        "alias_candidates": alias_candidates,
        "counts": {"publisher": n_pub, "channel": n_ch, "endpoint": n_ep,
                   "adapter": n_ad, "evidence": n_ev, "subscriptions_seeded": seeded},
        "upsert": {"publisher_updated": u_pub, "channel_updated": u_ch,
                   "endpoint_updated": u_ep, "adapter_updated": u_ad,
                   "evidence_updated": u_ev,
                   "note": "重复导入只更新 Phase 1 镜像字段；运行时状态（collection_state / "
                           "失败计数 / etag / 游标）只在首次插入时初始化"},
        "skipped_subscriptions": dict(skipped_reasons),
        "note": ("Phase 1 原始验证状态保存在 endpoint.status；运行时采集状态在 "
                 "endpoint.collection_state。初始订阅只覆盖 core_sources 中已验证的 rss/api。"),
    }
    out = settings.data_dir / "import_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    json.dump(report, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return report


if __name__ == "__main__":
    import sys
    rep = run_import(seed_subscriptions="--no-subs" not in sys.argv)
    print(json.dumps(rep["counts"], ensure_ascii=False, indent=1))
    print("cross-check:", {k: (v["sqlite"], v["csv"], v["json"]) for k, v in
                           rep["cross_check"].items()})
    print("problems:", rep["problems"] or "无")
    print("report:", settings.data_dir / "import_report.json")
