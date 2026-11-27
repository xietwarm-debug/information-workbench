#!/usr/bin/env python
"""信息质量评测集复跑脚本（v0.2.1 起）。

用途
----
读取独立参考标注集 `evidence/v0.2.1/benchmark_set.json`，把**系统当前**的判定
（直接读数据库中的 articles 表；读不到时回退到标注集内的 system_snapshot 快照）
与参考标注逐条比对，输出各项指标 JSON + 控制台表格。

用法
----
    python scripts/benchmark_eval.py
    python scripts/benchmark_eval.py --set evidence/v0.2.1/benchmark_set.json \
        --db data/runtime/workbench.db --out evidence/v0.2.1/benchmark_baseline_scores.json

只读数据库（sqlite 以 mode=ro 打开），不写库。

指标口径
--------
* 领域准确率：ref_domain == primary_domain（一级、完全一致）
* 内容类型准确率：ref_content_kind == content_kind
* 价值层级准确率：
  - 严格：ref_value_tier == value_tier
  - 相邻容忍：完全一致 或 {S,A} 互认 或 {B,C} 互认
  - 分母默认排除参考标注为 U（无法判定）的样本；两组数字都给出（含/不含 needs_human_review）
* 时间状态准确率：ref_time_state == time_state（完全一致）
* 语言准确率：忽略大小写；任一侧为 UNKNOWN 的样本不计入分母，单独报告覆盖率
* 首页前 10 条：value_tier∈(S,A) 且 time_state∈(NEW,UPDATED)，按 global_importance 倒序取 10 条，
  再看这 10 条里有几条落在评测集内、以及其中参考标注为 A/S/B（有明确阅读价值）的比例
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SET = os.path.join(ROOT, "evidence", "v0.2.1", "benchmark_set.json")
DEFAULT_DB = os.path.join(ROOT, "data", "runtime", "workbench.db")
DEFAULT_OUT = os.path.join(ROOT, "evidence", "v0.2.1", "benchmark_baseline_scores.json")

ADJACENT_OK = {frozenset("SA"), frozenset("BC")}
TIER_ORDER = ["S", "A", "B", "C", "D", "U"]
SYSTEM_FIELDS = {
    "primary_domain": "ref_domain",
    "content_kind": "ref_content_kind",
    "value_tier": "ref_value_tier",
    "time_state": "ref_time_state",
    "language": "ref_language",
}


def load_set(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


TOP10_SQL = ("select article_id, primary_domain, content_kind, value_tier, time_state, "
             "global_importance, substr(coalesce(original_title,''),1,80) as title "
             "from articles where value_tier in ('S','A') and time_state in ('NEW','UPDATED') "
             "order by coalesce(global_importance,-1) desc, article_id asc limit 10")


def load_system(db_path, ids):
    """只读取系统当前判定；失败则返回空 dict（回退快照）。"""
    if not os.path.exists(db_path):
        return {}, "数据库不存在"
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        q = ("select article_id, primary_domain, content_kind, value_tier, time_state, "
             "original_language as language, global_importance from articles "
             "where article_id in (%s)" % ",".join("?" * len(ids)))
        rows = {r["article_id"]: dict(r) for r in con.execute(q, list(ids))}
        con.close()
        return rows, None
    except Exception as exc:  # noqa: BLE001 - 读库失败时明确回退
        return {}, f"{type(exc).__name__}: {exc}"


def capture_system(db_path, ids):
    """在一次只读事务里抓取"系统当前判定"快照（含全库首页前 10），结果可存盘后复跑。

    数据库可能被采集/评分进程同时写入，单次事务读取可保证同一次评测看到的是同一时刻的库。
    """
    import datetime as _dt
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    con.execute("BEGIN")  # 只读事务：拿到一致视图
    try:
        q = ("select article_id, primary_domain, content_kind, value_tier, time_state, "
             "original_language as language, global_importance from articles "
             "where article_id in (%s)" % ",".join("?" * len(ids)))
        rows = {r["article_id"]: dict(r) for r in con.execute(q, list(ids))}
        top10 = [dict(r) for r in con.execute(TOP10_SQL)]
        n_articles = con.execute("select count(*) from articles").fetchone()[0]
        max_assessed = con.execute("select max(assessed_at) from articles").fetchone()[0]
    finally:
        con.rollback()
        con.close()
    return {
        "captured_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "db": os.path.abspath(db_path),
        "n_articles_in_db": n_articles,
        "max_assessed_at": max_assessed,
        "articles": {str(k): v for k, v in rows.items()},
        "top10": top10,
    }


def top10_home(db_path):
    if not os.path.exists(db_path):
        return []
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        out = [dict(r) for r in con.execute(TOP10_SQL)]
        con.close()
        return out
    except Exception:  # noqa: BLE001
        return []


def pct(a, b):
    return round(100.0 * a / b, 2) if b else None


def ratio(a, b):
    return round(a / b, 4) if b else None


def tier_adjacent_ok(ref, sysv):
    return ref == sysv or frozenset((ref, sysv)) in ADJACENT_OK


def evaluate(items, system_rows, use_db, top10=None):
    top10 = top10 or []

    rows = []
    for it in items:
        aid = it["article_id"]
        snap = it.get("system_snapshot", {})
        s = system_rows.get(aid) or snap
        rows.append({
            "article_id": aid,
            "title": it.get("title", ""),
            "ref_domain": it["ref_domain"],
            "sys_domain": s.get("primary_domain"),
            "ref_content_kind": it["ref_content_kind"],
            "sys_content_kind": s.get("content_kind"),
            "ref_value_tier": it["ref_value_tier"],
            "sys_value_tier": s.get("value_tier"),
            "ref_time_state": it["ref_time_state"],
            "sys_time_state": s.get("time_state"),
            "ref_language": (it["ref_language"] or "UNKNOWN"),
            "sys_language": (s.get("language") or "UNKNOWN"),
            "needs_human_review": bool(it.get("needs_human_review")),
            "label_notes": it.get("label_notes", ""),
            "extraction_status": it.get("extraction_status"),
        })

    def acc(pairs):
        ok = sum(1 for r in pairs if r[0] == r[1])
        return ok, len(pairs)

    res = {"n": len(rows), "system_source": "database" if use_db else "system_snapshot"}

    # --- 领域 ---
    allp = [(r["ref_domain"], r["sys_domain"]) for r in rows]
    judged = [(r["ref_domain"], r["sys_domain"]) for r in rows if not r["needs_human_review"]]
    ok, n = acc(allp)
    okj, nj = acc(judged)
    res["domain"] = {
        "accuracy_pct": pct(ok, n), "correct": ok, "n": n,
        "accuracy_pct_excluding_review": pct(okj, nj), "correct_excluding_review": okj, "n_excluding_review": nj,
    }

    # --- 内容类型 ---
    allp = [(r["ref_content_kind"], r["sys_content_kind"]) for r in rows]
    judged = [(r["ref_content_kind"], r["sys_content_kind"]) for r in rows if not r["needs_human_review"]]
    ok, n = acc(allp)
    okj, nj = acc(judged)
    res["content_kind"] = {
        "accuracy_pct": pct(ok, n), "correct": ok, "n": n,
        "accuracy_pct_excluding_review": pct(okj, nj), "correct_excluding_review": okj, "n_excluding_review": nj,
    }

    # --- 价值层级 ---
    trows = [r for r in rows if r["ref_value_tier"] != "U"]
    strict = sum(1 for r in trows if r["ref_value_tier"] == r["sys_value_tier"])
    adj = sum(1 for r in trows if tier_adjacent_ok(r["ref_value_tier"], (r["sys_value_tier"] or "").strip()))
    judged_t = [r for r in trows if not r["needs_human_review"]]
    strict_j = sum(1 for r in judged_t if r["ref_value_tier"] == r["sys_value_tier"])
    adj_j = sum(1 for r in judged_t if tier_adjacent_ok(r["ref_value_tier"], (r["sys_value_tier"] or "").strip()))
    res["value_tier"] = {
        "n_scored": len(trows),
        "strict_accuracy_pct": pct(strict, len(trows)), "strict_correct": strict,
        "adjacent_accuracy_pct": pct(adj, len(trows)), "adjacent_correct": adj,
        "n_excluding_review": len(judged_t),
        "strict_accuracy_pct_excluding_review": pct(strict_j, len(judged_t)), "strict_correct_excluding_review": strict_j,
        "adjacent_accuracy_pct_excluding_review": pct(adj_j, len(judged_t)), "adjacent_correct_excluding_review": adj_j,
        "ref_unable_to_judge_U": sum(1 for r in rows if r["ref_value_tier"] == "U"),
        "system_U_share_pct": pct(sum(1 for r in rows if r["sys_value_tier"] == "U"), len(rows)),
        "confusion": {f"{a}->{b}": c for (a, b), c in
                      sorted(collections.Counter((r["ref_value_tier"], r["sys_value_tier"]) for r in rows).items())},
    }

    # --- 时间状态 ---
    allp = [(r["ref_time_state"], r["sys_time_state"]) for r in rows]
    judged = [(r["ref_time_state"], r["sys_time_state"]) for r in rows if not r["needs_human_review"]]
    ok, n = acc(allp)
    okj, nj = acc(judged)

    def merge_recent(x):
        return "RECENT" if x in ("NEW", "UPDATED") else x
    loose = sum(1 for r in rows if merge_recent(r["ref_time_state"]) == merge_recent(r["sys_time_state"]))
    judged_rows = [r for r in rows if not r["needs_human_review"]]
    loose_j = sum(1 for r in judged_rows if merge_recent(r["ref_time_state"]) == merge_recent(r["sys_time_state"]))
    res["time_state"] = {
        "accuracy_pct": pct(ok, n), "correct": ok, "n": n,
        "accuracy_pct_excluding_review": pct(okj, nj), "correct_excluding_review": okj, "n_excluding_review": nj,
        "loose_accuracy_pct": pct(loose, n), "loose_correct": loose,
        "loose_note": "NEW/UPDATED 合并为“近期”后的宽松准确率",
        "loose_accuracy_pct_excluding_review": pct(loose_j, len(judged_rows)),
        "confusion": {f"{a}->{b}": c for (a, b), c in
                      sorted(collections.Counter((r["ref_time_state"], r["sys_time_state"]) for r in rows).items())},
    }

    # --- 语言 ---
    lang_rows = [r for r in rows if r["ref_language"].upper() != "UNKNOWN" and r["sys_language"].upper() != "UNKNOWN"]
    ok = sum(1 for r in lang_rows if r["ref_language"].lower() == r["sys_language"].lower())
    ref_unknown = sum(1 for r in rows if r["ref_language"].upper() == "UNKNOWN")
    sys_unknown = sum(1 for r in rows if r["sys_language"].upper() == "UNKNOWN")
    res["language"] = {
        "accuracy_pct": pct(ok, len(lang_rows)), "correct": ok, "n": len(lang_rows),
        "coverage_pct": pct(len(lang_rows), len(rows)),
        "ref_unknown": ref_unknown, "sys_unknown": sys_unknown,
        "confusion": {f"{a}->{b}": c for (a, b), c in
                      sorted(collections.Counter((r["ref_language"], r["sys_language"]) for r in lang_rows).items())
                      if a.lower() != b.lower()},
    }

    # --- 首页前 10 ---
    top = top10
    sample_ids = {r["article_id"] for r in rows}
    by_id = {r["article_id"]: r for r in rows}
    hit = [t for t in top if t["article_id"] in sample_ids]
    valuable = [t for t in hit if by_id[t["article_id"]]["ref_value_tier"] in ("S", "A", "B")]
    res["homepage_top10"] = {
        "scope": "db_global" if use_db else "in_sample_only",
        "scope_note": "db_global=全库按 value_tier/global_importance 排序取前10；"
                      "in_sample_only=无数据库，仅在本评测集内按快照排序取前10（口径不同，勿直接比较）",
        "top10_size": len(top),
        "top10_ids": [t["article_id"] for t in top],
        "in_benchmark": len(hit),
        "valuable_A_S_B": len(valuable),
        "valuable_pct_of_hit": pct(len(valuable), len(hit)),
        "detail": [{
            "article_id": t["article_id"], "title": t["title"],
            "sys_value_tier": t["value_tier"], "global_importance": t["global_importance"],
            "ref_value_tier": by_id[t["article_id"]]["ref_value_tier"] if t["article_id"] in by_id else None,
            "ref_domain": by_id[t["article_id"]]["ref_domain"] if t["article_id"] in by_id else None,
        } for t in hit],
    }

    # --- 错误类型 Top5（按大类聚合，附主要混淆对） ---
    cat = collections.Counter()
    ex = collections.defaultdict(list)
    exd = collections.defaultdict(list)
    pairs = {"domain": collections.Counter(), "kind": collections.Counter(), "time": collections.Counter()}
    for r in rows:
        if r["ref_domain"] != r["sys_domain"]:
            cat["领域错分"] += 1
            pairs["domain"][f"{r['sys_domain']}→{r['ref_domain']}"] += 1
            if len(ex["领域错分"]) < 5:
                ex["领域错分"].append(r["article_id"])
                exd["领域错分"].append({"article_id": r["article_id"], "system": r["sys_domain"],
                                    "reference": r["ref_domain"], "title": r["title"][:60]})
        if r["ref_content_kind"] != r["sys_content_kind"]:
            cat["内容类型错分"] += 1
            pairs["kind"][f"{r['sys_content_kind']}→{r['ref_content_kind']}"] += 1
            if len(ex["内容类型错分"]) < 5:
                ex["内容类型错分"].append(r["article_id"])
                exd["内容类型错分"].append({"article_id": r["article_id"], "system": r["sys_content_kind"],
                                       "reference": r["ref_content_kind"], "title": r["title"][:60]})
        if r["sys_value_tier"] == "U" and r["ref_value_tier"] != "U":
            cat["价值层级：系统判 U 但正文可判"] += 1
            if len(ex["价值层级：系统判 U 但正文可判"]) < 5:
                ex["价值层级：系统判 U 但正文可判"].append(r["article_id"])
                exd["价值层级：系统判 U 但正文可判"].append({"article_id": r["article_id"], "system": "U",
                                                   "reference": r["ref_value_tier"], "title": r["title"][:60]})
        elif r["ref_value_tier"] != "U" and r["sys_value_tier"] != r["ref_value_tier"] \
                and not tier_adjacent_ok(r["ref_value_tier"], (r["sys_value_tier"] or "").strip()):
            cat["价值层级：跨档错判（非相邻）"] += 1
            if len(ex["价值层级：跨档错判（非相邻）"]) < 5:
                ex["价值层级：跨档错判（非相邻）"].append(r["article_id"])
                exd["价值层级：跨档错判（非相邻）"].append({"article_id": r["article_id"],
                                                  "system": r["sys_value_tier"],
                                                  "reference": r["ref_value_tier"], "title": r["title"][:60]})
        if r["ref_time_state"] != r["sys_time_state"]:
            cat["时间状态不一致"] += 1
            pairs["time"][f"{r['sys_time_state']}→{r['ref_time_state']}"] += 1
            if len(ex["时间状态不一致"]) < 5:
                ex["时间状态不一致"].append(r["article_id"])
                exd["时间状态不一致"].append({"article_id": r["article_id"], "system": r["sys_time_state"],
                                        "reference": r["ref_time_state"], "title": r["title"][:60]})
        if r["ref_language"].lower() != r["sys_language"].lower():
            cat["语言判定不一致（含 UNKNOWN）"] += 1
            if len(ex["语言判定不一致（含 UNKNOWN）"]) < 5:
                ex["语言判定不一致（含 UNKNOWN）"].append(r["article_id"])
                exd["语言判定不一致（含 UNKNOWN）"].append({"article_id": r["article_id"],
                                                    "system": r["sys_language"],
                                                    "reference": r["ref_language"], "title": r["title"][:60]})
    cat_order = cat.most_common()
    pair_key = {"领域错分": "domain", "内容类型错分": "kind", "时间状态不一致": "time"}
    res["error_types_top5"] = [{
        "error_type": k, "count": c, "share_of_n_pct": pct(c, len(rows)), "examples": ex[k],
        "examples_detail": exd[k],
        "top_pairs": dict(pairs[pair_key[k]].most_common(5)) if k in pair_key else {},
    } for k, c in cat_order[:5]]
    res["error_type_all"] = [{"error_type": k, "count": c} for k, c in cat_order]

    # --- 分布对比（参考 vs 系统） ---
    def dist(key, ref_key, sys_key):
        ref = collections.Counter(r[ref_key] for r in rows)
        sysc = collections.Counter(r[sys_key] for r in rows)
        return {k: {"ref": ref.get(k, 0), "system": sysc.get(k, 0)}
                for k in sorted(set(ref) | set(sysc))}
    res["distributions"] = {
        "domain": dist("domain", "ref_domain", "sys_domain"),
        "content_kind": dist("kind", "ref_content_kind", "sys_content_kind"),
        "value_tier": dist("tier", "ref_value_tier", "sys_value_tier"),
        "time_state": dist("time", "ref_time_state", "sys_time_state"),
        "language": dist("lang", "ref_language", "sys_language"),
    }
    res["review_count"] = sum(1 for r in rows if r["needs_human_review"])
    res["review_pct"] = pct(res["review_count"], len(rows))

    # --- 明细 ---
    res["detail"] = [{
        "article_id": r["article_id"],
        "domain": "OK" if r["ref_domain"] == r["sys_domain"] else f"{r['sys_domain']}→{r['ref_domain']}",
        "kind": "OK" if r["ref_content_kind"] == r["sys_content_kind"] else f"{r['sys_content_kind']}→{r['ref_content_kind']}",
        "tier": f"{r['sys_value_tier']}→{r['ref_value_tier']}",
        "time": "OK" if r["ref_time_state"] == r["sys_time_state"] else f"{r['sys_time_state']}→{r['ref_time_state']}",
        "lang": f"{r['sys_language']}→{r['ref_language']}",
        "review": r["needs_human_review"],
        "title": r["title"][:70],
    } for r in rows]
    return res


def print_table(res):
    def line(label, val, extra=""):
        print(f"  {label:<34}{val!s:>10}   {extra}")

    print("=" * 78)
    print("信息质量评测集 · 基线得分")
    print("=" * 78)
    print(f"样本量 n = {res['n']}    系统判定来源 = {res['system_source']}")
    d = res["domain"]
    line("领域一级准确率", f"{d['accuracy_pct']}%", f"{d['correct']}/{d['n']}")
    line("  排除需人工复核", f"{d['accuracy_pct_excluding_review']}%", f"{d['correct_excluding_review']}/{d['n_excluding_review']}")
    k = res["content_kind"]
    line("内容类型准确率", f"{k['accuracy_pct']}%", f"{k['correct']}/{k['n']}")
    line("  排除需人工复核", f"{k['accuracy_pct_excluding_review']}%", f"{k['correct_excluding_review']}/{k['n_excluding_review']}")
    v = res["value_tier"]
    line("价值层级严格准确率", f"{v['strict_accuracy_pct']}%", f"{v['strict_correct']}/{v['n_scored']}")
    line("价值层级相邻容忍准确率", f"{v['adjacent_accuracy_pct']}%", f"{v['adjacent_correct']}/{v['n_scored']}")
    line("  严格(排除需复核)", f"{v['strict_accuracy_pct_excluding_review']}%", f"{v['strict_correct_excluding_review']}/{v['n_excluding_review']}")
    line("  相邻(排除需复核)", f"{v['adjacent_accuracy_pct_excluding_review']}%", f"{v['adjacent_correct_excluding_review']}/{v['n_excluding_review']}")
    t = res["time_state"]
    line("时间状态准确率", f"{t['accuracy_pct']}%", f"{t['correct']}/{t['n']}")
    line("  排除需人工复核", f"{t['accuracy_pct_excluding_review']}%", f"{t['correct_excluding_review']}/{t['n_excluding_review']}")
    line("  宽松(NEW/UPDATED合并)", f"{t['loose_accuracy_pct']}%", f"{t['loose_correct']}/{t['n']}")
    lg = res["language"]
    line("语言准确率", f"{lg['accuracy_pct']}%", f"{lg['correct']}/{lg['n']} (覆盖率 {lg['coverage_pct']}%)")
    hp = res["homepage_top10"]
    line("首页前10落在评测集内", hp["in_benchmark"], f"参考判为A/S/B: {hp['valuable_A_S_B']} ({hp['valuable_pct_of_hit']}%) [{hp['scope']}]")
    print("-" * 78)
    print("错误类型 Top5：")
    for e in res["error_types_top5"]:
        print(f"  [{e['count']:>3}] {e['error_type']}  例: {', '.join(map(str, e['examples']))}")
    print("=" * 78)


SUMMARY_KEYS = ("n", "system_source", "domain", "content_kind", "value_tier", "time_state",
                "language", "homepage_top10", "error_types_top5", "error_type_all",
                "distributions", "review_count", "review_pct")


def top10_from_snapshot(items):
    """按标注集内快照复算首页前 10（无数据库时使用）。"""
    cands = [it for it in items
             if (it.get("system_snapshot", {}).get("value_tier") in ("S", "A")
                 and it.get("system_snapshot", {}).get("time_state") in ("NEW", "UPDATED"))]
    cands.sort(key=lambda it: -(it["system_snapshot"].get("global_importance") or -1))
    return [{
        "article_id": it["article_id"],
        "title": it["title"][:80],
        "value_tier": it["system_snapshot"]["value_tier"],
        "time_state": it["system_snapshot"]["time_state"],
        "global_importance": it["system_snapshot"].get("global_importance"),
    } for it in cands[:10]]


def main(argv=None):
    ap = argparse.ArgumentParser(description="信息质量评测集复跑")
    ap.add_argument("--set", default=DEFAULT_SET, help="benchmark_set.json 路径")
    ap.add_argument("--db", default=DEFAULT_DB, help="workbench.db 路径（只读）")
    ap.add_argument("--out", default=DEFAULT_OUT, help="输出 JSON 路径")
    ap.add_argument("--source", choices=["auto", "db", "snapshot", "capture"], default="auto",
                    help="系统判定来源：auto=优先数据库、db=仅数据库、snapshot=仅标注集快照、capture=读取抓取文件")
    ap.add_argument("--capture", default=None, help="--source capture 时读取的抓取文件路径")
    ap.add_argument("--dump-capture", default=None, metavar="PATH",
                    help="只抓取当前系统判定（含全库首页前10）写入 PATH 后退出，便于归档与复现")
    args = ap.parse_args(argv)

    data = load_set(args.set)
    items = data["items"]
    ids = [it["article_id"] for it in items]

    if args.dump_capture:
        cap = capture_system(args.db, ids)
        with open(args.dump_capture, "w", encoding="utf-8") as f:
            json.dump(cap, f, ensure_ascii=False, indent=1)
        print(f"已抓取系统判定快照：{args.dump_capture}（captured_at={cap['captured_at']}，"
              f"库内文章 {cap['n_articles_in_db']} 条，命中样本 {len(cap['articles'])} 条）")
        return 0

    top10 = []
    system_rows, err = {}, None
    if args.source in ("auto", "db"):
        system_rows, err = load_system(args.db, ids)
        if err and err != "skipped":
            print(f"[warn] 无法读取数据库判定（{err}），回退到标注集 system_snapshot 快照", file=sys.stderr)
        top10 = top10_home(args.db)
    elif args.source == "capture":
        if not args.capture or not os.path.exists(args.capture):
            raise SystemExit("--source capture 需要 --capture <已抓取文件>")
        cap = json.load(open(args.capture, encoding="utf-8"))
        system_rows = {int(k): v for k, v in cap["articles"].items()}
        top10 = cap.get("top10", [])
        print(f"[info] 使用抓取快照：{args.capture}（captured_at={cap.get('captured_at')}）")

    if args.source == "snapshot" or not system_rows:
        live = evaluate(items, {}, use_db=False, top10=top10_from_snapshot(items))
        snapshot = live
    else:
        live = evaluate(items, system_rows, use_db=True, top10=top10)
        snap_rows = {it["article_id"]: dict(it.get("system_snapshot", {})) for it in items}
        snapshot = evaluate(items, snap_rows, use_db=False, top10=top10_from_snapshot(items))

    res = dict(live)
    res["benchmark_set"] = os.path.abspath(args.set)
    res["db"] = os.path.abspath(args.db)
    res["ref_set_generated_at"] = data.get("generated_at")
    res["evaluated_at"] = __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds")
    if args.capture:
        res["capture_file"] = os.path.abspath(args.capture)
        res["system_source"] = "capture_file"
    # 用标注集内快照复算的结果，便于复现"参考基线"（数据库会被系统持续重算）
    res["snapshot_recompute"] = {k: snapshot[k] for k in SUMMARY_KEYS if k in snapshot}
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print_table(res)
    if res["system_source"] == "database":
        print(f"快照复算（可复现基线）：领域 {snapshot['domain']['accuracy_pct']}% / 内容类型 "
              f"{snapshot['content_kind']['accuracy_pct']}% / 价值相邻 "
              f"{snapshot['value_tier']['adjacent_accuracy_pct']}% / 时间 {snapshot['time_state']['accuracy_pct']}%"
              f"  —— 与实时库差异说明系统在两次运行之间重算过标签")
    print(f"JSON 已写入: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
