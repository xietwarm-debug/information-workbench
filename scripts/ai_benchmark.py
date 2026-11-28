#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ai_benchmark.py —— v0.2.2 真实模型评测（冻结评测集，全量，不挑样本）

设计要点（对应任务书第 6/7/9 条）：
- **使用现有的 200 条冻结评测集** `evidence/v0.2.1/benchmark_set.json`（参考答案全程不改）；
- **全量跑完 200 条**，不按分数挑选；每条都记录是否正文缺失、耗时、tokens、credits、错误；
- **每项指标都报告真实分母**（n/分母/覆盖率），不允许用"排除难样本"的口径代替；
- 支持多模型横向比较（同一份题、同一份参考答案）；
- 断点续跑：结果按 (model, article_id) 写入 JSONL，中断后自动跳过已完成项。

用法：
  python scripts/ai_benchmark.py --models cn:deepseek-v4-flash,cn:glm-5.3-flash --layer basic
  python scripts/ai_benchmark.py --layer basic --report          # 只汇总已有结果
  python scripts/ai_benchmark.py --models X --layer deep --ids 292,235   # 深度层小样本
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

OUT = ROOT / "evidence" / "v0.2.2"
BENCH = ROOT / "evidence" / "v0.2.1" / "benchmark_set.json"
RAW = OUT / "ai_benchmark_raw.jsonl"   # 可用 --raw 覆盖（并发跑多模型时各用各的文件）

NUM_RE = re.compile(r"\d+(?:[.,]\d+)?%?")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _nums(text: str) -> set[str]:
    out = set()
    for n in NUM_RE.findall(text or ""):
        n = n.strip(".,%")
        if n:
            out.add(n)
    return out


def _num_fidelity(generated: str, source: str) -> tuple[int, int]:
    """(可追溯数字个数, 数字总个数) —— 单位换算/日期/百分比/四舍五入都算可追溯"""
    from app.quality.numcheck import numeric_fidelity
    return numeric_fidelity(generated, source)


def _safe(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", model)


def all_raw_files() -> list[Path]:
    if not OUT.exists():
        return []
    return sorted(OUT.glob("ai_benchmark_raw*.jsonl"))


STRICT_VERSION = False


def load_done(model: str, layer: str) -> set[int]:
    """已完成条目：必须同一模型、同一层、**同一 prompt_version**（换提示词要重跑）"""
    from app.analysis import prompts as _p
    done: set[int] = set()
    for path in all_raw_files():
        _load_done_from(path, model, layer, done, _p.PROMPT_VERSION)
    return done


def _load_done_from(path: Path, model: str, layer: str, done: set[int],
                    prompt_version: str | None = None) -> None:
    if not path.exists():
        return
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("model") != model or r.get("layer") != layer or not r.get("ok"):
                continue
            if prompt_version:
                rv = r.get("prompt_version")
                if rv and rv != prompt_version:
                    continue      # 提示词版本变了，旧结果不再算已完成
                if not rv and STRICT_VERSION:
                    continue      # 旧记录没有版本号，严格模式下视为未完成
            done.add(r["article_id"])


def append_raw(rec: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with RAW.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def build_items(ids: list[int] | None = None) -> list[dict]:
    from app.db import raw_connect
    bench = json.loads(BENCH.read_text(encoding="utf-8"))
    items = bench["items"]
    if ids:
        items = [i for i in items if i["article_id"] in set(ids)]
    con = raw_connect()
    try:
        out = []
        for it in items:
            row = con.execute("""SELECT article_id, original_title, clean_content, original_url,
                                        source_tier, published_at, extraction_status,
                                        pub_id, primary_domain, content_kind, value_tier
                                 FROM articles WHERE article_id=?""",
                              (it["article_id"],)).fetchone()
            if row is None:
                continue
            out.append({**it, "title": row["original_title"] or "",
                        "body": row["clean_content"] or "",
                        "url": row["original_url"] or "",
                        "source_tier": row["source_tier"],
                        "published_at": row["published_at"],
                        "extraction_status": row["extraction_status"],
                        "sys_domain": row["primary_domain"],
                        "sys_kind": row["content_kind"],
                        "sys_tier": row["value_tier"]})
        return out
    finally:
        con.close()


def _ctx(item: dict) -> dict:
    return {"title": (item["title"] or "")[:300], "publisher": item.get("publisher") or "未知",
            "tier": item.get("source_tier") or "未标注",
            "publisher_domain": item.get("ref_domain") or "未标注",
            "pub_score": "未评分",
            "published": (item.get("published_at") or "未知")[:10],
            "body": (item["body"] or "")[:6000] or "（正文缺失，仅有标题）",
            "content_kind": "-", "primary_domain": "-", "rule_tier": "-", "url": item.get("url")}


def run_basic(model: str, items: list[dict], *, budget: float) -> dict:
    from app.analysis import prompts
    from app.analysis.client import AiBudgetExceeded, AiCallError, chat_json, redact
    from app.quality import value as value_mod

    done = load_done(model, "basic")
    spent = 0.0
    n_ok = n_fail = 0
    t_start = time.time()
    for i, item in enumerate(items, 1):
        aid = item["article_id"]
        if aid in done:
            continue
        if spent >= budget:
            print("  [%s] 预算达到 %.2f credits，停止" % (model, spent))
            break
        ctx = _ctx(item)
        user = prompts.BASIC_USER.format(
            domains="、".join(prompts.DOMAINS),
            kinds="、".join("%s=%s" % (k, v) for k, v in value_mod.CONTENT_KINDS.items()),
            **ctx)
        t0 = time.time()
        rec = {"model": model, "layer": "basic", "article_id": aid, "ok": False,
               "prompt_version": prompts.PROMPT_VERSION,
               "body_chars": len(item["body"] or ""),
               "ref_domain": item.get("ref_domain"),
               "ref_kind": item.get("ref_content_kind"),
               "ref_tier": item.get("ref_value_tier"),
               "ref_language": item.get("ref_language"),
               "label_needs_review": bool(item.get("needs_human_review"))}
        try:
            r = chat_json("classify", prompts.SYSTEM_BASIC, user, model=model,
                          max_tokens=1500, stage=2)
            d = r["data"] or {}
            rec.update({
                "ok": True, "latency_ms": r["latency_ms"], "credits": r.get("credits", 0.0),
                "tokens_in": r["tokens_in"], "tokens_out": r["tokens_out"],
                "reasoning_tokens": r.get("reasoning_tokens", 0),
                "pred_domain": d.get("primary_domain"),
                "pred_domains": d.get("secondary_domains"),
                "pred_kind": (str(d.get("content_kind") or "")).upper() or None,
                "pred_title_zh": d.get("title_zh"),
                "pred_summary": d.get("summary_one_line"),
                "pred_facts": d.get("key_facts") or [],
                "pred_topics": d.get("topics") or [],
                "pred_confidence": d.get("confidence"),
                "insufficient": bool(d.get("insufficient")),
            })
            spent += rec["credits"]
            n_ok += 1
        except AiBudgetExceeded as e:
            rec["error"] = "BUDGET: %s" % e
            append_raw(rec)
            print("  预算耗尽：", e)
            break
        except (AiCallError, Exception) as e:  # noqa: BLE001
            rec.update({"ok": False, "error": redact(str(e))[:300],
                        "latency_ms": int((time.time() - t0) * 1000)})
            n_fail += 1
        append_raw(rec)
        if i % 10 == 0:
            print("  [%s] %d/%d ok=%d fail=%d credits=%.2f (%.1fs)"
                  % (model, i, len(items), n_ok, n_fail, spent, time.time() - t_start))
    return {"model": model, "layer": "basic", "ok": n_ok, "fail": n_fail,
            "credits": round(spent, 4), "seconds": int(time.time() - t_start)}


def run_deep(model: str, items: list[dict], *, budget: float) -> dict:
    from app.analysis import prompts
    from app.analysis.client import AiBudgetExceeded, AiCallError, chat_json, redact

    done = load_done(model, "deep")
    spent = 0.0
    n_ok = n_fail = 0
    for i, item in enumerate(items, 1):
        aid = item["article_id"]
        if aid in done:
            continue
        if spent >= budget:
            break
        ctx = _ctx(item)
        ctx.update({"content_kind": item.get("ref_content_kind") or "-",
                    "primary_domain": item.get("ref_domain") or "-",
                    "rule_tier": item.get("sys_tier") or "-"})
        user = prompts.DEEP_USER.format(w_impact=20, w_novelty=20, w_evidence=15, w_long=15,
                                        w_unique=10, w_time=10, w_rel=10, **ctx)
        rec = {"model": model, "layer": "deep", "article_id": aid, "ok": False,
               "prompt_version": prompts.PROMPT_VERSION,
               "body_chars": len(item["body"] or ""), "ref_tier": item.get("ref_value_tier"),
               "ref_domain": item.get("ref_domain")}
        try:
            r = chat_json("score", prompts.SYSTEM_DEEP, user, model=model,
                          max_tokens=2200, stage=3)
            d = r["data"] or {}
            rec.update({"ok": True, "latency_ms": r["latency_ms"],
                        "credits": r.get("credits", 0.0), "tokens_in": r["tokens_in"],
                        "tokens_out": r["tokens_out"],
                        "reasoning_tokens": r.get("reasoning_tokens", 0),
                        "pred_tier": (str(d.get("value_tier_suggestion") or "")).upper()[:1],
                        "scores": {k: d.get(k) for k in
                                   ("impact_scope", "novelty", "evidence_value",
                                    "long_term_impact", "uniqueness", "timeliness",
                                    "user_relevance")},
                        "why_matters": d.get("why_matters"),
                        "quotes": d.get("evidence_quotes") or [],
                        "confidence": d.get("confidence"),
                        "needs_verification": d.get("needs_verification")})
            spent += rec["credits"]
            n_ok += 1
        except AiBudgetExceeded as e:
            rec["error"] = "BUDGET: %s" % e
            append_raw(rec)
            break
        except (AiCallError, Exception) as e:  # noqa: BLE001
            rec.update({"ok": False, "error": redact(str(e))[:300]})
            n_fail += 1
        append_raw(rec)
        print("  [%s deep] %d/%d ok=%d fail=%d credits=%.2f"
              % (model, i, len(items), n_ok, n_fail, spent))
    return {"model": model, "layer": "deep", "ok": n_ok, "fail": n_fail,
            "credits": round(spent, 4)}


# ---------------------------------------------------------------- 指标
def score_basic(recs: list[dict], items_by_id: dict[int, dict]) -> dict:
    ok = [r for r in recs if r.get("ok")]
    n_total = len(recs)
    n_fail = sum(1 for r in recs if not r.get("ok"))
    body_ok = [r for r in ok if r["body_chars"] >= 200]
    body_missing = [r for r in recs if r["body_chars"] < 200]

    dom_den = [r for r in ok if r.get("ref_domain")]
    dom_hit = sum(1 for r in dom_den if r.get("pred_domain") == r["ref_domain"])
    kind_den = [r for r in ok if r.get("ref_kind")]
    kind_hit = sum(1 for r in kind_den if (r.get("pred_kind") or "") == r["ref_kind"])

    title_den = [r for r in ok if r.get("pred_title_zh")]
    title_cjk = sum(1 for r in title_den if CJK_RE.search(r["pred_title_zh"] or ""))
    # 中文标题"数字保真"：标题里出现但原文没有的数字 = 编造
    title_num_bad = 0
    title_num_good = 0
    title_num_checked = 0
    for r in title_den:
        item = items_by_id.get(r["article_id"], {})
        src = (item.get("title") or "") + (item.get("body") or "")
        good, total = _num_fidelity(r["pred_title_zh"] or "", src)
        if total:
            title_num_checked += total
            title_num_good += good
            title_num_bad += (total - good)

    sum_den = [r for r in ok if r.get("pred_summary")]
    sum_num_bad = 0
    sum_num_good = 0
    sum_num_checked = 0
    for r in sum_den:
        item = items_by_id.get(r["article_id"], {})
        src = (item.get("title") or "") + (item.get("body") or "")
        good, total = _num_fidelity(r["pred_summary"] or "", src)
        if total:
            sum_num_checked += total
            sum_num_good += good
            sum_num_bad += (total - good)

    facts_den = [r for r in ok if r.get("pred_facts")]
    facts_total = sum(len(r["pred_facts"]) for r in facts_den)
    facts_bad = 0
    facts_num_total = 0
    facts_num_good = 0
    for r in facts_den:
        item = items_by_id.get(r["article_id"], {})
        src = (item.get("title") or "") + (item.get("body") or "")
        for f in r["pred_facts"]:
            good, total = _num_fidelity(str(f), src)
            facts_num_total += total
            facts_num_good += good
            if total and total - good:
                facts_bad += 1

    lat = [r["latency_ms"] for r in ok] or [0]
    cred = [r.get("credits") or 0 for r in ok] or [0]
    tok = [(r.get("tokens_in") or 0) + (r.get("tokens_out") or 0) for r in ok] or [0]
    reason = [r.get("reasoning_tokens") or 0 for r in ok] or [0]

    def pct(a, b):
        return round(100.0 * a / b, 1) if b else None

    return {
        "n_total": n_total, "n_ok": len(ok), "n_fail": n_fail,
        "json_ok_rate": pct(len(ok), n_total),
        "body_missing_n": len(body_missing),
        "body_ok_n": len(body_ok),
        "domain": {"hit": dom_hit, "denom": len(dom_den), "pct": pct(dom_hit, len(dom_den)),
                   "pct_body_ok": pct(sum(1 for r in dom_den if r["body_chars"] >= 200
                                          and r.get("pred_domain") == r["ref_domain"]),
                                      max(1, len([r for r in dom_den if r["body_chars"] >= 200])))},
        "content_kind": {"hit": kind_hit, "denom": len(kind_den),
                         "pct": pct(kind_hit, len(kind_den))},
        "title_zh": {"produced": len(title_den), "denom": len(ok), "pct": pct(len(title_den), len(ok)),
                     "cjk_pct": pct(title_cjk, max(1, len(title_den))),
                     "num_checked": title_num_checked, "num_fabricated": title_num_bad,
                     "num_fidelity_pct": pct(title_num_good, max(1, title_num_checked))},
        "summary": {"produced": len(sum_den), "pct": pct(len(sum_den), len(ok)),
                    "num_checked": sum_num_checked, "num_fabricated": sum_num_bad,
                    "num_fidelity_pct": pct(sum_num_good, max(1, sum_num_checked))},
        "key_facts": {"rows_with_facts": len(facts_den), "facts_total": facts_total,
                      "facts_with_unverified_numbers": facts_bad,
                      "num_tokens": facts_num_total,
                      "num_fidelity_pct": pct(facts_num_good, max(1, facts_num_total))},
        "latency_ms_p50": int(statistics.median(lat)),
        "latency_ms_p95": int(sorted(lat)[max(0, int(len(lat) * 0.95) - 1)]),
        "credits_total": round(sum(cred), 4),
        "credits_per_article": round(statistics.mean(cred), 4) if cred else 0,
        "tokens_per_article": int(statistics.mean(tok)) if tok else 0,
        "reasoning_tokens_per_article": int(statistics.mean(reason)) if reason else 0,
        "errors_sample": [r.get("error") for r in recs if not r.get("ok")][:5],
    }


def score_deep(recs: list[dict]) -> dict:
    ok = [r for r in recs if r.get("ok")]
    near = {("S", "A"), ("A", "S"), ("B", "C"), ("C", "B"), ("C", "D"), ("D", "C")}
    strict = sum(1 for r in ok if r.get("pred_tier") and r["pred_tier"] == r.get("ref_tier"))
    adj = sum(1 for r in ok
              if r.get("pred_tier") == r.get("ref_tier")
              or (r.get("pred_tier"), r.get("ref_tier")) in near)
    # 引用是否真在原文里
    quote_hits = quote_total = 0
    for r in ok:
        body = (r.get("body_snapshot") or "")
        for q in (r.get("quotes") or []):
            quote_total += 1
            key = str(q)[:24]
            if key and key in body:
                quote_hits += 1
    lat = [r["latency_ms"] for r in ok] or [0]
    cred = [r.get("credits") or 0 for r in ok] or [0]
    return {
        "n_total": len(recs), "n_ok": len(ok),
        "tier_strict": {"hit": strict, "denom": len(ok),
                        "pct": round(100.0 * strict / len(ok), 1) if ok else None},
        "tier_adjacent": {"hit": adj, "denom": len(ok),
                          "pct": round(100.0 * adj / len(ok), 1) if ok else None},
        "quote_grounding": {"hit": quote_hits, "denom": quote_total,
                            "pct": round(100.0 * quote_hits / quote_total, 1) if quote_total else None},
        "latency_ms_p50": int(statistics.median(lat)),
        "credits_per_article": round(statistics.mean(cred), 4) if cred else 0,
        "errors_sample": [r.get("error") for r in recs if not r.get("ok")][:5],
    }


def report() -> dict:
    files = all_raw_files()
    if not files:
        print("没有原始结果：", RAW)
        return {}
    recs: list[dict] = []
    for path in files:
        with path.open(encoding="utf-8") as f:
            for line in f:
                try:
                    recs.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    items = build_items()
    items_by_id = {i["article_id"]: i for i in items}
    # deep 记录需要正文快照才能核对引用
    for r in recs:
        if r.get("layer") == "deep" and not r.get("body_snapshot"):
            r["body_snapshot"] = (items_by_id.get(r["article_id"], {}).get("body") or "")[:4000]

    out: dict = {"generated_at": datetime.now(timezone.utc).isoformat(),
                 "benchmark_set": str(BENCH), "raw_records": len(recs), "models": {}}
    by_model: dict[str, dict[str, list]] = {}
    for r in recs:
        by_model.setdefault(r["model"], {}).setdefault(r["layer"], []).append(r)
    for model, layers in sorted(by_model.items()):
        m: dict = {}
        if layers.get("basic"):
            # 同一 (article, layer) 只保留最后一条（覆盖重试）
            uniq = {}
            for r in layers["basic"]:
                uniq[r["article_id"]] = r
            m["basic"] = score_basic(list(uniq.values()), items_by_id)
        if layers.get("deep"):
            uniq = {}
            for r in layers["deep"]:
                uniq[r["article_id"]] = r
            m["deep"] = score_deep(list(uniq.values()))
        out["models"][model] = m

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "ai_benchmark_summary.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    print("=" * 96)
    print("真实模型评测（冻结 200 条评测集，参考答案未修改）")
    print("=" * 96)
    for model, m in out["models"].items():
        b = m.get("basic")
        if b:
            print("\n%s  [基础层 L2]" % model)
            print("  成功/总数          : %d/%d（JSON 合法率 %s%%）失败 %d"
                  % (b["n_ok"], b["n_total"], b["json_ok_rate"], b["n_fail"]))
            print("  领域一级准确率     : %s%%（%d/%d）"
                  % (b["domain"]["pct"], b["domain"]["hit"], b["domain"]["denom"]))
            print("  内容类型准确率     : %s%%（%d/%d）"
                  % (b["content_kind"]["pct"], b["content_kind"]["hit"], b["content_kind"]["denom"]))
            print("  中文标题产出率     : %s%%（%d/%d），其中含汉字 %s%%"
                  % (b["title_zh"]["pct"], b["title_zh"]["produced"], b["title_zh"]["denom"],
                     b["title_zh"]["cjk_pct"]))
            print("  标题数字保真度     : %s%%（校验 %d 个数字，无法追溯 %d 个）"
                  % (b["title_zh"]["num_fidelity_pct"], b["title_zh"]["num_checked"],
                     b["title_zh"]["num_fabricated"]))
            print("  摘要产出率         : %s%%（%d/%d）"
                  % (b["summary"]["pct"], b["summary"]["produced"], b["n_ok"]))
            print("  摘要数字保真度     : %s%%（校验 %d 个数字）"
                  % (b["summary"]["num_fidelity_pct"], b["summary"]["num_checked"]))
            print("  关键事实数字校验   : %s%%（%d 条事实，%d 条含无法追溯的数字）"
                  % (b["key_facts"]["num_fidelity_pct"], b["key_facts"]["facts_total"],
                     b["key_facts"]["facts_with_unverified_numbers"]))
            print("  时延 P50/P95       : %d / %d ms" % (b["latency_ms_p50"], b["latency_ms_p95"]))
            print("  成本               : %.2f credits 合计，%.3f credits/篇，%d tokens/篇"
                  % (b["credits_total"], b["credits_per_article"], b["tokens_per_article"]))
            print("  正文缺失样本       : %d 条（仍计入全部指标分母）" % b["body_missing_n"])
        d = m.get("deep")
        if d:
            print("\n%s  [深度层 L3]" % model)
            print("  成功/总数          : %d/%d" % (d["n_ok"], d["n_total"]))
            print("  层级严格/相邻      : %s%% / %s%%"
                  % (d["tier_strict"]["pct"], d["tier_adjacent"]["pct"]))
            print("  引用可核对         : %s%%（%d/%d）"
                  % (d["quote_grounding"]["pct"], d["quote_grounding"]["hit"],
                     d["quote_grounding"]["denom"]))
            print("  时延 P50 / 成本    : %d ms / %.3f credits/篇"
                  % (d["latency_ms_p50"], d["credits_per_article"]))
    print("\n汇总：", OUT / "ai_benchmark_summary.json")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="")
    ap.add_argument("--layer", default="basic", choices=["basic", "deep"])
    ap.add_argument("--ids", default="")
    ap.add_argument("--budget", type=float, default=120.0, help="每个模型的 credit 上限")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--raw", default="", help="原始结果文件名（并发跑多模型时用）")
    ap.add_argument("--strict-version", action="store_true",
                    help="旧记录缺少 prompt_version 时视为未完成（换提示词后重跑用）")
    a = ap.parse_args()
    global STRICT_VERSION
    STRICT_VERSION = a.strict_version
    global RAW
    if a.raw:
        RAW = OUT / a.raw
    if a.report or not a.models:
        report()
        if not a.models:
            return 0
    ids = [int(x) for x in a.ids.split(",") if x.strip()] if a.ids else None
    items = build_items(ids)
    print("评测样本：%d 条（冻结集全量）" % len(items))
    for model in [m.strip() for m in a.models.split(",") if m.strip()]:
        print("\n=== %s / %s ===" % (model, a.layer))
        if a.layer == "basic":
            print(json.dumps(run_basic(model, items, budget=a.budget), ensure_ascii=False))
        else:
            print(json.dumps(run_deep(model, items, budget=a.budget), ensure_ascii=False))
    report()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
