"""
report.py — 把 JSONL 实验记录聚合成可引用的统计与 Markdown 表格。

聚合维度（报告 02/03 直接使用）：
  * 五级判定通过数与比例
  * 按领域分类、按接入方式、按实测格式
  * 失败阶段分布与原因 Top-N
  * 正文提取字符数分布、发布日期可得率
  * 请求耗时 / 字节量 / 重定向情况
"""
from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path


def load_records(path: str | Path) -> list[dict]:
    recs: list[dict] = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                recs.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return recs


def _pct(a: int, b: int) -> str:
    return "%.2f%%" % (100.0 * a / b) if b else "n/a"


def summarize(recs: list[dict]) -> dict:
    n = len(recs)
    lv_keys = ("official_entry_reachable", "endpoint_reachable", "sample_obtained", "sample_parsed")
    levels = {k: sum(1 for r in recs if r.get("levels", {}).get(k)) for k in lv_keys}

    by_cat: dict[str, dict] = defaultdict(lambda: {"total": 0, "sample_parsed": 0, "sample_obtained": 0})
    for r in recs:
        c = r.get("domain_category") or "unknown"
        by_cat[c]["total"] += 1
        by_cat[c]["sample_obtained"] += 1 if r.get("levels", {}).get("sample_obtained") else 0
        by_cat[c]["sample_parsed"] += 1 if r.get("levels", {}).get("sample_parsed") else 0

    by_kind: dict[str, dict] = defaultdict(lambda: {"total": 0, "sample_parsed": 0})
    for r in recs:
        k = r.get("endpoint_kind_expected") or "unknown"
        by_kind[k]["total"] += 1
        by_kind[k]["sample_parsed"] += 1 if r.get("levels", {}).get("sample_parsed") else 0

    observed_fmt = Counter((r.get("detect") or {}).get("format") or "n/a" for r in recs)
    failures = Counter()
    for r in recs:
        f = r.get("failure")
        if f and f.get("stage"):
            failures["%s/%s" % (f["stage"], f.get("reason"))] += 1

    elapsed = [r["request"]["elapsed_ms"] for r in recs
               if isinstance(r.get("request"), dict) and r["request"].get("elapsed_ms") is not None]
    bytes_ = [r["request"]["bytes_received"] for r in recs
              if isinstance(r.get("request"), dict) and r["request"].get("bytes_received")]
    redirects = sum(1 for r in recs
                    if isinstance(r.get("request"), dict) and r["request"].get("redirect_chain"))

    date_ok = 0
    text_chars: list[int] = []
    for r in recs:
        d = (r.get("detail") or {}).get("date") or {}
        if d.get("date"):
            date_ok += 1
        tc = (r.get("detail") or {}).get("text_chars")
        if isinstance(tc, int):
            text_chars.append(tc)

    classes = Counter(r.get("capability_class") or "unknown" for r in recs)

    return {
        "total": n,
        "levels": {k: {"count": v, "ratio": _pct(v, n)} for k, v in levels.items()},
        "by_category": {k: dict(v, parsed_ratio=_pct(v["sample_parsed"], v["total"]))
                        for k, v in sorted(by_cat.items())},
        "by_endpoint_kind": {k: dict(v, parsed_ratio=_pct(v["sample_parsed"], v["total"]))
                             for k, v in sorted(by_kind.items())},
        "observed_format": dict(observed_fmt.most_common()),
        "failure_stages": dict(failures.most_common(20)),
        "latency_ms": {
            "n": len(elapsed),
            "median": statistics.median(elapsed) if elapsed else None,
            "p90": (sorted(elapsed)[int(len(elapsed) * 0.9)] if elapsed else None),
            "max": max(elapsed) if elapsed else None,
        },
        "bytes": {
            "n": len(bytes_),
            "median": statistics.median(bytes_) if bytes_ else None,
            "max": max(bytes_) if bytes_ else None,
            "total": sum(bytes_) if bytes_ else 0,
        },
        "redirected_sources": redirects,
        "detail_date_available": {"count": date_ok, "ratio": _pct(date_ok, n)},
        "detail_text_chars": {
            "n": len(text_chars),
            "median": statistics.median(text_chars) if text_chars else None,
            "min": min(text_chars) if text_chars else None,
            "max": max(text_chars) if text_chars else None,
            "gte_300": sum(1 for c in text_chars if c >= 300),
            "gte_1000": sum(1 for c in text_chars if c >= 1000),
        },
        "capability_class": dict(classes.most_common()),
        "policy_blocked": sum(1 for r in recs if r.get("policy_blocked")),
    }


def write_csv(recs: list[dict], path: str | Path) -> None:
    import csv

    cols = [
        ("candidate_id", lambda r: r.get("candidate_id")),
        ("display_name", lambda r: r.get("display_name")),
        ("organization", lambda r: r.get("organization")),
        ("publisher", lambda r: r.get("publisher")),
        ("country", lambda r: r.get("country")),
        ("domain_category", lambda r: r.get("domain_category")),
        ("endpoint", lambda r: r.get("endpoint")),
        ("endpoint_kind_expected", lambda r: r.get("endpoint_kind_expected")),
        ("http_status", lambda r: (r.get("request") or {}).get("status")),
        ("observed_format", lambda r: (r.get("detect") or {}).get("format")),
        ("entry_reachable", lambda r: r.get("levels", {}).get("official_entry_reachable")),
        ("endpoint_reachable", lambda r: r.get("levels", {}).get("endpoint_reachable")),
        ("sample_obtained", lambda r: r.get("levels", {}).get("sample_obtained")),
        ("sample_parsed", lambda r: r.get("levels", {}).get("sample_parsed")),
        ("lts_stable", lambda r: r.get("levels", {}).get("lts_stable")),
        ("item_count", lambda r: _item_count(r)),
        ("detail_text_chars", lambda r: (r.get("detail") or {}).get("text_chars")),
        ("detail_date", lambda r: ((r.get("detail") or {}).get("date") or {}).get("date")),
        ("detail_date_source", lambda r: ((r.get("detail") or {}).get("date") or {}).get("source")),
        ("failure_stage", lambda r: (r.get("failure") or {}).get("stage")),
        ("failure_reason", lambda r: (r.get("failure") or {}).get("reason")),
        ("capability_score", lambda r: r.get("capability_score")),
        ("capability_class", lambda r: r.get("capability_class")),
        ("recommended_strategy", lambda r: r.get("recommended_strategy")),
        ("robots_status", lambda r: (r.get("robots") or {}).get("status")),
        ("elapsed_ms", lambda r: (r.get("request") or {}).get("elapsed_ms")),
        ("bytes", lambda r: (r.get("request") or {}).get("bytes_received")),
        ("tested_at", lambda r: r.get("tested_at")),
        ("reproducible", lambda r: r.get("reproducible")),
    ]
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow([c[0] for c in cols])
        for r in recs:
            w.writerow(["" if (v := f(r)) is None else v for _, f in cols])


def _item_count(r: dict) -> int | None:
    p = r.get("parse") or {}
    if p.get("kind") == "feed":
        return p.get("entry_count")
    if p.get("kind") == "json":
        return (p.get("record_array") or {}).get("count")
    if p.get("kind") == "sitemap":
        return p.get("url_count") or p.get("child_count")
    if p.get("kind") == "html":
        return p.get("list_link_count")
    if p.get("kind") == "csv":
        return p.get("rows_sampled")
    return None


def _safe_date(r: dict) -> str:
    d = ((r.get("detail") or {}).get("date") or {}).get("date")
    return (d or "-")[:10] or "-"


def markdown_table(recs: list[dict], limit: int = 200) -> str:
    head = ("| 来源 | 机构 | 领域 | 入口类型 | HTTP | 实测格式 | 条目 | 正文长度 | 日期 | 判定 | 建议策略 |\n"
            "|---|---|---|---|---|---|---|---|---|---|---|\n")
    rows = []
    for r in recs[:limit]:
        rows.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            (r.get("display_name") or "")[:28],
            (r.get("organization") or "")[:18],
            r.get("domain_category") or "",
            r.get("endpoint_kind_expected") or "",
            (r.get("request") or {}).get("status") or "ERR",
            (r.get("detect") or {}).get("format") or "-",
            _item_count(r) if _item_count(r) is not None else "-",
            (r.get("detail") or {}).get("text_chars") or "-",
            _safe_date(r),
            r.get("capability_class") or "-",
            (r.get("recommended_strategy") or "")[:60].replace("|", "/"),
        ))
    return head + "\n".join(rows) + "\n"
