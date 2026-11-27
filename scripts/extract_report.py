#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
extract_report.py —— v0.2.1 正文提取专项：失败原因统计 + 真实回测

两个子命令（都只读库 + 真实联网抓取，结果写 evidence/v0.2.1/）：

  python scripts/extract_report.py analyze  --probe 120
      # 对 extraction_status in ('partial','failed') 的文章做失败原因分类：
      #   静态规则分类（全量）+ 抽样联网探测（把"未抓取/JS/付费墙/PDF/网络不通"分清楚）
      #   → evidence/v0.2.1/extraction_failure_analysis.json

  python scripts/extract_report.py backtest --limit 120 [--apply]
      # 从库里挑 N 条 partial/failed（优先 value_tier A>B>C>U 且 published_at 最新），
      # 用新分层策略重新抓原页并重跑提取，输出 before/after：
      #   ok/partial/failed 数量变化、按原因变化、平均正文字符数、逐条改动（--apply 时写回）
      #   → evidence/v0.2.1/extraction_improvement.json

合规/边界：
  * 抓取一律走 app.collectors.http.fetcher()（沿用 SSRF 校验、限速、大小上限）；
  * 命中付费墙/登录/验证码 → skipped，不绕过；
  * 网络不可达（DNS/超时/HTTP 错误）与"我们的解析问题"分开记录；
  * 默认**不写库**；--apply 才回写，并且每一条都记录 before/after。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.collectors.http import FetchError, fetcher            # noqa: E402
from app.config import settings                                 # noqa: E402
from app.db import raw_connect                                  # noqa: E402
from app.processing import extract as ex                        # noqa: E402
from app.processing.text import content_hash, page_diagnose      # noqa: E402

EVID = ROOT / "evidence" / "v0.2.1"
DATA_EXTS = (".pdf", ".xlsx", ".xls", ".csv", ".zip", ".json", ".xml", ".txt",
             ".doc", ".docx", ".ppt", ".pptx", ".gz", ".tar", ".nc", ".h5", ".ipynb")
NON_ARTICLE_KINDS = {"DATASET", "数据集", "数据统计", "软件", "代码", "图像", "视频"}
# 数据集/统计记录站（落地页只有记录描述，没有 prose 全文）
DATASET_HOSTS = ("zenodo.org", "www.gbif.org", "nakala.fr", "figshare.com", "rs.figshare.com",
                 "doi.nilu.no", "data.bis.org", "data.ecb.europa.eu", "api.datacite.org")

# 任务书要求的失败原因分类（机器码 → 中文）
REASONS = {
    "rss_summary_only": "RSS 只有摘要",
    "api_summary_meta": "API 只返回摘要或元数据",
    "fetch_network": "正文页抓取失败(网络)",
    "parse_fail": "页面解析失败",
    "js_render": "动态渲染(JS)",
    "pdf": "PDF",
    "paywall_login": "登录、付费或站点阻断(401/403)",
    "site_changed": "页面结构变化",
    "body_misdetect": "正文识别不准",
    "no_article": "本身无传统正文",
    "other": "其他",
}
TIER_RANK = {"S": 0, "A": 1, "B": 2, "C": 3, "U": 4, "D": 5}


# --------------------------------------------------------------------------- #
# 数据访问
# --------------------------------------------------------------------------- #
def load_rows(statuses=("partial", "failed")) -> list[dict]:
    con = raw_connect()
    try:
        q = """
        select a.article_id, a.ep_id, a.original_url, a.published_at, a.value_tier,
               a.content_type, a.extraction_status, a.source_metadata, a.clean_content,
               a.original_title, e.kind as ep_kind, e.url as ep_url, e.domain as ep_domain,
               e.access as ep_access, e.pub_name
        from articles a left join endpoint e on e.ep_id = a.ep_id
        where a.extraction_status in (%s)
        """ % ",".join("?" * len(statuses))
        rows = []
        for r in con.execute(q, tuple(statuses)):
            d = dict(r)
            try:
                d["sm"] = json.loads(d.get("source_metadata") or "{}")
            except json.JSONDecodeError:
                d["sm"] = {}
            d["clean_len"] = len(d.get("clean_content") or "")
            rows.append(d)
        return rows
    finally:
        con.close()


def db_status_counts() -> dict:
    con = raw_connect()
    try:
        cur = con.execute("select extraction_status, count(*) from articles group by 1")
        counts = {k: v for k, v in cur.fetchall()}
        total = sum(counts.values())
        return {"counts": counts, "total": total,
                "ok_rate": round(counts.get("ok", 0) / max(1, total) * 100, 2)}
    finally:
        con.close()


def url_ext(url: str) -> str:
    path = urlparse(url or "").path.lower()
    for e in DATA_EXTS:
        if path.endswith(e):
            return e
    return ""


def is_dataset_like(row: dict) -> bool:
    """数据集/统计记录页判定：内容类型为数据集，或 URL 落在数据集记录站。"""
    sm = row.get("sm") or {}
    kind = str((sm.get("value_detail") or {}).get("content_kind")
               or sm.get("resource_type") or row.get("content_type") or "").upper()
    host = (urlparse(row.get("original_url") or "").hostname or "").lower()
    if kind in {k.upper() for k in NON_ARTICLE_KINDS}:
        return True
    return any(host == h or host.endswith("." + h) for h in DATASET_HOSTS)


# --------------------------------------------------------------------------- #
# 失败原因：静态规则分类（不联网，覆盖全部样本）
# --------------------------------------------------------------------------- #
def static_reason(row: dict) -> tuple[str, str]:
    """返回 (reason_code, 说明)。仅用库内证据，不代表最终结论（可能需联网探测）。"""
    url = row.get("original_url") or ""
    ext = url_ext(url)
    sm = row.get("sm") or {}
    kind = (row.get("ep_kind") or "").lower()
    content_kind = (sm.get("value_detail") or {}).get("content_kind") \
        or sm.get("resource_type") or row.get("content_type") or ""
    if ext == ".pdf":
        return "pdf", "URL 即 PDF，采集时未做 PDF 文本提取"
    if ext and ext != ".pdf":
        return "no_article", "URL 是数据/文件下载(%s)，没有传统正文" % ext
    if str(content_kind) in NON_ARTICLE_KINDS and kind == "api":
        return "no_article", "API 条目是数据集/统计类(%s)，本身无 prose 正文" % content_kind
    if kind == "rss":
        return "rss_summary_only", "RSS 条目只带摘要(%d字)，未抓正文页" % row["clean_len"]
    if kind == "api":
        return "api_summary_meta", "API 只给摘要/元数据(%d字)，未抓落地页" % row["clean_len"]
    if kind == "listing":
        return "parse_fail", "列表页条目，正文页未抓取/未解析"
    return "other", "来源类型未知(%s)" % (kind or "?")


# --------------------------------------------------------------------------- #
# 失败原因：联网探测（抽样，得出"真实原因"）
# --------------------------------------------------------------------------- #
def probe_row(row: dict, f) -> dict:
    """抓原页并用新策略重跑，返回该条的探测结论。"""
    url = row["original_url"]
    out = {"article_id": row["article_id"], "ep_id": row["ep_id"], "url": url,
           "ep_kind": row["ep_kind"], "before_len": row["clean_len"],
           "before_status": row["extraction_status"],
           "before_preview": (row.get("clean_content") or "")[:200],
           "title": row.get("original_title") or "",
           "tier": row["value_tier"], "published_at": row["published_at"]}
    t0 = time.time()
    try:
        res = f.get(url)
    except FetchError as e:
        out.update(probe="fetch_error", fetch_error=e.error_type,
                   reason="fetch_network" if e.error_type in ("DNS", "TIMEOUT", "NETWORK",
                                                              "TOO_LARGE") else "other",
                   detail=e.message[:160], elapsed_ms=int((time.time() - t0) * 1000))
        return out
    except Exception as e:  # noqa: BLE001
        out.update(probe="fetch_error", fetch_error="PY", reason="other",
                   detail=str(e)[:160], elapsed_ms=int((time.time() - t0) * 1000))
        return out
    ctype = (res.headers.get("content-type") or "").lower()
    out.update(http_status=res.status, content_type=ctype[:60],
               bytes=len(res.content), elapsed_ms=int((time.time() - t0) * 1000))
    if res.status in (401, 402, 403, 407, 451):
        out.update(probe="http_blocked", reason="paywall_login", detail="HTTP %s" % res.status)
        return out
    if res.status >= 400:
        out.update(probe="http_error", reason="fetch_network", detail="HTTP %s" % res.status)
        return out
    if ctype.startswith("application/pdf") or url_ext(url) == ".pdf":
        text, note = ex.extract_pdf_text(res.content)
        resx = ex.extract_article(url=url, html="", pdf_bytes=res.content, ep_id=row["ep_id"])
        out.update(probe="pdf", reason="pdf",
                   detail=(note or "")[:120] + (" extract=%d字" % len(text) if text else ""),
                   after_status=resx.status, after_method=resx.method,
                   after_len=len(resx.content), after_note=(resx.note or "")[:200],
                   after_code=resx.code)
        out["_content"] = resx.content
        return out
    if ctype and not any(t in ctype for t in ("html", "xml", "text/plain")):
        out.update(probe="non_text", reason="no_article",
                   detail="内容类型不是 HTML：%s" % ctype[:60])
        return out

    html = res.text
    diag = page_diagnose(html)
    out["diag"] = {k: diag.get(k) for k in ("bytes", "text_chars", "text_ratio",
                                            "script_count", "js_shell", "js_likely",
                                            "jsonld", "has_article_tag", "barrier")}
    resx = ex.extract_article(url=url, html=html, ep_id=row["ep_id"],
                              fallback_summary=row.get("clean_content") or "",
                              title_hint=row.get("original_title"),
                              dataset_like=is_dataset_like(row))
    out.update(after_status=resx.status, after_method=resx.method, after_len=len(resx.content),
               after_note=(resx.note or "")[:200], after_code=resx.code,
               after_preview=resx.content[:240],
               quality=resx.quality[:3], trace=resx.trace)
    out["_content"] = resx.content
    if resx.status == "ok":
        # 页面本身可提取 → 失败根因是"没抓正文页/只存了摘要"
        base = static_reason(row)[0]
        out.update(probe="extractable_now",
                   reason=base if base in ("rss_summary_only", "api_summary_meta", "no_article")
                   else "rss_summary_only")
        return out
    if resx.status == "skipped":
        out.update(probe="blocked", reason="paywall_login")
        return out
    if is_dataset_like(row) and resx.content:
        out.update(probe="dataset_record", reason="no_article")
        return out
    # 抓到了但没提取出合格正文
    if diag.get("js_likely"):
        out.update(probe="js_shell", reason="js_render")
    elif resx.content:
        out.update(probe="thin_or_wrong", reason="body_misdetect")
    elif str(resx.code or "").startswith("pdf"):
        out.update(probe="pdf_no_text", reason="pdf")
    else:
        out.update(probe="parse_empty", reason="parse_fail")
    return out


def pick_for_probe(rows: list[dict], limit: int) -> list[dict]:
    """按端点分层抽样：每个端点最多 3 条，优先最近发布，端点按失败数降序。"""
    by_ep: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_ep[r["ep_id"] or "?"].append(r)
    for v in by_ep.values():
        v.sort(key=lambda r: (r.get("published_at") or ""), reverse=True)
    order = sorted(by_ep.items(), key=lambda kv: -len(kv[1]))
    picked: list[dict] = []
    round_i = 0
    while len(picked) < limit and round_i < 3:
        for _ep, items in order:
            if round_i < len(items):
                picked.append(items[round_i])
                if len(picked) >= limit:
                    break
        round_i += 1
    return picked


# --------------------------------------------------------------------------- #
# analyze
# --------------------------------------------------------------------------- #
def cmd_analyze(args) -> int:
    rows = load_rows()
    base = db_status_counts()
    static_counts = Counter()
    static_examples: dict[str, list[str]] = defaultdict(list)
    for r in rows:
        code, why = static_reason(r)
        r["_static_reason"] = code
        r["_static_why"] = why
        static_counts[code] += 1
        if len(static_examples[code]) < 3:
            static_examples[code].append({"article_id": r["article_id"], "ep_id": r["ep_id"],
                                          "url": r["original_url"], "why": why})

    probe_results: list[dict] = []
    if args.probe > 0:
        sample = pick_for_probe(rows, args.probe)
        f = fetcher()
        print("[analyze] 联网探测 %d 条（真实抓取，遵守限速）..." % len(sample), flush=True)
        for i, r in enumerate(sample, 1):
            pr = probe_row(r, f)
            pr["static_reason"] = r["_static_reason"]
            probe_results.append(pr)
            if i % 20 == 0:
                print("   ... %d/%d" % (i, len(sample)), flush=True)
        f.close()

    probe_counts = Counter(p.get("reason", "other") for p in probe_results)
    probe_examples: dict[str, list[dict]] = defaultdict(list)
    for p in probe_results:
        code = p.get("reason", "other")
        if len(probe_examples[code]) < 3:
            probe_examples[code].append({"article_id": p["article_id"], "ep_id": p["ep_id"],
                                         "url": p["url"], "probe": p.get("probe"),
                                         "detail": (p.get("detail") or p.get("after_note") or "")[:160]})
    extractable_now = [p for p in probe_results if p.get("probe") == "extractable_now"]
    after_ok_in_probe = [p for p in probe_results if p.get("after_status") == "ok"]

    # 全量口径：用"探测得到的端点级原因"回填静态未定项（保守：只回填该端点所有样本都同因的）
    ep_reasons: dict[str, Counter] = defaultdict(Counter)
    for p in probe_results:
        ep_reasons[p["ep_id"]][p.get("reason", "other")] += 1
    full_counts = Counter()
    full_examples: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        code = r["_static_reason"]
        ep_cnt = ep_reasons.get(r["ep_id"])
        if ep_cnt:
            top, n = ep_cnt.most_common(1)[0]
            if n / max(1, sum(ep_cnt.values())) >= 0.6:      # 端点内多数一致 → 用探测结论
                code = top
        full_counts[code] += 1
        if len(full_examples[code]) < 3:
            full_examples[code].append({"article_id": r["article_id"], "ep_id": r["ep_id"],
                                        "url": r["original_url"],
                                        "why": r["_static_why"]})

    # 端点级待办（谁最值得做专用适配器）
    ep_stats: dict[str, dict] = {}
    for r in rows:
        k = r["ep_id"] or "?"
        d = ep_stats.setdefault(k, {"ep_id": k, "ep_url": r["ep_url"], "pub_name": r["pub_name"],
                                    "kind": r["ep_kind"], "failing": 0, "sample_url": r["original_url"],
                                    "reasons": Counter(),
                                    "probed_ok": 0, "probed": 0})
        d["failing"] += 1
        d["reasons"][r["_static_reason"]] += 1
    for p in probe_results:
        d = ep_stats.get(p["ep_id"])
        if not d:
            continue
        d["probed"] += 1
        if p.get("after_status") == "ok":
            d["probed_ok"] += 1
        if p.get("probe") in ("js_shell", "parse_empty", "thin_or_wrong", "pdf"):
            d["sample_url"] = p["url"]
    ep_list = sorted(ep_stats.values(), key=lambda d: -d["failing"])[:40]
    for d in ep_list:
        d["reasons"] = dict(d["reasons"].most_common())

    # 交叉表：静态原因 × 探测结论（回答"这 631 条 RSS 摘要到底是不是真的救不回来"）
    cross: dict[str, Counter] = defaultdict(Counter)
    for p in probe_results:
        cross[p["static_reason"]][p.get("probe", "?")] += 1
    cross_tab = {REASONS.get(k, k): dict(v.most_common()) for k, v in cross.items()}
    root_cause = []
    for code in ("rss_summary_only", "api_summary_meta", "parse_fail", "other"):
        sub = [p for p in probe_results if p["static_reason"] == code]
        if not sub:
            continue
        okn = sum(1 for p in sub if p.get("probe") == "extractable_now")
        root_cause.append({
            "static_reason": REASONS[code],
            "probed": len(sub),
            "page_extractable_now": okn,
            "conclusion": ("根因在采集流程：页面可提取，但当时只落了 feed/API 摘要（正文页未抓或受限）"
                           if okn / len(sub) >= 0.6 else
                           "根因在站点/页面本身：多数样本即使重抓也拿不到合格正文"),
        })

    out = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "db_baseline": base,
        "scope": {"partial": base["counts"].get("partial", 0),
                  "failed": base["counts"].get("failed", 0),
                  "total_samples": len(rows)},
        "reason_dictionary": REASONS,
        "method": {
            "static": "只用库内证据（ep.kind / URL 扩展名 / content_kind / clean_content 长度）规则分类，覆盖全部 809 条",
            "probe": ("按端点分层抽样后真实抓取原页并用新分层策略重跑；"
                      "probe=extractable_now 表示页面现在就能提取，失败根因属于采集流程（只存了摘要/没抓正文页），"
                      "而不是页面不可提取"),
            "full_estimate": ("全量口径 = 静态分类，若某端点探测样本中 ≥60% 落在同一原因，则该端点全部样本按该原因计"
                              "（端点级多数一致才回填，避免过度外推）"),
        },
        "probe": {
            "sample_size": len(probe_results),
            "counts": dict(probe_counts.most_common()),
            "counts_labeled": {REASONS.get(k, k): v for k, v in probe_counts.most_common()},
            "extractable_now": len(extractable_now),
            "after_status_ok_in_probe": len(after_ok_in_probe),
            "examples": {REASONS.get(k, k): v for k, v in probe_examples.items()},
        },
        "static_counts": dict(static_counts.most_common()),
        "static_counts_labeled": {REASONS.get(k, k): v for k, v in static_counts.most_common()},
        "static_examples": static_examples,
        "full_counts": dict(full_counts.most_common()),
        "full_counts_labeled": {REASONS.get(k, k): v for k, v in full_counts.most_common()},
        "full_examples": {REASONS.get(k, k): v for k, v in full_examples.items()},
        "cross_tab_static_x_probe": cross_tab,
        "root_cause_summary": root_cause,
        "endpoints": ep_list,
        "probe_detail": [{k: v for k, v in p.items() if k != "_content"} for p in probe_results],
        "env": {"pdf_backend": _pdf_backend_name(),
                "trafilatura": _traf_ver(),
                "network_ok_in_probe": sum(1 for p in probe_results
                                           if p.get("probe") != "fetch_error")},
    }
    EVID.mkdir(parents=True, exist_ok=True)
    path = EVID / "extraction_failure_analysis.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[analyze] 写出 %s" % path)
    print(json.dumps({"static": out["static_counts_labeled"],
                      "probe": out["probe"]["counts_labeled"],
                      "probe_sample": out["probe"]["sample_size"],
                      "extractable_now": out["probe"]["extractable_now"]},
                     ensure_ascii=False, indent=1))
    return 0


def _pdf_backend_name():
    from app.processing.text import pdf_backend
    return pdf_backend()


def _traf_ver():
    try:
        import trafilatura
        return getattr(trafilatura, "__version__", "?")
    except Exception:  # noqa: BLE001
        return None


# --------------------------------------------------------------------------- #
# backtest
# --------------------------------------------------------------------------- #
def pick_for_backtest(rows: list[dict], limit: int) -> list[dict]:
    """质量优先：value_tier A>B>C>U>D，其次 published_at 最新。"""
    def key(r):
        tier = TIER_RANK.get((r.get("value_tier") or "U").upper(), 9)
        pub = r.get("published_at") or ""
        return (tier, "" if pub else "~", _neg(pub))
    return sorted(rows, key=key)[:limit]


def _neg(s: str) -> str:
    """把时间字符串变成"越大越靠前"的可比较键"""
    return "".join(chr(0x10FFFF - ord(c)) for c in str(s))


def cmd_backtest(args) -> int:
    rows = load_rows()
    base = db_status_counts()
    sample = pick_for_backtest(rows, args.limit)
    print("[backtest] 选中 %d 条（tier 优先 + 最新发布）；库内基线 ok=%d/%d (%.1f%%)"
          % (len(sample), base["counts"].get("ok", 0), base["total"], base["ok_rate"]), flush=True)

    f = fetcher()
    records: list[dict] = []
    t_start = time.time()
    for i, r in enumerate(sample, 1):
        pr = probe_row(r, f)
        pr["before_status"] = r["extraction_status"]
        pr["before_method"] = (r.get("sm") or {}).get("extract_method")
        pr["before_note"] = (r.get("sm") or {}).get("extract_note")
        pr["static_reason"] = static_reason(r)[0]
        records.append(pr)
        if i % 20 == 0:
            print("   ... %d/%d（%.0fs）" % (i, len(sample), time.time() - t_start), flush=True)
    f.close()

    def bucket(rec):
        return rec.get("after_status") or "failed"

    before = Counter(r["before_status"] for r in records)
    after = Counter(bucket(r) for r in records)
    method_counts = Counter(r.get("after_method") or "none" for r in records)
    reason_before = Counter(r["static_reason"] for r in records)
    reason_after = Counter(r.get("reason", "other") for r in records)
    # 按原因看变化
    by_reason = {}
    for code in REASONS:
        sub = [r for r in records if r["static_reason"] == code]
        if not sub:
            continue
        by_reason[code] = {
            "label": REASONS[code],
            "n": len(sub),
            "before_status": dict(Counter(r["before_status"] for r in sub)),
            "after_status": dict(Counter(bucket(r) for r in sub)),
            "became_ok": sum(1 for r in sub if bucket(r) == "ok"),
            "avg_before_chars": int(sum(r["before_len"] for r in sub) / len(sub)),
            "avg_after_chars": int(sum(r.get("after_len", 0) for r in sub) / len(sub)),
        }
    ok_recs = [r for r in records if bucket(r) == "ok"]
    all_after_len = [r.get("after_len", 0) for r in records]
    avg_before = int(sum(r["before_len"] for r in records) / max(1, len(records)))
    avg_after = int(sum(all_after_len) / max(1, len(records)))

    # 每种策略的真实成功率：被尝试次数 / 通过质量判定次数 / 最终被采用次数
    layer_stats: dict[str, dict] = {}
    for r in records:
        for t in (r.get("trace") or []):
            layer = t.get("layer")
            if layer not in ("feed_fulltext", "jsonld", "article_tag", "trafilatura",
                             "readability", "site_selector", "pdf"):
                continue
            d = layer_stats.setdefault(layer, {"attempted": 0, "has_output": 0,
                                               "passed_quality": 0, "chosen_ok": 0,
                                               "chosen_partial": 0})
            d["attempted"] += 1
            if (t.get("chars") or 0) > 0:
                d["has_output"] += 1
            if t.get("ok"):
                d["passed_quality"] += 1
        m = r.get("after_method")
        if m in layer_stats:
            st = bucket(r)
            if st == "ok":
                layer_stats[m]["chosen_ok"] += 1
            elif st == "partial":
                layer_stats[m]["chosen_partial"] += 1
    for layer, d in layer_stats.items():
        d["yield_rate"] = round(d["passed_quality"] / max(1, d["attempted"]) * 100, 1)
        d["share_of_ok"] = round(d["chosen_ok"] / max(1, len(ok_recs)) * 100, 1)

    # 应用回写（逐条记录）
    applied = []
    if args.apply:
        con = raw_connect()
        try:
            for r in records:
                if bucket(r) != "ok" or (r.get("after_len", 0) < 200):
                    continue
                old = con.execute("select extraction_status, length(clean_content), source_metadata "
                                  "from articles where article_id=?", (r["article_id"],)).fetchone()
                if not old:
                    continue
                try:
                    sm = json.loads(old[2] or "{}")
                except json.JSONDecodeError:
                    sm = {}
                sm.update({"extract_method": r.get("after_method"),
                           "extract_note": (r.get("after_note") or "")[:300],
                           "extract_code": r.get("after_code"),
                           "extract_migrated_by": "v0.2.1/extract_report.py",
                           "extract_prev_status": old[0],
                           "extract_prev_chars": old[1]})
                new_hash = content_hash(r.get("title") or "", r["_content"])
                con.execute("update articles set clean_content=?, extraction_status='ok', "
                            "content_hash=?, source_metadata=? "
                            "where article_id=? and extraction_status<>'ok'",
                            (r["_content"], new_hash,
                             json.dumps(sm, ensure_ascii=False), r["article_id"]))
                applied.append({"article_id": r["article_id"], "ep_id": r["ep_id"],
                                "url": r["url"], "before_status": old[0],
                                "before_chars": old[1], "after_chars": r.get("after_len"),
                                "method": r.get("after_method")})
            con.commit()
        finally:
            con.close()
        print("[backtest] 已回写 %d 条（逐条记录见 applied_changes）" % len(applied))

    after_db = db_status_counts()
    ep_fail = Counter()
    ep_sample = {}
    for r in records:
        if bucket(r) != "ok":
            ep_fail[r["ep_id"]] += 1
            ep_sample.setdefault(r["ep_id"], r)
    adapter_candidates = []
    for ep_id, n in ep_fail.most_common(20):
        rec = ep_sample[ep_id]
        adapter_candidates.append({
            "ep_id": ep_id, "failing_in_sample": n,
            "sample_url": rec["url"], "reason": REASONS.get(rec.get("reason"), "其他"),
            "probe": rec.get("probe"),
            "diag": (rec.get("diag") or {}),
        })

    out = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "command": {"limit": args.limit, "apply": bool(args.apply)},
        "db_baseline_before": base,
        "db_after_apply": after_db,
        "sample": {
            "n": len(records),
            "selection": "value_tier A>B>C>U>D，其次 published_at 最新",
            "tier_dist": dict(Counter(r.get("tier") or "?" for r in records)),
            "status_before": dict(before),
            "status_after": dict(after),
            "ok_delta": after.get("ok", 0) - before.get("ok", 0),
            "avg_chars_before": avg_before,
            "avg_chars_after": avg_after,
            "avg_chars_ok_only_after": int(sum(r.get("after_len", 0) for r in ok_recs)
                                          / max(1, len(ok_recs))),
            "method_counts": dict(method_counts.most_common()),
            "layer_stats": layer_stats,
            "reason_before": dict(reason_before.most_common()),
            "reason_after": dict(reason_after.most_common()),
            "reason_before_labeled": {REASONS.get(k, k): v for k, v in reason_before.most_common()},
            "reason_after_labeled": {REASONS.get(k, k): v for k, v in reason_after.most_common()},
            "by_reason": by_reason,
            "fetch_errors": sum(1 for r in records if r.get("probe") == "fetch_error"),
            "blocked": sum(1 for r in records if r.get("probe") == "blocked"),
            "extractable_now": sum(1 for r in records if r.get("probe") == "extractable_now"),
        },
        "applied_changes": applied,
        "adapter_candidates": adapter_candidates,
        "env": {"pdf_backend": _pdf_backend_name(), "trafilatura": _traf_ver(),
                "per_domain_interval_sec": settings.per_domain_interval_sec,
                "max_response_bytes": settings.max_response_bytes},
        "records": [{k: v for k, v in r.items() if k != "_content"} for r in records],
    }
    EVID.mkdir(parents=True, exist_ok=True)
    path = EVID / "extraction_improvement.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[backtest] 写出 %s" % path)
    print(json.dumps({"sample_n": len(records),
                      "before": out["sample"]["status_before"],
                      "after": out["sample"]["status_after"],
                      "methods": out["sample"]["method_counts"],
                      "avg_chars": [avg_before, avg_after],
                      "db_ok_rate": [base["ok_rate"], after_db["ok_rate"]]},
                     ensure_ascii=False, indent=1))
    return 0


# --------------------------------------------------------------------------- #
# recompute：不重新联网，仅从已有的 records 重算聚合指标（可复现，供审计）
# --------------------------------------------------------------------------- #
def cmd_recompute(args) -> int:
    path = Path(args.file)
    if not path.is_absolute():
        path = ROOT / args.file
    data = json.loads(path.read_text(encoding="utf-8"))
    records = data.get("records") or []
    if not records:
        print("[recompute] %s 里没有 records" % path)
        return 2

    def bucket(rec):
        return rec.get("after_status") or "failed"

    sample = data.setdefault("sample", {})
    before = Counter(r["before_status"] for r in records)
    after = Counter(bucket(r) for r in records)
    sample["n"] = len(records)
    sample["status_before"] = dict(before)
    sample["status_after"] = dict(after)
    sample["ok_delta"] = after.get("ok", 0) - before.get("ok", 0)
    sample["method_counts"] = dict(Counter(r.get("after_method") or "none"
                                          for r in records).most_common())
    ok_recs = [r for r in records if bucket(r) == "ok"]
    sample["avg_chars_before"] = int(sum(r["before_len"] for r in records) / len(records))
    sample["avg_chars_after"] = int(sum(r.get("after_len", 0) for r in records) / len(records))
    sample["avg_chars_ok_only_after"] = int(sum(r.get("after_len", 0) for r in ok_recs)
                                            / max(1, len(ok_recs)))
    sample["extractable_now"] = sum(1 for r in records if r.get("probe") == "extractable_now")
    sample["fetch_errors"] = sum(1 for r in records if r.get("probe") == "fetch_error")
    sample["blocked"] = sum(1 for r in records if r.get("probe") in ("blocked", "http_blocked"))

    layer_stats: dict[str, dict] = {}
    for r in records:
        for t in (r.get("trace") or []):
            layer = t.get("layer")
            if layer not in ("feed_fulltext", "jsonld", "article_tag", "trafilatura",
                             "readability", "site_selector", "pdf"):
                continue
            d = layer_stats.setdefault(layer, {"attempted": 0, "has_output": 0,
                                               "passed_quality": 0, "chosen_ok": 0,
                                               "chosen_partial": 0})
            d["attempted"] += 1
            if (t.get("chars") or 0) > 0:
                d["has_output"] += 1
            if t.get("ok"):
                d["passed_quality"] += 1
        m = r.get("after_method")
        if m in layer_stats:
            if bucket(r) == "ok":
                layer_stats[m]["chosen_ok"] += 1
            elif bucket(r) == "partial":
                layer_stats[m]["chosen_partial"] += 1
    for d in layer_stats.values():
        d["yield_rate"] = round(d["passed_quality"] / max(1, d["attempted"]) * 100, 1)
        d["share_of_ok"] = round(d["chosen_ok"] / max(1, len(ok_recs)) * 100, 1)
    sample["layer_stats"] = layer_stats

    by_reason = {}
    for code in REASONS:
        sub = [r for r in records if r.get("static_reason") == code]
        if not sub:
            continue
        by_reason[code] = {
            "label": REASONS[code], "n": len(sub),
            "before_status": dict(Counter(r["before_status"] for r in sub)),
            "after_status": dict(Counter(bucket(r) for r in sub)),
            "became_ok": sum(1 for r in sub if bucket(r) == "ok"),
            "avg_before_chars": int(sum(r["before_len"] for r in sub) / len(sub)),
            "avg_after_chars": int(sum(r.get("after_len", 0) for r in sub) / len(sub)),
        }
    sample["by_reason"] = by_reason
    rb = Counter(r.get("static_reason", "other") for r in records)
    ra = Counter(r.get("reason", "other") for r in records)
    sample["reason_before"] = dict(rb.most_common())
    sample["reason_after"] = dict(ra.most_common())
    sample["reason_before_labeled"] = {REASONS.get(k, k): v for k, v in rb.most_common()}
    sample["reason_after_labeled"] = {REASONS.get(k, k): v for k, v in ra.most_common()}

    data["recomputed_at"] = datetime.now().isoformat(timespec="seconds")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[recompute] %s 已重算" % path)
    print(json.dumps({k: sample[k] for k in ("n", "status_before", "status_after",
                                             "method_counts", "layer_stats")},
                     ensure_ascii=False, indent=1))
    return 0


# --------------------------------------------------------------------------- #
# selftest：分层策略的离线夹具测试（不联网，证明每层真的生效）
# --------------------------------------------------------------------------- #
def _mk_pdf(text: str) -> bytes:
    """生成一个最小但合法的 PDF（单页，Helvetica），用于离线测试 PDF 层。"""
    lines = text.split(". ")[:40]
    stream_lines = ["BT", "/F1 12 Tf", "14 TL", "40 760 Td"]
    for ln in lines:
        safe = ln.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        stream_lines.append("(%s) Tj T*" % safe[:110])
    stream_lines.append("ET")
    stream = "\n".join(stream_lines).encode("latin-1", "replace")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n" % (len(objs) + 1)
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


FIXTURES = {
    "L1_feed_fulltext": {
        "feed_html": "<p>%s</p><p>%s</p><p>%s</p>" % (("通货膨胀数据公布后市场反应平稳。" * 8),
                                                       ("分析师认为政策路径不会因此改变。" * 7),
                                                       ("下一轮数据将在十二月公布。" * 6)),
    },
    "L2_jsonld": {
        "html": "<html><head><script type='application/ld+json'>%s</script></head>"
                "<body><nav>菜单 首页 关于</nav></body></html>" % json.dumps({
                    "@context": "https://schema.org", "@type": "NewsArticle",
                    "headline": "JSON-LD 正文测试",
                    "datePublished": "2026-11-01",
                    "articleBody": "央行在季度报告中指出，通胀回落的路径比预期更慢，"
                                   "因此将维持限制性利率水平。" * 12}),
    },
    "L4_readability": {
        "html": "<html><body><div class='layout'><div class='story-text'>%s</div>"
                "<div class='sidebar'>推荐 阅读 更多</div></div></body></html>" % (
                    "<div>这家公司在季度财报中披露，<br>营收同比增长百分之十四，<br>"
                    "主要得益于云计算业务，<br>管理层同时上调了全年指引。</div>" * 6),
    },
    "L5_site_selector": {
        "ep_id": "EP_TEST_ADAPTER",
        # 正文被放在 class 命中"噪音关键词"的容器里（通用层/去噪规则会把它当广告位丢掉），
        # 只有站点专用选择器能稳定拿到 —— 这正是 L5 存在的意义。
        "html": "<html><body><div>导航 首页 新闻 联系我们 订阅 登录</div>"
                "<div id='body-text' class='widget-zone'>%s</div>"
                "<div>页脚 版权所有</div></body></html>"
                % "".join("<p>%s</p>" % (("第%d段：这是站点专用选择器命中的正文段落，用于验证 L5 生效。"
                                          % i) + "监管机构同时说明了后续的执行安排与时间表。" * 3)
                          for i in range(1, 5)),
        "selector": "#body-text",
    },
    "L6_pdf": {
        "pdf_text": "Monetary Policy Statement. The Bank decided to keep the policy rate "
                    "unchanged at 0.50 percent. The committee noted that inflation has "
                    "continued to decline gradually over the past quarters. It will "
                    "monitor developments closely and adjust policy as needed. "
                    "This statement was released after the regular meeting. "
                    "Further details are available in the accompanying outlook report.",
    },
    "L7_summary_fallback": {
        "html": "<html><body><div>短页面</div></body></html>",
        "summary": "这是一段官方摘要，页面本身没有可提取的正文，用于验证 L7 会回退到摘要并标记 partial。"
                   "摘要长度需要超过两百个字符，才能确认它确实被当作回退内容保留下来。",
    },
    "L8_nothing": {
        "html": "<html><body><div>空空如也</div></body></html>",
    },
}

QUALITY_CASES = {
    "accept_normal_article": True,
    "reject_too_short": False,
    "reject_link_list": False,
    "reject_metadata_landing": False,
    "reject_cookie_nav_page": False,
}
QUALITY_TEXTS = {
    "accept_normal_article": ("欧盟委员会周二公布了一项针对人工智能模型的合规指引。" * 3
                              + "\n\n" + "指引明确了通用模型提供方需要提交的技术文档范围。" * 3
                              + "\n\n" + "业界普遍认为执行成本可控，但中小企业仍需支持。" * 3),
    "reject_too_short": "太短了，只有一句话。",
    "reject_link_list": "\n".join("https://example.com/news/%d 新闻标题%d" % (i, i) for i in range(60)),
    "reject_metadata_landing": ("Year : 2026\nCite\nDownload\nView\nSubmitted on : Friday, November 27, 2026\n"
                                "Last modification on : Friday, November 27, 2026\n### Cite\n"
                                "A. Author. When the Environment Writes the Rules, Journal, 2026, 19, pp.61.\n"
                                "Connect in order to contact the contributor\nDownload"),
    "reject_cookie_nav_page": ("We use cookies to improve your experience. Accept all cookies\n"
                              "Skip to main content\nHome\nAbout\nNews\nContact\nSubscribe now\n"
                              "Share this article\nRelated articles\nFollow us\nAll rights reserved © 2026"),
}


def cmd_selftest(args) -> int:
    results = {"generated_at": datetime.now().isoformat(timespec="seconds"), "layers": {},
               "quality": {}, "passed": 0, "failed": 0}

    def check(name: str, expected: dict, got: dict) -> None:
        ok = all(got.get(k) == v for k, v in expected.items())
        results["layers"][name] = {"expected": expected, "got": got, "pass": ok}
        if ok:
            results["passed"] += 1
        else:
            results["failed"] += 1

    # L1
    fx = FIXTURES["L1_feed_fulltext"]
    r = ex.extract_article(html=None, feed_html=fx["feed_html"])
    check("L1_feed_fulltext", {"status": "ok", "method": "feed_fulltext"},
          {"status": r.status, "method": r.method, "chars": len(r.content)})

    # L2
    fx = FIXTURES["L2_jsonld"]
    r = ex.extract_article(url="https://example.com/a1", html=fx["html"])
    check("L2_jsonld", {"status": "ok", "method": "jsonld"},
          {"status": r.status, "method": r.method, "chars": len(r.content)})

    # L4（自写 readability 兜底；页面无 <p>、正文在嵌套 div + <br> 里）
    fx = FIXTURES["L4_readability"]
    r = ex.extract_article(url="https://example.com/a4", html=fx["html"])
    check("L4_readability", {"status": "ok"},
          {"status": r.status, "method": r.method, "chars": len(r.content),
           "note": (r.note or "")[:60]})

    # L5（临时注入一条 content_selector 配置）
    fx = FIXTURES["L5_site_selector"]
    saved_cache = dict(ex._SELECTOR_CACHE)
    saved_loader = ex.load_site_selectors
    try:
        ex.load_site_selectors = lambda refresh=False: {   # type: ignore[assignment]
            "mtime": 0, "by_ep": {fx["ep_id"]: fx["selector"]},
            "by_domain": {"example.com": fx["selector"]}, "loaded": 1}
        r = ex.extract_article(url="https://example.com/a5", html=fx["html"], ep_id=fx["ep_id"])
        sel_text, sel_err = ex._site_selector_text(fx["html"], fx["selector"])
        sel_trace = [t for t in r.trace if t["layer"] == "site_selector"]
        check("L5_site_selector_text", {"has_text": True, "chars_gt": True},
              {"has_text": "第1段" in sel_text, "chars_gt": len(sel_text) > 300,
               "chars": len(sel_text), "err": sel_err or None})
        check("L5_site_selector_used", {"attempted": True, "ok": True},
              {"attempted": bool(sel_trace),
               "ok": bool(sel_trace and sel_trace[0].get("ok")),
               "chars": (sel_trace[0].get("chars") if sel_trace else 0),
               "chosen_method": r.method, "final_chars": len(r.content)})
    finally:
        ex.load_site_selectors = saved_loader       # type: ignore[assignment]
        ex._SELECTOR_CACHE.clear()
        ex._SELECTOR_CACHE.update(saved_cache)

    # L5 未配置时是否如实记录"跳过"
    r = ex.extract_article(url="https://example.com/a5b", html=FIXTURES["L2_jsonld"]["html"])
    skipped = [t for t in r.trace if t["layer"] == "site_selector"]
    check("L5_no_config_recorded", {"recorded": True},
          {"recorded": bool(skipped), "reasons": (skipped[0]["reasons"] if skipped else None)})

    # L6 PDF
    pdf = _mk_pdf(FIXTURES["L6_pdf"]["pdf_text"])
    r = ex.extract_article(url="https://example.com/a6.pdf", pdf_bytes=pdf)
    check("L6_pdf", {"status": "ok", "method": "pdf"},
          {"status": r.status, "method": r.method, "chars": len(r.content),
           "note": (r.note or "")[:60], "fixture_bytes": len(pdf)})

    # L7 摘要回退
    fx = FIXTURES["L7_summary_fallback"]
    r = ex.extract_article(url="https://example.com/a7", html=fx["html"],
                           fallback_summary=fx["summary"])
    check("L7_summary_fallback", {"status": "partial", "method": "summary_fallback"},
          {"status": r.status, "method": r.method, "chars": len(r.content)})

    # L8 什么都没有
    r = ex.extract_article(url="https://example.com/a8", html=FIXTURES["L8_nothing"]["html"])
    check("L8_nothing", {"status": "failed", "method": "none"},
          {"status": r.status, "method": r.method, "code": r.code})

    # 合规：付费墙 → skipped，且不做提取
    pw = ("<html><head><title>Subscribe to read</title></head><body>"
          "<div>This article is for subscribers only. Subscribe to read the full article."
          "</div></body></html>")
    r = ex.extract_article(url="https://example.com/a9", html=pw)
    check("compliance_paywall_skipped", {"status": "skipped", "method": "blocked"},
          {"status": r.status, "method": r.method, "code": r.code})

    # 质量规则
    for name, expect_ok in QUALITY_CASES.items():
        from app.processing.text import quality_ok
        ok, reasons = quality_ok(QUALITY_TEXTS[name])
        pass_ = ok is expect_ok
        results["quality"][name] = {"expect_ok": expect_ok, "ok": ok,
                                   "reasons": reasons, "pass": pass_}
        results["passed" if pass_ else "failed"] += int(pass_)

    results["env"] = {"pdf_backend": _pdf_backend_name(), "trafilatura": _traf_ver(),
                      "adapters_with_content_selector": ex.load_site_selectors().get("loaded", 0)}
    EVID.mkdir(parents=True, exist_ok=True)
    path = EVID / "extraction_layer_selftest.json"
    path.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[selftest] 写出 %s  passed=%d failed=%d" % (path, results["passed"], results["failed"]))
    for k, v in results["layers"].items():
        print("  %-28s %s  %s" % (k, "PASS" if v["pass"] else "FAIL", v["got"]))
    for k, v in results["quality"].items():
        print("  quality:%-22s %s  %s" % (k, "PASS" if v["pass"] else "FAIL", v.get("reasons")))
    return 0 if results["failed"] == 0 else 1


# --------------------------------------------------------------------------- #
# recheck：用（可能变严格的）质量规则复检"本工具回写过"的文章，必要时降级
# --------------------------------------------------------------------------- #
def cmd_recheck(args) -> int:
    con = raw_connect()
    try:
        rows = [dict(r) for r in con.execute(
            "select article_id, ep_id, original_url, extraction_status, clean_content, "
            "source_metadata, original_title from articles "
            "where extraction_status='ok'")]
    finally:
        con.close()
    targets = []
    for r in rows:
        try:
            sm = json.loads(r["source_metadata"] or "{}")
        except json.JSONDecodeError:
            sm = {}
        if sm.get("extract_migrated_by") == "v0.2.1/extract_report.py":
            targets.append(r)
    print("[recheck] 复检 %d 条（由本工具回写的 ok 文章）" % len(targets), flush=True)
    f = fetcher()
    downgraded, kept, fetch_fail = [], 0, []
    for i, r in enumerate(targets, 1):
        row = {"article_id": r["article_id"], "ep_id": r["ep_id"],
               "original_url": r["original_url"], "clean_len": len(r["clean_content"] or ""),
               "extraction_status": r["extraction_status"],
               "clean_content": r["clean_content"], "sm": json.loads(r["source_metadata"] or "{}"),
               "original_title": r["original_title"], "value_tier": None,
               "published_at": None, "ep_kind": None, "content_type": None}
        pr = probe_row(row, f)
        if pr.get("probe") in ("fetch_error", "http_blocked", "http_error"):
            fetch_fail.append({"article_id": r["article_id"], "probe": pr.get("probe"),
                               "detail": (pr.get("detail") or "")[:80]})
            continue
        if pr.get("after_status") == "ok":
            kept += 1
            continue
        # 降级：把状态与正文回退到"有证据支持的较低档位"
        fallback = pr.get("_content") or ""
        status = "partial" if len(fallback) >= 200 else "failed"
        sm = json.loads(r["source_metadata"] or "{}")
        sm.update({"extract_note": ("复检降级：%s" % (pr.get("after_note") or ""))[:300],
                   "extract_method": pr.get("after_method"),
                   "extract_recheck": "v0.2.1/recheck",
                   "extract_prev_status": r["extraction_status"],
                   "extract_prev_chars": row["clean_len"]})
        con2 = raw_connect()
        try:
            con2.execute("update articles set extraction_status=?, clean_content=?, "
                         "source_metadata=? where article_id=?",
                         (status, fallback if fallback else r["clean_content"],
                          json.dumps(sm, ensure_ascii=False), r["article_id"]))
            con2.commit()
        finally:
            con2.close()
        downgraded.append({"article_id": r["article_id"], "ep_id": r["ep_id"],
                           "url": r["original_url"], "from": "ok", "to": status,
                           "prev_chars": row["clean_len"], "new_chars": len(fallback),
                           "reasons": pr.get("quality") or [pr.get("after_note")]})
        if i % 25 == 0:
            print("   ... %d/%d" % (i, len(targets)), flush=True)
    f.close()
    out = {"generated_at": datetime.now().isoformat(timespec="seconds"),
           "checked": len(targets), "kept_ok": kept, "downgraded": len(downgraded),
           "fetch_failed": len(fetch_fail), "changes": downgraded,
           "fetch_issues": fetch_fail,
           "db_after_recheck": db_status_counts()}
    path = EVID / "extraction_recheck.json"
    EVID.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[recheck] 写出 %s  保留 %d / 降级 %d / 抓取失败 %d"
          % (path, kept, len(downgraded), len(fetch_fail)))
    print(json.dumps(out["db_after_recheck"], ensure_ascii=False, indent=1))
    return 0


# --------------------------------------------------------------------------- #
# rehash：修正在回写过程中需要更新的 content_hash（可审计、幂等）
# --------------------------------------------------------------------------- #
def cmd_rehash(args) -> int:
    con = raw_connect()
    try:
        rows = con.execute(
            "select article_id, original_title, clean_content, content_hash, source_metadata "
            "from articles where extraction_status='ok'").fetchall()
        fixed = []
        for aid, title, body, old_hash, sm_raw in rows:
            if not body:
                continue
            try:
                sm = json.loads(sm_raw or "{}")
            except json.JSONDecodeError:
                sm = {}
            if sm.get("extract_migrated_by") != "v0.2.1/extract_report.py" and not args.all:
                continue
            new_hash = content_hash(title or "", body)
            if new_hash != old_hash:
                con.execute("update articles set content_hash=? where article_id=?",
                            (new_hash, aid))
                fixed.append({"article_id": aid, "old": old_hash, "new": new_hash,
                              "chars": len(body)})
        if args.all:
            for aid, title, body, old_hash, _sm in []:   # 预留：全量模式（当前不额外做事）
                pass
        con.commit()
    finally:
        con.close()
    out = {"generated_at": datetime.now().isoformat(timespec="seconds"),
           "checked": len(rows), "fixed": len(fixed), "changes": fixed}
    path = EVID / "extraction_content_hash_fix.json"
    EVID.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[rehash] 写出 %s  修正 %d 条" % (path, len(fixed)))
    return 0


# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser(description="正文提取失败分析与回测（v0.2.1）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a1 = sub.add_parser("analyze", help="失败原因统计（静态全量 + 联网抽样探测）")
    a1.add_argument("--probe", type=int, default=120, help="联网探测样本数（0=不联网）")
    a1.set_defaults(func=cmd_analyze)

    a2 = sub.add_parser("backtest", help="重新抓取原页并重跑提取，输出 before/after")
    a2.add_argument("--limit", type=int, default=120)
    a2.add_argument("--apply", action="store_true", help="把成功的新结果写回数据库（逐条记录）")
    a2.set_defaults(func=cmd_backtest)

    a3 = sub.add_parser("selftest", help="离线夹具测试：逐层验证 L1–L8 与质量规则")
    a3.set_defaults(func=cmd_selftest)

    a4 = sub.add_parser("rehash", help="为回写过的文章重算 content_hash（幂等）")
    a4.add_argument("--all", action="store_true", help="对全部 ok 文章校验（默认只查回写过的）")
    a4.set_defaults(func=cmd_rehash)

    a5 = sub.add_parser("recompute", help="从已有 records 重算聚合指标（不联网，可复现）")
    a5.add_argument("--file", default="evidence/v0.2.1/extraction_improvement.json")
    a5.set_defaults(func=cmd_recompute)

    a6 = sub.add_parser("recheck", help="用收紧后的质量规则复检本工具回写过的文章（联网）")
    a6.set_defaults(func=cmd_recheck)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
