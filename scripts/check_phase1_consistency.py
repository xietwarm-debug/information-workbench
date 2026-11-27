#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_phase1_consistency.py —— Stage 0：核对 Phase 1 三个数据形态是否一致

任务书要求：开发开始前重新核对 CSV / JSON / SQLite 之间的一致性，
以实际数据和验证结果为准（Markdown 报告中的数字可能与 CSV 不一致）。

输出：data/imports/phase1_consistency_report.json（供导入模块与文档引用）
"""
import csv
import json
import os
import sqlite3
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
IMP = os.path.join(ROOT, "data", "imports")
OUT = os.path.join(IMP, "phase1_consistency_report.json")

CSV_MAP = {
    "publisher": ("publishers.csv", "pub_id"),
    "channel": ("channels.csv", "ch_id"),
    "endpoint": ("endpoints.csv", "ep_id"),
    "adapter": ("adapters.csv", "adapter_id"),
}
VALID_STATUS = {"VERIFIED_ACTIVE", "VERIFIED_LOW_FREQUENCY", "VERIFIED_MANUAL", "AUTH_REQUIRED",
                "PAID_REQUIRED", "ADAPTER_REQUIRED", "ACCESS_RESTRICTED", "UNVERIFIED",
                "INACTIVE", "INVALID"}
VALID_TIER = {"L1", "L2", "L3", "L4", "L5"}


def read_csv(name):
    p = os.path.join(IMP, name)
    with open(p, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return rows


def main():
    rep = {"generated_at": None, "sources": {}, "checks": {}, "issues": []}

    # ---------- CSV
    csv_rows = {}
    for table, (fn, pk) in CSV_MAP.items():
        rows = read_csv(fn)
        csv_rows[table] = rows
        ids = [r.get(pk) for r in rows]
        dup = [k for k, v in Counter(ids).items() if v > 1]
        rep["sources"].setdefault("csv", {})[table] = {
            "file": fn, "rows": len(rows), "unique_ids": len(set(ids)),
            "duplicate_ids": dup[:5], "duplicate_id_count": len(dup),
        }
        if dup:
            rep["issues"].append("CSV %s 存在重复主键 %d 个（示例 %s）" % (table, len(dup), dup[:3]))

    # 外键
    pub_ids = {r["pub_id"] for r in csv_rows["publisher"]}
    ch_ids = {r["ch_id"] for r in csv_rows["channel"]}
    bad_ch = [r["ch_id"] for r in csv_rows["channel"] if r["pub_id"] not in pub_ids]
    bad_ep = [r["ep_id"] for r in csv_rows["endpoint"] if r["ch_id"] not in ch_ids]
    rep["checks"]["csv_fk"] = {"channel_without_publisher": len(bad_ch),
                               "endpoint_without_channel": len(bad_ep)}
    if bad_ch or bad_ep:
        rep["issues"].append("CSV 外键断裂: channel %d / endpoint %d" % (len(bad_ch), len(bad_ep)))

    # 枚举
    bad_status = [r["ep_id"] for r in csv_rows["endpoint"] if r.get("status") not in VALID_STATUS]
    bad_tier = [r["ch_id"] for r in csv_rows["channel"] if r.get("tier") not in VALID_TIER]
    no_reason = [r["ch_id"] for r in csv_rows["channel"] if not (r.get("tier_reason") or "").strip()]
    rep["checks"]["enums"] = {"invalid_status": len(bad_status), "invalid_tier": len(bad_tier),
                              "missing_tier_reason": len(no_reason)}
    for k, v in (("状态枚举非法", bad_status), ("等级枚举非法", bad_tier), ("缺 tier_reason", no_reason)):
        if v:
            rep["issues"].append("%s: %d 条（示例 %s）" % (k, len(v), v[:3]))

    # 重复 URL
    urls = Counter((r["url"], r["kind"]) for r in csv_rows["endpoint"])
    dup_url = [k for k, v in urls.items() if v > 1]
    rep["checks"]["duplicate_endpoint_url"] = len(dup_url)
    if dup_url:
        rep["issues"].append("入口 URL 重复 %d 组" % len(dup_url))

    # ---------- SQLite
    db = os.path.join(IMP, "phase1_source_registry.sqlite")
    con = sqlite3.connect(db)
    rep["sources"]["sqlite"] = {}
    for table in ("publisher", "channel", "endpoint", "adapter", "evidence"):
        n = con.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0]
        rep["sources"]["sqlite"][table] = n
    sql_tables = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

    # ---------- JSON
    reg = json.load(open(os.path.join(IMP, "source_registry.json"), encoding="utf-8"))
    rep["sources"]["json"] = {k: len(v) for k, v in reg.items() if isinstance(v, list)}
    core = json.load(open(os.path.join(IMP, "core_sources.json"), encoding="utf-8"))
    rep["sources"]["core_sources"] = {
        "total": core.get("actual"), "by_priority": dict(Counter(s["priority"] for s in core["sources"])),
        "by_tier": dict(Counter(s["tier"] for s in core["sources"])),
    }

    # ---------- 三方一致性
    cmp = {}
    for table in ("publisher", "channel", "endpoint", "adapter"):
        n_csv = len(csv_rows[table])
        n_sql = rep["sources"]["sqlite"].get(table, 0)
        n_json = rep["sources"]["json"].get(table + "s", rep["sources"]["json"].get(table))
        cmp[table] = {"csv": n_csv, "sqlite": n_sql, "json": n_json,
                      "consistent": n_csv == n_sql == n_json}
        if not cmp[table]["consistent"]:
            rep["issues"].append("%s 三形态不一致: csv=%s sqlite=%s json=%s" % (
                table, n_csv, n_sql, n_json))
    rep["checks"]["three_way"] = cmp

    # 核心信源与端点/渠道的关联
    core_ids = {s["ch_id"] for s in core["sources"]}
    missing_core = [c for c in core_ids if c not in ch_ids]
    rep["checks"]["core_linkage"] = {"core_total": len(core_ids),
                                     "core_not_found_in_channels": len(missing_core)}
    if missing_core:
        rep["issues"].append("核心信源有 %d 条在 channels.csv 中找不到" % len(missing_core))

    # 可自动采集的入口（重新验证视角下的静态统计）
    rss_ok = sum(1 for r in csv_rows["endpoint"]
                 if r["kind"] == "rss" and r["status"] in ("VERIFIED_ACTIVE", "VERIFIED_LOW_FREQUENCY"))
    api_ok = sum(1 for r in csv_rows["endpoint"]
                 if r["kind"] == "api" and r["status"] in ("VERIFIED_ACTIVE", "VERIFIED_LOW_FREQUENCY"))
    manual = sum(1 for r in csv_rows["endpoint"] if r["status"] == "VERIFIED_MANUAL")
    rep["checks"]["collectable"] = {"rss_verified": rss_ok, "api_verified": api_ok,
                                    "manual_listing": manual}

    # 领域覆盖
    rep["checks"]["domain_coverage"] = dict(Counter(r["domain"] for r in csv_rows["publisher"]))
    rep["generated_at"] = "2026-11-27"
    con.close()

    json.dump(rep, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(rep["sources"], ensure_ascii=False, indent=1))
    print("\n三方一致性:")
    for k, v in rep["checks"]["three_way"].items():
        print("  %-10s csv=%-5s sqlite=%-5s json=%-5s %s" % (k, v["csv"], v["sqlite"], v["json"],
                                                             "OK" if v["consistent"] else "MISMATCH"))
    print("\n可采集入口（静态统计）:", rep["checks"]["collectable"])
    print("问题数:", len(rep["issues"]))
    for i in rep["issues"]:
        print("  -", i)


if __name__ == "__main__":
    main()
