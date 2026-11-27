#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
regression_compare.py —— v0.2.0 与 v0.2.1 在同一批文章上的真实对比（任务书 §13）

做法：
  - 用升级前的数据库备份（data/runtime/backups/workbench_YYYYMMDD_HHMMSS.db，即 v0.2.0 状态）
    与当前数据库（v0.2.1）**只读**打开；
  - 取同一批 article_id（默认取 benchmark_set.json 的 200 条）；
  - 用**同一份独立参考答案**分别计算 v0.2.0 与 v0.2.1 的指标；
  - 首页前 10 条也各自按当时的实现口径取（v0.2.0 = 按采集时间取前 10；v0.2.1 = 准入门槛）。

输出：evidence/v0.2.1/regression_compare.json + 控制台表格
"""
from __future__ import annotations

import argparse
import glob
import json
import sqlite3
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evidence" / "v0.2.1"
BENCH = OUT / "benchmark_set.json"


def latest_backup() -> Path | None:
    files = sorted(glob.glob(str(ROOT / "data" / "runtime" / "backups" / "*.db")))
    return Path(files[-1]) if files else None


def open_ro(p: Path) -> sqlite3.Connection:
    con = sqlite3.connect("file:%s?mode=ro" % p.as_posix(), uri=True)
    con.row_factory = sqlite3.Row
    return con


def cols(con, table: str) -> set[str]:
    return {r[1] for r in con.execute("PRAGMA table_info(%s)" % table)}


def collect(con, ids: list[int], *, version: str) -> dict:
    has_tier = "value_tier" in cols(con, "articles")
    has_state = "time_state" in cols(con, "articles")
    has_kind = "content_kind" in cols(con, "articles")
    has_langconf = "lang_confidence" in cols(con, "articles")
    rows = {}
    q = ("SELECT a.*, p.name AS pub_name FROM articles a "
         "LEFT JOIN publisher p ON p.pub_id = a.pub_id")
    for r in con.execute(q):
        if r["article_id"] in ids:
            rows[r["article_id"]] = dict(r)
    return {
        "version": version, "rows": rows,
        "has": {"value_tier": has_tier, "time_state": has_state, "content_kind": has_kind,
                "lang_confidence": has_langconf},
    }


def metrics(sample: dict, ref: dict[int, dict]) -> dict:
    rows, has = sample["rows"], sample["has"]
    n = 0
    dom_ok = kind_ok = lang_ok = time_ok = tier_strict = tier_adj = 0
    lang_n = 0
    tier_n = 0
    for aid, r in rows.items():
        it = ref.get(aid)
        if not it:
            continue
        n += 1
        if r.get("primary_domain") == it.get("ref_domain"):
            dom_ok += 1
        kind_sys = r.get("content_kind") if has["content_kind"] else r.get("content_type")
        if kind_sys == it.get("ref_content_kind"):
            kind_ok += 1
        if has["time_state"]:
            if r.get("time_state") == it.get("ref_time_state"):
                time_ok += 1
        if (r.get("original_language") or "").lower() == (it.get("ref_language") or "").lower() \
                and (it.get("ref_language") or "").lower() != "unknown":
            lang_ok += 1
            lang_n += 1
        elif (r.get("original_language") or "").lower() == "unknown":
            pass
        else:
            lang_n += 1
        if has["value_tier"] and r.get("value_tier") and it.get("ref_value_tier"):
            tier_n += 1
            sys_t, ref_t = r["value_tier"], it["ref_value_tier"]
            if sys_t == ref_t:
                tier_strict += 1
                tier_adj += 1
            else:
                near = {("S", "A"), ("A", "S"), ("B", "C"), ("C", "B"), ("C", "D"), ("D", "C")}
                if (sys_t, ref_t) in near:
                    tier_adj += 1
    return {
        "n": n,
        "domain_accuracy_pct": round(100.0 * dom_ok / n, 1) if n else None,
        "content_kind_accuracy_pct": round(100.0 * kind_ok / n, 1) if n else None,
        "time_state_accuracy_pct": (round(100.0 * time_ok / n, 1) if has["time_state"] and n
                                    else None),
        "language_accuracy_pct": round(100.0 * lang_ok / lang_n, 1) if lang_n else None,
        "tier_strict_pct": round(100.0 * tier_strict / tier_n, 1) if tier_n else None,
        "tier_adjacent_pct": round(100.0 * tier_adj / tier_n, 1) if tier_n else None,
        "tier_scored_n": tier_n,
    }


def homepage(con, version: str, n: int = 10) -> list[dict]:
    has_tier = "value_tier" in cols(con, "articles")
    has_state = "time_state" in cols(con, "articles")
    if version == "v0.2.1" and has_tier and has_state:
        q = """SELECT a.article_id, a.original_title t, a.primary_domain d, a.value_tier vt,
                      a.content_kind ck, a.global_importance gi, p.name pub
               FROM articles a LEFT JOIN publisher p ON p.pub_id=a.pub_id
               WHERE a.duplicate_of IS NULL AND a.time_state IN ('NEW','UPDATED')
                 AND a.value_tier IN ('S','A')
                 AND COALESCE(a.global_importance,0) >= 62
               ORDER BY a.global_importance DESC LIMIT ?"""
    else:
        q = """SELECT a.article_id, a.original_title t, a.primary_domain d, '-' vt,
                      COALESCE(a.content_type,'-') ck, NULL gi, p.name pub
               FROM articles a LEFT JOIN publisher p ON p.pub_id=a.pub_id
               WHERE a.duplicate_of IS NULL
               ORDER BY a.collected_at DESC LIMIT ?"""
    return [dict(r) for r in con.execute(q, (n,))]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backup")
    a = ap.parse_args()
    bp = Path(a.backup) if a.backup else latest_backup()
    if bp is None or not bp.exists():
        print("找不到升级前的数据库备份", bp)
        return 2
    cur = ROOT / "data" / "runtime" / "workbench.db"
    bench = json.loads(BENCH.read_text(encoding="utf-8"))
    ids = [i["article_id"] for i in bench["items"]]
    ref = {i["article_id"]: i for i in bench["items"]}

    c0, c1 = open_ro(bp), open_ro(cur)
    s0 = collect(c0, ids, version="v0.2.0")
    s1 = collect(c1, ids, version="v0.2.1")
    m0, m1 = metrics(s0, ref), metrics(s1, ref)
    h0, h1 = homepage(c0, "v0.2.0"), homepage(c1, "v0.2.1")

    def quality(rows: list[dict]) -> dict:
        by_id = {i["article_id"]: i for i in bench["items"]}
        hit = [r for r in rows if r["article_id"] in by_id]
        good = [r for r in hit if (by_id[r["article_id"]].get("ref_value_tier") in ("S", "A", "B"))]
        domains = Counter((by_id[r["article_id"]].get("ref_domain") or "?") for r in hit)
        return {"size": len(rows), "in_benchmark": len(hit),
                "valuable": len(good),
                "valuable_pct_of_hit": round(100.0 * len(good) / len(hit), 1) if hit else None,
                "domain_spread": dict(domains),
                "items": rows}

    # 正文提取率（全库口径，两版各自统计）
    def ext_rate(con) -> dict:
        rows = con.execute("SELECT extraction_status, COUNT(*) FROM articles GROUP BY 1").fetchall()
        d = {r[0]: r[1] for r in rows}
        total = sum(d.values()) or 1
        return {"by_status": d, "full_text_pct": round(100.0 * d.get("ok", 0) / total, 1),
                "total": total}

    res = {
        "backup_used": str(bp), "n_benchmark": len(ids),
        "v0_2_0": {**m0, "homepage": quality(h0), "extraction": ext_rate(c0),
                   "supports": s0["has"]},
        "v0_2_1": {**m1, "homepage": quality(h1), "extraction": ext_rate(c1),
                   "supports": s1["has"]},
    }
    (OUT / "regression_compare.json").write_text(json.dumps(res, ensure_ascii=False, indent=1,
                                                            default=str), encoding="utf-8")
    print("=" * 78)
    print("v0.2.0 vs v0.2.1（同一批 %d 篇，同一份参考答案）" % len(ids))
    print("=" * 78)
    print("%-26s %14s %14s" % ("指标", "v0.2.0", "v0.2.1"))
    for key, label in (("domain_accuracy_pct", "领域一级准确率"),
                       ("content_kind_accuracy_pct", "内容类型准确率"),
                       ("time_state_accuracy_pct", "时间状态准确率"),
                       ("language_accuracy_pct", "语言准确率"),
                       ("tier_strict_pct", "价值层级严格准确率"),
                       ("tier_adjacent_pct", "价值层级相邻准确率")):
        print("%-26s %14s %14s" % (label, m0.get(key), m1.get(key)))
    print("%-26s %13s%% %13s%%" % ("首页命中≥B 比例",
                                   res["v0_2_0"]["homepage"]["valuable_pct_of_hit"],
                                   res["v0_2_1"]["homepage"]["valuable_pct_of_hit"]))
    print("%-26s %14s %14s" % ("全文提取率",
                               res["v0_2_0"]["extraction"]["full_text_pct"],
                               res["v0_2_1"]["extraction"]["full_text_pct"]))
    print("\n首页前 10（v0.2.0 按采集时间）领域分布:",
          res["v0_2_0"]["homepage"]["domain_spread"])
    print("首页前 10（v0.2.1 过门槛）领域分布:", res["v0_2_1"]["homepage"]["domain_spread"])
    print("\n报告:", OUT / "regression_compare.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
