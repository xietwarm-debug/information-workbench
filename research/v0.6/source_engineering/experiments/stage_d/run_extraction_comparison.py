"""
run_extraction_comparison.py — Stage D 主实验：在冻结语料上横向比较正文提取适配器。

被比较的适配器（全部来自仓库既有 toolkit，没有重写算法）：
  trafilatura        se_v06.html_extract.extract_trafilatura
  readability        se_v06.html_extract.extract_readability         (readability-lxml)
  bs4_heuristic      se_v06.html_extract.extract_bs4_heuristic      (自研块密度启发式)
  selector_oracle    se_v06.html_extract.extract_selector           (用 gold 选择器 → 上界参考，不是可部署方案)
  playwright_render  Playwright 渲染后的 DOM 再喂 trafilatura        (仅 S7；见 render_probe.py)
  pdf_pymupdf8       se_v06.pdf_extract.extract_pdf                 (仅 PDF，max_pages=8 默认)
  pdf_pymupdf_full   se_v06.pdf_extract.extract_pdf(max_pages=999)   (仅 PDF，上界参考)
  production_layered backend.app.processing.extract.extract_article  (生产实现 L1–L8 分层瀑布)

指标定义（写进报告，也写进 records/stage_d_summary.json 的 metric_definitions）：
  norm_text         = re.sub(r"\s+", " ", text).strip()   —— 所有长度比较都在归一化文本上算
  sentences         = 在 norm_text 上按 [。！？!?] 切块（无标点的纯表格文本会成为一个大块）
  nav_sentence_ratio= 含导航词（se_v06.html_extract.NAV_WORDS）的句子 / 句子总数
  usable            = norm_len >= 300 AND nav_sentence_ratio <= 0.25
                      —— 之所以用"句子级导航词占比"而不是行级：不同适配器的换行粒度差 3 个数量级
                      （selector 把每个 <td> 拆成一行），行级指标会把"表格拆得细"误判成"导航噪声"。
                      行级指标（nav_ratio / dup_line_ratio / frag_ratio）仍记录，作为诊断项而非判据。
  completeness      = min(1.0, norm_len / gold_norm_len)
  raw_ratio         = norm_len / gold_norm_len                          (不截断)
  overshoot_frac    = max(0, norm_len - gold_norm_len) / max(1, norm_len)
  precision_proxy   = 1 - overshoot_frac                                （>1.15 倍记为样板泄漏）
  frag_ratio        = 行内 ≤12 字的碎行占比（诊断项：受影响于适配器换行粒度）
  nav_ratio         见 se_v06.html_extract._text_metrics（行级，诊断项）
  boilerplate_lines = 命中 se_v06.html_extract.BOILERPLATE_LINE 的行数
  table_rows        = "至少 3 个 token 且数字 token 占比 ≥50%" 的行数（抽取器把表格拍平后的代理指标）
  table_retention   = min(1.0, 抽取行数/gold 行数)（仅对 S5 与含表 gold 有意义）
  title_ok          = 适配器标题与页面 <title>（去站点后缀）归一化后包含/相等
  date_ok           = 适配器自带日期 == gold_date（仅日粒度，UTC 日期）
"""
from __future__ import annotations

import argparse
import json
import re
import statistics as st
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus_lib as L  # noqa: E402   （内部已把 _pinned_toolkit 放到 sys.path 最前）

import psutil  # noqa: E402

from se_v06.html_extract import (BOILERPLATE_LINE,  # noqa: E402
                                 _text_metrics, extract_bs4_heuristic,
                                 extract_readability, extract_selector,
                                 extract_trafilatura)
from se_v06.dates import extract_date_from_html  # noqa: E402
from se_v06.pdf_extract import extract_pdf  # noqa: E402

PROD_OK = False
try:  # 生产实现：实测可独立导入（见报告 §方法）
    from backend.app.processing.extract import extract_article as prod_extract_article
    PROD_OK = True
except Exception as _exc:  # noqa: BLE001
    prod_extract_article = None
    print("WARN: production extractor import failed: %r" % (_exc,), file=sys.stderr)

JSONL = L.RECORDS / "stage_d_extraction_results.jsonl"
SUMMARY = L.RECORDS / "stage_d_summary.json"
RUNTIME = L.RECORDS / "stage_d_runtime.json"

SITE_SUFFIX = re.compile(r"\s*[-–—|_]\s*[^-–—|_]{0,40}$")
NUMTOK = re.compile(r"^[-+]?\d[\d,.]*%?$")


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "")).strip()


def title_norm(s: str | None) -> str:
    if not s:
        return ""
    s = norm(s)
    s2 = SITE_SUFFIX.sub("", s)
    return (s2 or s).lower().strip(" -–—|_")


def lines_of(text: str) -> list[str]:
    return [l.strip() for l in (text or "").splitlines() if l.strip()]


def short_line_ratio(text: str) -> float:
    ls = lines_of(text)
    if not ls:
        return 1.0
    return round(sum(1 for l in ls if len(l) <= 12) / len(ls), 4)


def numeric_tokens(text: str) -> int:
    """数字 token 个数（换行无关 → 可跨适配器比较）。"""
    return sum(1 for t in norm(text).split() if NUMTOK.match(t))


def table_rows(text: str) -> int:
    n = 0
    for l in lines_of(text):
        toks = l.split()
        if len(toks) < 3:
            continue
        num = sum(1 for t in toks if NUMTOK.match(t))
        if num / len(toks) >= 0.5:
            n += 1
    return n


def boilerplate_lines(text: str) -> int:
    return sum(1 for l in lines_of(text) if BOILERPLATE_LINE.match(l))


SENT_SPLIT = re.compile(r"[。！？]|[.!?](?=\s)|[\n\r]+")
NAV_WORDS = (
    "首页", "登录", "注册", "订阅", "分享", "评论", "推荐阅读", "相关阅读", "Copyright",
    "版权所有", "隐私政策", "服务条款", "联系我们", "关于我们", "网站地图", "广告",
    "Sign in", "Sign up", "Log in", "Subscribe", "Newsletter", "Cookie", "Privacy Policy",
    "Terms of Service", "All rights reserved", "Share", "Advertisement", "Skip to content",
    "Read more", "More", "Home", "Menu", "Search",
)


def sentences(text: str) -> list[str]:
    n = norm(text)
    parts = [p.strip() for p in SENT_SPLIT.split(n) if p.strip()]
    return parts or ([n] if n else [])


def nav_sentence_ratio(text: str) -> float:
    ss = sentences(text)
    if not ss:
        return 1.0
    return round(sum(1 for s in ss if any(w in s for w in NAV_WORDS)) / len(ss), 4)


def metrics(text: str) -> dict:
    m = _text_metrics(text)
    m["norm_len"] = len(norm(text))
    m["short_line_ratio"] = short_line_ratio(text)
    m["boilerplate_lines"] = boilerplate_lines(text)
    m["table_rows"] = table_rows(text)
    m["numeric_tokens"] = numeric_tokens(text)
    m["nav_sentence_ratio"] = nav_sentence_ratio(text)
    m["sentences"] = len(sentences(text))
    return m


def usable(m: dict) -> bool:
    return m["norm_len"] >= 300 and m["nav_sentence_ratio"] <= 0.25


def day_of(s: str | None) -> str | None:
    if not s:
        return None
    m = re.search(r"(20\d{2})-(\d{2})-(\d{2})", str(s))
    return "%s-%s-%s" % (m.group(1), m.group(2), m.group(3)) if m else None


def measure(fn):
    """返回 (result, ms, rss_delta_mb)。rss 为进程常驻集变化（未做 GC，属近似值）。"""
    p = psutil.Process()
    rss0 = p.memory_info().rss
    t0 = time.perf_counter()
    try:
        res = fn()
        err = None
    except Exception as exc:  # noqa: BLE001
        res, err = None, "%s: %s" % (type(exc).__name__, str(exc)[:300])
    ms = int((time.perf_counter() - t0) * 1000)
    rss1 = p.memory_info().rss
    return res, ms, round((rss1 - rss0) / (1024 * 1024), 2), err


def load_doc_texts(doc: dict) -> tuple[str, str]:
    """(static_html_or_empty, rendered_html_or_empty)"""
    static = ""
    if doc["snapshot"].endswith((".html", ".xml")):
        static = L.snapshot_text(doc)
    rend_path = L.CORPUS / "rendered" / (doc["id"] + ".html")
    rendered = rend_path.read_text(encoding="utf-8") if rend_path.exists() else ""
    return static, rendered


def html_adapters(doc, html_static, html_rendered, gold_text, gold_date, page_title):
    """对一个 HTML 文档跑全部 HTML 适配器，返回 rows。"""
    rows = []
    gold_norm_len = max(1, len(gold_text))
    gold_rows = table_rows(gold_text)
    gold_sel = (doc.get("gold") or {}).get("selector") or ""
    use_rendered_for_selector = bool((doc.get("gold") or {}).get("rendered_source"))

    plan = [
        ("trafilatura", lambda: extract_trafilatura(html_static, doc["url"])),
        ("readability", lambda: extract_readability(html_static, doc["url"])),
        ("bs4_heuristic", lambda: extract_bs4_heuristic(html_static, doc["url"])),
    ]
    if gold_sel:
        sel_html = html_rendered if use_rendered_for_selector else html_static
        plan.append(("selector_oracle", lambda h=sel_html: extract_selector(
            h, [gold_sel], doc["url"])))
    if html_rendered:
        plan.append(("playwright_render", lambda: extract_trafilatura(
            html_rendered, doc["url"])))

    for name, fn in plan:
        res, ms, rss, exc = measure(fn)
        row = base_row(doc, name, gold_norm_len, gold_date, page_title, gold_rows)
        row["runtime_ms"] = ms
        row["rss_delta_mb"] = rss
        if exc:
            row.update(error=exc, error_class="exception", ok=False, norm_len=0)
            rows.append(row)
            continue
        text = getattr(res, "text", "") or ""
        m = metrics(text)
        r = len(norm(text)) / gold_norm_len
        row.update({
            "ok": bool(getattr(res, "ok", False)),
            "error": getattr(res, "error", None),
            "norm_len": m["norm_len"],
            "paragraphs": m["paragraphs"],
            "nav_ratio": m["nav_ratio"],
            "nav_word_hits": m["nav_word_hits"],
            "dup_line_ratio": m["dup_line_ratio"],
            "short_line_ratio": m["short_line_ratio"],
            "nav_sentence_ratio": m["nav_sentence_ratio"],
            "sentences": m["sentences"],
            "boilerplate_lines": m["boilerplate_lines"],
            "link_density": m.get("link_density", 0.0),
            "table_rows": m["table_rows"],
            "table_retention": (round(min(1.0, m["table_rows"] / gold_rows), 3) if gold_rows else None),
            "numeric_tokens": m["numeric_tokens"],
            "usable": usable(m),
            "completeness": round(min(1.0, r), 4),
            "raw_ratio": round(r, 4),
            "overshoot_frac": round(max(0.0, (m["norm_len"] - gold_norm_len)) / max(1, m["norm_len"]), 4),
            "precision_proxy": round(1 - max(0.0, (m["norm_len"] - gold_norm_len)) / max(1, m["norm_len"]), 4),
        })
        # 标题 / 作者 / 日期（适配器自带的，不借用别的模块）
        t = getattr(res, "title", None)
        row["title"] = t
        row["title_ok"] = bool(t and page_title and (
            title_norm(t) == page_title or title_norm(t) in page_title or page_title in title_norm(t)))
        row["author"] = getattr(res, "author", None)
        row["author_present"] = bool(getattr(res, "author", None))
        d = day_of(getattr(res, "date", None))
        row["date"] = d
        row["date_source"] = getattr(res, "date_source", None)
        row["date_ok"] = None if not gold_date else (d == gold_date)
        row["error_class"] = classify(row, gold_rows, doc)
        rows.append(row)
    return rows


def pdf_adapters(doc, data: bytes, gold_text, gold_date, page_title):
    rows = []
    gold_norm_len = max(1, len(gold_text))
    gold_rows = table_rows(gold_text)
    plan = [
        ("pdf_pymupdf8", lambda: _pdf_text(data, 8)),
        ("pdf_pymupdf_full", lambda: _pdf_text(data, 999)),
    ]
    if PROD_OK:
        plan.append(("production_layered", lambda: _prod_pdf(doc, data)))
    for name, fn in plan:
        res, ms, rss, exc = measure(fn)
        row = base_row(doc, name, gold_norm_len, gold_date, page_title, gold_rows)
        row["runtime_ms"] = ms
        row["rss_delta_mb"] = rss
        if exc:
            row.update(error=exc, error_class="exception", ok=False, norm_len=0)
            rows.append(row)
            continue
        text = res.get("text", "")
        m = metrics(text)
        r = len(norm(text)) / gold_norm_len
        row.update({
            "ok": bool(res.get("ok")),
            "error": res.get("error"),
            "pages": res.get("pages"),
            "norm_len": m["norm_len"],
            "paragraphs": m["paragraphs"],
            "nav_ratio": m["nav_ratio"],
            "dup_line_ratio": m["dup_line_ratio"],
            "short_line_ratio": m["short_line_ratio"],
            "nav_sentence_ratio": m["nav_sentence_ratio"],
            "sentences": m["sentences"],
            "boilerplate_lines": m["boilerplate_lines"],
            "table_rows": m["table_rows"],
            "table_retention": (round(min(1.0, m["table_rows"] / gold_rows), 3) if gold_rows else None),
            "numeric_tokens": m["numeric_tokens"],
            "has_tables": res.get("has_tables"),
            "usable": usable(m),
            "completeness": round(min(1.0, r), 4),
            "raw_ratio": round(r, 4),
            "overshoot_frac": round(max(0.0, (m["norm_len"] - gold_norm_len)) / max(1, m["norm_len"]), 4),
            "precision_proxy": round(1 - max(0.0, (m["norm_len"] - gold_norm_len)) / max(1, m["norm_len"]), 4),
            "title": res.get("title"),
            "title_ok": None,
            "author": res.get("author"),
            "author_present": bool(res.get("author")),
            "date": day_of(res.get("date")),
            "date_source": res.get("date_source"),
            "date_ok": None if not gold_date else (day_of(res.get("date")) == gold_date),
        })
        row["error_class"] = classify(row, gold_rows, doc)
        rows.append(row)
    return rows


def _pdf_text(data: bytes, max_pages: int) -> dict:
    r = extract_pdf(data, max_pages=max_pages)
    # extract_pdf 只给 text_sample；这里重新取全文用于度量
    import pymupdf
    doc = pymupdf.open(stream=data, filetype="pdf")
    chunks = [doc.load_page(i).get_text("text") for i in range(min(max_pages, doc.page_count))]
    meta = doc.metadata or {}
    pages = doc.page_count
    doc.close()
    return {"ok": r.ok, "error": r.error, "text": "\n".join(chunks), "pages": pages,
            "has_tables": r.has_tables, "title": (meta.get("title") or None),
            "author": (meta.get("author") or None), "date": None,
            "date_source": "pdf_metadata_none"}


def _prod_pdf(doc, data: bytes):
    if not PROD_OK:
        raise RuntimeError("production extractor unavailable")
    res = prod_extract_article(url=doc["url"], pdf_bytes=data,
                               content_type="application/pdf")
    return {"ok": res.status == "ok", "error": None if res.status == "ok" else (res.note or res.code),
            "text": res.content or "", "pages": None, "has_tables": None,
            "title": res.title, "author": None, "date": res.published_hint,
            "date_source": "extract_article.published_hint"}


def base_row(doc, adapter, gold_norm_len, gold_date, page_title, gold_rows) -> dict:
    return {
        "doc_id": doc["id"],
        "stratum": doc.get("stratum"),
        "language": doc.get("language"),
        "page_type": doc.get("page_type"),
        "url": doc["url"],
        "adapter": adapter,
        "gold_chars": gold_norm_len,
        "gold_confidence": (doc.get("gold") or {}).get("confidence"),
        "gold_include_in_accuracy": (doc.get("gold") or {}).get("include_in_accuracy"),
        "gold_date": gold_date,
        "gold_table_rows": gold_rows,
        "gold_numeric_tokens": gold_rows and None or None,
    }


def classify(row: dict, gold_rows: int, doc: dict) -> str:
    if row.get("error") and not row.get("norm_len"):
        return "error_output"
    if not row.get("norm_len"):
        return "empty_output"
    if not row.get("usable"):
        if row.get("norm_len", 0) < 300:
            return "too_short"
        if row.get("nav_sentence_ratio", 0) > 0.25:
            return "nav_dominant"
    if (row.get("overshoot_frac") or 0) > 0.15:
        return "overshoot_boilerplate"
    if (row.get("completeness") or 0) < 0.5:
        return "incomplete"
    return "ok"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", default="")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    manifest = L.load_manifest()
    dates_cfg = json.loads((L.EXPDIR / "gold_dates.json").read_text(encoding="utf-8"))
    want = [x.strip() for x in args.ids.split(",") if x.strip()]

    rows: list[dict] = []
    docs_meta = []
    for doc in manifest["docs"]:
        if not doc.get("snapshot"):
            continue
        if want and doc["id"] not in want:
            continue
        gold_path = L.GOLD / (doc["id"] + ".txt")
        if not gold_path.exists():
            print("skip %s: no gold" % doc["id"], file=sys.stderr)
            continue
        gold_text = gold_path.read_text(encoding="utf-8")
        gd = dates_cfg.get(doc["id"], {})
        gold_date = gd.get("gold_date")

        static, rendered = load_doc_texts(doc)
        page_title = ""
        if static or rendered:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(rendered or static, "lxml")
            page_title = title_norm(soup.title.get_text(strip=True) if soup.title else "")
        # 共用日期模块（不属任何适配器，单独记录，供"日期模块 vs 适配器元数据"对比）
        date_mod = None
        if static:
            dres = extract_date_from_html(static, doc["url"])
            date_mod = day_of(dres.date)

        if doc["snapshot"].endswith(".pdf"):
            data = (L.ROOT / doc["snapshot"]).read_bytes()
            drows = pdf_adapters(doc, data, gold_text, gold_date, page_title)
        else:
            drows = html_adapters(doc, static, rendered, gold_text, gold_date, page_title)

        # 生产分层提取器（HTML 文档）
        if PROD_OK and not doc["snapshot"].endswith(".pdf"):
            res, ms, rss, exc = measure(lambda: prod_extract_article(url=doc["url"], html=static))
            grow = base_row(doc, "production_layered", max(1, len(gold_text)), gold_date,
                            page_title, table_rows(gold_text))
            grow["runtime_ms"] = ms
            grow["rss_delta_mb"] = rss
            if exc:
                grow.update(error=exc, error_class="exception", ok=False, norm_len=0)
            else:
                text = res.content or ""
                m = metrics(text)
                r = len(norm(text)) / max(1, len(gold_text))
                grow.update({
                    "ok": res.status == "ok",
                    "error": None if res.status == "ok" else (res.note or res.code),
                    "prod_status": res.status,
                    "prod_method": res.method,
                    "prod_code": res.code,
                    "norm_len": m["norm_len"], "paragraphs": m["paragraphs"],
                    "nav_ratio": m["nav_ratio"], "dup_line_ratio": m["dup_line_ratio"],
                    "short_line_ratio": m["short_line_ratio"],
                    "nav_sentence_ratio": m["nav_sentence_ratio"], "sentences": m["sentences"],
                    "boilerplate_lines": m["boilerplate_lines"],
                    "table_rows": m["table_rows"],
                    "table_retention": (round(min(1.0, m["table_rows"] / max(1, table_rows(gold_text))), 3)
                                        if table_rows(gold_text) else None),
                    "numeric_tokens": m["numeric_tokens"],
                    "usable": usable(m),
                    "completeness": round(min(1.0, r), 4), "raw_ratio": round(r, 4),
                    "overshoot_frac": round(max(0.0, m["norm_len"] - len(norm(gold_text))) / max(1, m["norm_len"]), 4),
                    "precision_proxy": round(1 - max(0.0, m["norm_len"] - len(norm(gold_text))) / max(1, m["norm_len"]), 4),
                    "title": res.title,
                    "title_ok": bool(res.title and page_title and (
                        title_norm(res.title) == page_title or title_norm(res.title) in page_title
                        or page_title in title_norm(res.title))),
                    "author": None, "author_present": False,
                    "date": day_of(res.published_hint),
                    "date_source": "extract_article.published_hint",
                    "date_ok": None if not gold_date else (day_of(res.published_hint) == gold_date),
                })
                grow["error_class"] = classify(grow, table_rows(gold_text), doc)
            drows.append(grow)

        gnum = numeric_tokens(gold_text)
        for r in drows:
            r["date_module"] = date_mod
            r["date_module_ok"] = None if not gold_date else (date_mod == gold_date)
            r["gold_numeric_tokens"] = gnum
            r["numeric_recovery"] = (round(min(1.0, (r.get("numeric_tokens") or 0) / gnum), 4)
                                     if gnum else None)
        rows.extend(drows)
        docs_meta.append({
            "doc_id": doc["id"], "stratum": doc.get("stratum"), "language": doc.get("language"),
            "page_type": doc.get("page_type"), "gold_chars": len(gold_text),
            "gold_confidence": (doc.get("gold") or {}).get("confidence"),
            "gold_include": (doc.get("gold") or {}).get("include_in_accuracy"),
            "gold_date": gold_date, "date_module": date_mod,
            "adapters": sorted({r["adapter"] for r in drows}),
            "static_vis_chars": (len(norm(static)) if static else 0),
            "rendered_vis_chars": (len(norm(rendered)) if rendered else 0),
        })
        print("%-26s %-3s gold=%-6d adapters=%d" % (doc["id"], doc.get("stratum"), len(gold_text), len(drows)))
        if args.limit and len(docs_meta) >= args.limit:
            break

    rows.sort(key=lambda r: (r["stratum"] or "", r["doc_id"], r["adapter"]))
    with JSONL.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    summary = build_summary(rows, docs_meta, manifest)
    SUMMARY.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    runtime = {
        "generated_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat(timespec="seconds"),
        "python": sys.version.split()[0],
        "toolkit_hashes": json.loads((L.RECORDS / "stage_d_toolkit_hashes.json").read_text(encoding="utf-8")),
        "production_extractor_imported": PROD_OK,
        "per_adapter": runtime_table(rows),
        "machine": {"rss_note": "单进程内测；rss_delta_mb 为调用前后常驻集差值（未做 GC，属近似）",
                    "cpu_count": psutil.cpu_count(), "total_ram_gb": round(psutil.virtual_memory().total / 2**30, 1)},
    }
    RUNTIME.write_text(json.dumps(runtime, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nrows=%d  ->  %s\nsummary -> %s\nruntime -> %s" % (len(rows), JSONL, SUMMARY, RUNTIME))
    return 0


def runtime_table(rows: list[dict]) -> dict:
    out = {}
    for a in sorted({r["adapter"] for r in rows}):
        rs = [r for r in rows if r["adapter"] == a]
        ms = sorted(r.get("runtime_ms") or 0 for r in rs)
        rss = [r.get("rss_delta_mb") or 0 for r in rs]
        out[a] = {
            "n": len(rs),
            "median_ms": int(st.median(ms)) if ms else None,
            "p90_ms": int(ms[int(len(ms) * 0.9)] if ms else 0),
            "mean_rss_delta_mb": round(sum(rss) / len(rss), 2) if rss else None,
            "max_rss_delta_mb": round(max(rss), 2) if rss else None,
        }
    return out


def build_summary(rows, docs_meta, manifest) -> dict:
    def agg(rs):
        n = len(rs)
        if not n:
            return {}
        incl = [r for r in rs if r.get("gold_include_in_accuracy")]
        dated = [r for r in rs if r.get("date_ok") is not None]
        titled = sum(1 for r in rs if r.get("title_ok") is not None)
        return {
            "n": n,
            "usable_rate": round(sum(1 for r in rs if r.get("usable")) / n, 4),
            "mean_completeness": round(sum(r.get("completeness") or 0 for r in rs) / n, 4),
            "mean_precision_proxy": round(sum(r.get("precision_proxy") or 0 for r in rs) / n, 4),
            "mean_completeness_incl": round(sum(r.get("completeness") or 0 for r in incl) / len(incl), 4) if incl else None,
            "usable_rate_incl": round(sum(1 for r in incl if r.get("usable")) / len(incl), 4) if incl else None,
            "overshoot_gt_1_15": sum(1 for r in rs if (r.get("overshoot_frac") or 0) > 0.15),
            "median_ms": int(st.median([r.get("runtime_ms") or 0 for r in rs])),
            "mean_rss_delta_mb": round(sum(r.get("rss_delta_mb") or 0 for r in rs) / n, 2),
            "title_acc": (round(sum(1 for r in rs if r.get("title_ok")) / max(1, titled), 4)),
            "title_n": titled,
            "author_present_rate": round(sum(1 for r in rs if r.get("author_present")) / n, 4),
            "date_acc": (round(sum(1 for r in dated if r.get("date_ok")) / len(dated), 4) if dated else None),
            "date_n": len(dated),
            "date_module_acc": (round(sum(1 for r in dated if r.get("date_module_ok")) / len(dated), 4) if dated else None),
            "numeric_recovery_mean": (
                round(sum(r["numeric_recovery"] for r in rs if r.get("numeric_recovery") is not None)
                      / max(1, sum(1 for r in rs if r.get("numeric_recovery") is not None)), 4)
                if any(r.get("numeric_recovery") is not None for r in rs) else None),
            "table_retention_mean": (
                round(sum(r["table_retention"] for r in rs if r.get("table_retention") is not None)
                      / max(1, sum(1 for r in rs if r.get("table_retention") is not None)), 4)
                if any(r.get("table_retention") is not None for r in rs) else None),
        }

    adapters = sorted({r["adapter"] for r in rows})
    overview = {a: agg([r for r in rows if r["adapter"] == a]) for a in adapters}
    by_stratum = {}
    for s in sorted({r["stratum"] for r in rows if r["stratum"]}):
        by_stratum[s] = {a: agg([r for r in rows if r["adapter"] == a and r["stratum"] == s])
                         for a in adapters if any(r["adapter"] == a and r["stratum"] == s for r in rows)}

    # 内容层（S1–S8）与反例层（S9）分开看：S9 本来就没有正文，混在一起算会掩盖问题
    content = [r for r in rows if r["stratum"] and r["stratum"] != "S9"]
    negatives = [r for r in rows if r["stratum"] == "S9"]
    content_overview = {a: agg([r for r in content if r["adapter"] == a]) for a in adapters}
    negative_fp = {a: {
        "n": len([r for r in negatives if r["adapter"] == a]),
        "false_usable": sum(1 for r in negatives if r["adapter"] == a and r.get("usable")),
        "fp_rate": (round(sum(1 for r in negatives if r["adapter"] == a and r.get("usable"))
                          / max(1, len([r for r in negatives if r["adapter"] == a])), 4)),
    } for a in adapters}

    # 失败分类计数
    taxonomy = {}
    for a in adapters:
        counts = {}
        for r in rows:
            if r["adapter"] != a:
                continue
            k = r.get("error_class") or "unknown"
            counts[k] = counts.get(k, 0) + 1
        taxonomy[a] = dict(sorted(counts.items(), key=lambda kv: -kv[1]))

    excluded = [d for d in docs_meta if not d["gold_include"]]
    return {
        "generated_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat(timespec="seconds"),
        "corpus": {
            "docs_in_manifest": manifest.get("doc_count"),
            "docs_measured": len(docs_meta),
            "docs_excluded_from_accuracy": len(excluded),
            "excluded_ids": [d["doc_id"] for d in excluded],
            "by_stratum": {s: len([d for d in docs_meta if d["stratum"] == s])
                           for s in sorted({d["stratum"] for d in docs_meta})},
            "by_language": {l: len([d for d in docs_meta if d["language"] == l])
                            for l in sorted({d["language"] for d in docs_meta})},
        },
        "metric_definitions": {
            "usable": "norm_len>=300 and nav_sentence_ratio<=0.25（句子级导航词占比；行级指标仅作诊断）",
            "completeness": "min(1, norm_len/gold_norm_len)；gold_norm_len 来自 corpus/gold/<id>.txt（空白归一化）",
            "overshoot": ">1.15 倍 gold 记为样板/导航泄漏；precision_proxy = 1 - overshoot_frac",
            "table_retention": "【仅诊断】行内 token>=3 且数字 token 占比>=50% 的行数 / gold 同法行数；因 gold 文本已做空白归一化、行结构与适配器不可比，主指标请用 numeric_recovery",
            "numeric_recovery": "min(1, 抽取文本的数字 token 数 / gold 的数字 token 数)；数字 token 切分与换行无关，故可跨适配器比较，用来衡量表格/数值是否被保住",
            "title_acc": "适配器标题与页面 <title>（去掉站点后缀）归一化后相等或互相包含",
            "date_acc": "仅统计 gold_date 非空的文档；日粒度 UTC",
        },
        "overview_all_docs": overview,
        "overview_content_strata_S1_S8": content_overview,
        "negative_control_S9": negative_fp,
        "by_stratum": by_stratum,
        "failure_taxonomy": taxonomy,
        "per_doc": docs_meta,
    }


if __name__ == "__main__":
    raise SystemExit(main())
