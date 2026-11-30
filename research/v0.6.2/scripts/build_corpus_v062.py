"""build_corpus_v062.py —— D5：冻结真实 feed / HTML 样本（`research/v0.6.2/corpus_v062/`）

为什么需要冻结样本：
  审计的采集结论都建立在"这一次网络正好返回了什么"之上，无法复算。D5 要求"新建冻结样本
  （≥10 个真实 feed/HTML 样本 + 各自期望）"，因此本脚本做三件事：

    1. **真实抓取**（限速 ≥2s/主机、总量 ≤ `--max-requests`、每次请求写
       `records/http_ledger.jsonl`），把响应**字节**原样冻结到 `corpus_v062/<slug>/raw.bin`；
    2. 为每个样本写 `expectations.json`：期望的条目数下界、是否应有摘要/正文/结构化数据、
       **正文尾部锚句**（从冻结的原始 markup 里取最后一个 ≥40 字的 `<p>` —— 用与正文提取器
       **无关**的方法得到，因此"是否含正文尾部"是可复核判据，而不是"字符数>0"）；
    3. 不改任何运行库：只写 corpus 目录。

用法：
    python research/v0.6.2/scripts/build_corpus_v062.py --max-requests 16
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _http_ledger import RateLimitedFetcher  # noqa: E402

CORPUS = ROOT / "research" / "v0.6.2" / "corpus_v062"
RECORDS = ROOT / "research" / "v0.6.2" / "records"

#: 真实样本清单。`kind` 决定 eval 走 feed 适配器还是 html 详情提取。
#: 选样原则：覆盖 RSS 2.0 / Atom / RDF 三种 feed 方言 + 政府 Atom(gov.uk) + 学术(arXiv) +
#: 结构化 JSON API(IETF) + 两三个真实文章页（来自上面 feed 里的链接）。
SAMPLES = [
    {"slug": "openai_news_rss", "kind": "rss",
     "url": "https://openai.com/news/rss.xml", "org": "OpenAI"},
    {"slug": "msr_blog_feed", "kind": "rss",
     "url": "https://www.microsoft.com/en-us/research/feed/", "org": "Microsoft Research"},
    {"slug": "fed_press_all_rss", "kind": "rss",
     "url": "https://www.federalreserve.gov/feeds/press_all.xml", "org": "Federal Reserve Board"},
    {"slug": "owid_atom", "kind": "atom",
     "url": "https://ourworldindata.org/atom.xml", "org": "Our World in Data"},
    {"slug": "carbonbrief_rss", "kind": "rss",
     "url": "https://www.carbonbrief.org/feed/", "org": "Carbon Brief"},
    {"slug": "mhra_drug_safety_atom", "kind": "atom",
     "url": "https://www.gov.uk/drug-safety-update.atom", "org": "MHRA"},
    {"slug": "cma_cases_atom", "kind": "atom",
     "url": "https://www.gov.uk/cma-cases.atom", "org": "CMA"},
    {"slug": "postgres_versions_rss", "kind": "rss",
     "url": "https://www.postgresql.org/versions.rss", "org": "PostgreSQL GDG"},
    {"slug": "un_news_rss", "kind": "rss",
     "url": "https://news.un.org/feed/subscribe/en/news/all/rss.xml", "org": "UN News"},
    {"slug": "arxiv_cs_ai_atom", "kind": "atom",
     "url": "https://export.arxiv.org/api/query?search_query=cat:cs.AI"
            "&sortBy=submittedDate&sortOrder=descending&max_results=10",
     "org": "arXiv"},
    {"slug": "ietf_datatracker_json", "kind": "json",
     "url": "https://datatracker.ietf.org/api/v1/doc/document/?format=json&limit=5",
     "org": "IETF"},
]

#: HTML 样本：`page_url_from` 指向上面某个 feed 样本，构建时从那批条目里挑 2 条正文页。
HTML_PLAN = [
    {"slug": "html_article_a", "kind": "html", "page_url_from": "cma_cases_atom", "pick": 0},
    {"slug": "html_article_b", "kind": "html", "page_url_from": "mhra_drug_safety_atom",
     "pick": 1},
]

NAV_MARKERS = ("cookie", "subscribe", "sign in", "sign up", "newsletter", "navigation",
               "skip to content", "share this", "advertisement", "all rights reserved",
               "privacy policy", "terms of use", "cookie policy", "follow us")

_P_TAG = re.compile(r"<p[^>]*>(.*?)</p>", re.I | re.S)
_TAG = re.compile(r"<[^>]+>")


def _clean_fragment(raw: str) -> str:
    text = _TAG.sub(" ", raw)
    return re.sub(r"\s+", " ", text).strip()


def _article_region(markup: str) -> str:
    """优先取 `<article>` / `<main>` 容器（避开页头页脚导航），否则退化为整篇。"""
    for tag in ("article", "main"):
        m = re.search(r"<%s[^>]*>(.*?)</%s>" % (tag, tag), markup or "", re.I | re.S)
        if m and len(m.group(1)) > 500:
            return m.group(1)
    return markup or ""


def _paragraphs(markup: str, min_chars: int = 60) -> list[str]:
    out: list[str] = []
    for m in _P_TAG.finditer(_article_region(markup)):
        text = _clean_fragment(m.group(1))
        if len(text) < min_chars:
            continue
        if any(mark in text.lower() for mark in NAV_MARKERS):
            continue                      # 导航/样板段落不参与"正文尾部"判据
        out.append(text)
    return out


def tail_anchor(markup: str, min_chars: int = 40) -> str | None:
    """从**原始 markup** 里取正文最后一个实质段落的前 60 字（与正文提取器无关的判据）。

    判据刻意避开导航/样板段（`NAV_MARKERS`）与过短段落：GOV.UK 页最后的
    "To help us improve GOV.UK…" 属于 cookie 提示，不是正文尾部，不能被当成锚句。
    """
    paras = _paragraphs(markup)
    if paras:
        return paras[-1][:60]
    # 没有 <p> 的 feed（纯文本 description / CDATA）：退化为"最长文本块的最后一句"
    text = _clean_fragment(_article_region(markup))
    if not text:
        return None
    sentences = [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+", text) if len(s.strip()) >= min_chars]
    return sentences[-1][:60] if sentences else None


def count_paragraphs(markup: str, min_chars: int = 60) -> int:
    return len(_paragraphs(markup, min_chars))


def nav_pollution_ratio(text: str) -> float:
    """导航/样板污染率：命中导航词的行占比（eval 用它判"是否被导航污染"）。"""
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    if not lines:
        return 0.0
    hit = sum(1 for l in lines if any(m in l.lower() for m in NAV_MARKERS))
    return round(hit / len(lines), 3)


def _feed_expect(text: str) -> dict:
    from app.registry.adapters.feed import parse_feed
    fs = parse_feed(text.encode("utf-8"), max_items=60)
    items = fs.items
    n = len(items)
    with_summary = sum(1 for i in items if i.summary_len > 0)
    with_content = sum(1 for i in items if i.content_len > 0)
    # 锚句取自**最长那条正文的原始 markup**（不是我们提取器的输出）：这样"是否保留正文尾部"
    # 才是可复核判据；只用 feedparser 定位条目，不用 `processing/extract.py`。
    longest = max(items, key=lambda i: max(i.summary_len, i.content_len), default=None)
    raw_body = ""
    if longest is not None:
        raw_body = longest.content_html if longest.content_len >= longest.summary_len \
            else longest.summary_html
    paras = count_paragraphs(raw_body or "")
    return {"min_entries": max(1, int(n * 0.8)), "observed_entries": n,
            "expect_summary_ratio_min": round(max(0.0, (with_summary / n) * 0.8), 3) if n else 0.0,
            "expect_content_field": with_content > 0,
            "observed_summary_ratio": round(with_summary / n, 3) if n else 0.0,
            "observed_content_ratio": round(with_content / n, 3) if n else 0.0,
            "min_paragraphs_longest": max(1, int(paras * 0.6)) if paras else 0,
            "tail_anchor": tail_anchor(raw_body or "") if raw_body else None,
            "anchor_source": "longest_item_raw_markup",
            "links": [i.link for i in items[:5]]}


def _html_expect(text: str) -> dict:
    paras = count_paragraphs(text)
    return {"min_entries": 1, "tail_anchor": tail_anchor(text),
            "min_paragraphs_longest": max(1, int(paras * 0.6)) if paras else 0,
            "anchor_source": "raw_article_region_last_p",
            "observed_paragraphs": paras}


def recompute() -> dict:
    """只从**已冻结的字节**重算期望值（零网络请求）。

    用于判据升级后回填 `expectations.json` —— 因为期望值是从 fixture 推导的，
    重算必须不依赖网络，否则"冻结样本"就没有意义。
    """
    exp_path = CORPUS / "expectations.json"
    prev = json.loads(exp_path.read_text(encoding="utf-8")) if exp_path.exists() else {}
    samples = []
    for d in sorted(p for p in CORPUS.iterdir() if p.is_dir()):
        meta_p = d / "meta.json"
        raw_p = d / "raw.bin"
        if not meta_p.exists() or not raw_p.exists():
            continue
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        text = raw_p.read_text(encoding="utf-8", errors="replace")
        kind = meta.get("kind")
        if kind in ("rss", "atom"):
            expect = _feed_expect(text)
        elif kind == "json":
            try:
                obj = json.loads(text)
            except ValueError:
                obj = {}
            expect = {"min_entries": 1, "expect_structured": True,
                      "observed_keys": list(obj)[:6] if isinstance(obj, dict) else [],
                      "tail_anchor": None}
        else:
            expect = _html_expect(text)
        meta["expect"] = expect
        meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        samples.append({k: meta.get(k) for k in ("slug", "kind", "url", "org")}
                       | {"fetched": True} | expect)
        print("recomputed %s anchor=%s" % (d.name, (expect.get("tail_anchor") or "")[:50]))
    out = {"generated_at": datetime.now(timezone.utc).isoformat(),
           "note": prev.get("note") or "tail_anchor/paragraphs 由原始 markup 计算，与提取器无关",
           "recomputed": True, "samples": samples,
           "http": prev.get("http"),
           "frozen_samples": len(samples)}
    exp_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def _save(slug: str, payload: bytes, meta: dict) -> dict:
    d = CORPUS / slug
    d.mkdir(parents=True, exist_ok=True)
    (d / "raw.bin").write_bytes(payload)
    meta.update({"bytes": len(payload),
                 "sha256": hashlib.sha256(payload).hexdigest(),
                 "frozen_at": datetime.now(timezone.utc).isoformat()})
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
    return meta


def main(argv: list[str] | None = None) -> dict:
    ap = argparse.ArgumentParser(description="冻结 v0.6.2 采集质量样本")
    ap.add_argument("--max-requests", type=int, default=16)
    ap.add_argument("--min-interval", type=float, default=2.0)
    ap.add_argument("--recompute", action="store_true",
                    help="不发请求，只从已冻结字节重算 expectations.json")
    args = ap.parse_args(argv)
    CORPUS.mkdir(parents=True, exist_ok=True)
    if args.recompute:
        out = recompute()
        print(json.dumps({"frozen_samples": out["frozen_samples"], "requests": 0},
                         ensure_ascii=False))
        return out

    from app.registry.fetch import default_client
    fetcher = RateLimitedFetcher(default_client(), min_interval_sec=args.min_interval,
                                 max_requests=min(int(args.max_requests), 120),
                                 script="d5_corpus_build")
    expectations: dict = {"generated_at": datetime.now(timezone.utc).isoformat(),
                          "note": ("tail_anchor / paragraphs 由**原始 markup** 计算，"
                                   "与正文提取器无关；min_entries 取观测值的 80%（下界）。"),
                          "samples": []}
    picked_links: dict[str, list[str]] = {}

    for spec in SAMPLES:
        text = fetcher.text(spec["url"])
        if not text:
            expectations["samples"].append({**spec, "fetched": False})
            print("SKIP(no data) %s" % spec["slug"])
            continue
        meta = _save(spec["slug"], text.encode("utf-8"),
                     {**spec, "fetched": True, "requests_used": fetcher.requests})
        # 期望：从冻结 markup 直接算（不经过我们的提取器）
        paras = count_paragraphs(text)
        anchor = tail_anchor(text)
        if spec["kind"] in ("rss", "atom"):
            from app.registry.adapters.feed import parse_feed
            fs = parse_feed(text.encode("utf-8"), max_items=60)
            items = fs.items
            n = len(items)
            with_summary = sum(1 for i in items if i.summary_len > 0)
            with_content = sum(1 for i in items if i.content_len > 0)
            expect = {"min_entries": max(1, int(n * 0.8)),
                      "observed_entries": n,
                      "expect_summary_ratio_min": round(max(0.0, (with_summary / n) * 0.8), 3)
                      if n else 0.0,
                      "expect_content_field": with_content > 0,
                      "observed_summary_ratio": round(with_summary / n, 3) if n else 0.0,
                      "observed_content_ratio": round(with_content / n, 3) if n else 0.0,
                      "min_paragraphs_longest": max(1, int(paras * 0.6)) if paras else 0,
                      "tail_anchor": anchor,
                      "links": [i.link for i in items[:5]]}
            picked_links[spec["slug"]] = [i.link for i in items if i.link][:10]
        elif spec["kind"] == "json":
            import json as _json
            try:
                obj = _json.loads(text)
            except ValueError:
                obj = {}
            expect = {"min_entries": 1, "expect_structured": True,
                      "observed_keys": list(obj)[:6] if isinstance(obj, dict) else [],
                      "tail_anchor": None}
        else:
            expect = {"min_entries": 1, "expect_summary_ratio_min": 0.0,
                      "tail_anchor": anchor, "min_paragraphs_longest":
                          max(1, int(paras * 0.6)) if paras else 0}
        meta["expect"] = expect
        (CORPUS / spec["slug"] / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        expectations["samples"].append({**spec, "fetched": True, **expect})
        print("OK %s entries=%s anchor=%s" % (spec["slug"], expect.get("observed_entries"),
                                              (anchor or "")[:40]))

    # ---- HTML 样本：从已冻结 feed 的条目链接里取真实文章页（同一主机还会再等 2s）----
    for plan in HTML_PLAN:
        links = picked_links.get(plan["page_url_from"]) or []
        url = links[plan["pick"]] if len(links) > plan["pick"] else None
        if not url:
            expectations["samples"].append({**plan, "fetched": False, "reason": "no link"})
            continue
        text = fetcher.text(url)
        if not text:
            expectations["samples"].append({**plan, "url": url, "fetched": False})
            continue
        meta = _save(plan["slug"], text.encode("utf-8"),
                     {**plan, "url": url, "fetched": True, "requests_used": fetcher.requests})
        paras = count_paragraphs(text)
        anchor = tail_anchor(text)
        expect = {"min_entries": 1, "tail_anchor": anchor,
                  "min_paragraphs_longest": max(1, int(paras * 0.6)) if paras else 0,
                  "anchor_source": "raw_last_p_tag"}
        meta["expect"] = expect
        (CORPUS / plan["slug"] / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        expectations["samples"].append({**plan, "url": url, "fetched": True, **expect})
        print("OK %s paragraphs=%d anchor=%s" % (plan["slug"], paras, (anchor or "")[:40]))

    expectations["http"] = fetcher.summary()
    expectations["frozen_samples"] = sum(1 for s in expectations["samples"] if s.get("fetched"))
    (CORPUS / "expectations.json").write_text(
        json.dumps(expectations, ensure_ascii=False, indent=2), encoding="utf-8")
    RECORDS.mkdir(parents=True, exist_ok=True)
    (RECORDS / "d5_corpus_build.json").write_text(
        json.dumps({"http": expectations["http"],
                    "frozen_samples": expectations["frozen_samples"]},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"frozen_samples": expectations["frozen_samples"],
                      "requests": fetcher.summary()["requests"],
                      "hosts": fetcher.summary()["hosts"]}, ensure_ascii=False, indent=2))
    return expectations


if __name__ == "__main__":
    main()
