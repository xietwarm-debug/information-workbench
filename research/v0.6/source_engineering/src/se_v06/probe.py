"""
probe.py — 单个信息源的五级探测流水线。

五级判定（严格区分，任务书 §6 明确要求）：
  L1 official_entry_reachable : DNS 可解析 + HTTPS 有响应（任何状态码 <500 且非 SSRF 拦截）
  L2 endpoint_reachable       : 采集入口本身返回 2xx（或 304）
  L3 sample_obtained          : 至少取到 1 条候选条目/链接/文档
  L4 sample_parsed            : 条目正文或结构化字段达到可用阈值
  L5 lts_stable               : **默认不判定**（单次实验无法证明长期稳定，永远为 None）

所有字段都写进 JSON 记录，报告里可直接引用。
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin, urlsplit

from . import __version__
from .dates import extract_date_from_html
from .detect import detect_api_auth_requirement, sniff_format
from .feeds import detect_feed_in_html, parse_feed
from .fetch import HttpClient
from .fingerprint import content_digest_for_change, exact_hash
from .html_extract import extract_bs4_heuristic, extract_readability, extract_trafilatura
from .pdf_extract import extract_pdf
from .registry import normalize_url, registrable_domain, host_of, url_key
from .safety import RobotsVerdict, check_robots, resolve_host
from .sitemap import parse_sitemap

MIN_USABLE_TEXT = 300          # 正文可用阈值（字符）
MIN_LIST_ITEMS = 1
DETAIL_SAMPLE_LIMIT = 1        # 每个源最多取 1 篇详情页（避免事实压测）


@dataclass
class Candidate:
    candidate_id: str
    display_name: str
    organization: str
    publisher: str
    country: str
    domain_category: str
    endpoint: str
    endpoint_kind: str
    languages: list[str] = field(default_factory=list)
    access_note: str = ""
    evidence_urls: list[str] = field(default_factory=list)
    detail_url: str | None = None
    channel: str | None = None
    group_hint: str | None = None
    selector: list[str] = field(default_factory=list)
    http_headers: dict = field(default_factory=dict)
    expects: dict = field(default_factory=dict)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


FIELD_PATTERNS = {
    # (语义字段, 键名正则, 是否"必须有")
    "title": r"(?i)^(title|titles|name|names|headline|subject|display_name|full_?title)(_[a-z]{1,6})?$",
    "date": r"(?i)^(date|dates|time|published|pubdate|pub_date|publish|publ_date|created|updated|"
            r"issued|issued_date|release|released|produceddate)(_[a-z]{1,6})?$",
    "url": r"(?i)^(url|urls|link|href|permalink|html_url|web_url|detail_url|landing_page|fulltext_url)"
           r"(_[a-z]{1,6})?$",
    "id": r"(?i)^(id|guid|identifier|doi|pmid|pmcid|arxiv|arxiv_id|code|symbol|accession)"
          r"(_[a-z]{1,6})?$",
}


def _filled(value) -> bool:
    if value is None or value == "" or value == [] or value == {}:
        return False
    return True


def _structural_json_scan(obj: Any, depth: int = 0) -> dict:
    """
    在不了解 API 契约的前提下，找出"记录数组"位于哪一层、有多少元素、
    以及 title/date/url/id 类字段的覆盖率。

    排序规则（避免选到 items[0].nested_list 这种长但无意义的数组）：
        语义字段命中数 > 深度浅 > 元素多
    若全无数组但根对象自身带 ≥2 个语义字段，则视为单记录端点。
    """
    candidates: list[tuple[tuple, dict]] = []

    def score_list(lst: list, path: str, d: int) -> None:
        if not lst or not all(isinstance(x, dict) for x in lst[: min(5, len(lst))]):
            return
        keys: set[str] = set()
        for x in lst[: min(20, len(lst))]:
            if isinstance(x, dict):
                keys |= set(x.keys())
        cov: dict[str, float] = {}
        fields: dict[str, list] = {}
        hits = 0
        n = max(1, min(20, len(lst)))
        for want, pattern in FIELD_PATTERNS.items():
            matched = [k for k in keys if re.search(pattern, str(k))]
            filled = 0
            for rec in lst[: min(20, len(lst))]:
                if any(_filled(rec.get(h)) for h in matched):
                    filled += 1
            cov[want] = round(filled / n, 3)
            if matched:
                fields[want] = matched[:4]
            if cov[want] > 0:
                hits += 1
        rank = (hits, -d, min(len(lst), 200))
        candidates.append((rank, {"path": path, "count": len(lst), "fields": fields,
                                  "coverage": cov, "depth": d}))

    def walk(node: Any, path: str, d: int) -> None:
        if d > 5:
            return
        if isinstance(node, list):
            score_list(node, path, d)
            for i, v in enumerate(node[:3]):
                walk(v, "%s[%d]" % (path, i), d + 1)
        elif isinstance(node, dict):
            for k, v in node.items():
                walk(v, "%s.%s" % (path, k) if path else k, d + 1)

    walk(obj, "$", 0)

    if candidates:
        candidates.sort(key=lambda c: c[0], reverse=True)
        best = candidates[0][1]
        return best

    # 单记录端点（如 APOD：根对象就是一条记录）
    if isinstance(obj, dict):
        keys = set(obj.keys())
        cov = {}
        hits = 0
        for want, pattern in FIELD_PATTERNS.items():
            matched = [k for k in keys if re.search(pattern, str(k))]
            cov[want] = 1.0 if any(_filled(obj.get(h)) for h in matched) else 0.0
            if cov[want]:
                hits += 1
        if hits >= 2:
            return {"path": "$", "count": 1, "fields": {}, "coverage": cov,
                    "depth": 0, "single_object": True}
    return {"path": None, "count": 0, "fields": {}, "coverage": {}, "depth": None}


def probe_candidate(cand: Candidate, http: HttpClient, *, detail: bool = True,
                    store_snapshots: dict | None = None) -> dict:
    """返回一条完整实验记录（可直接 JSON 序列化）。"""
    rec: dict[str, Any] = {
        "schema": "se_v06.probe/1",
        "tool_version": __version__,
        "candidate_id": cand.candidate_id,
        "display_name": cand.display_name,
        "organization": cand.organization,
        "publisher": cand.publisher,
        "country": cand.country,
        "domain_category": cand.domain_category,
        "languages": cand.languages,
        "endpoint": cand.endpoint,
        "endpoint_kind_expected": cand.endpoint_kind,
        "tested_at": _now(),
        "levels": {
            "official_entry_reachable": False,
            "endpoint_reachable": False,
            "sample_obtained": False,
            "sample_parsed": False,
            "lts_stable": None,     # 单次探测不判定长期稳定
        },
    }

    host = host_of(cand.endpoint)
    # ---- 1. DNS ----
    dns = resolve_host(host)
    rec["dns"] = {"host": host, "ok": dns.ok, "addresses": dns.addresses,
                  "error": dns.error, "elapsed_ms": dns.elapsed_ms,
                  "registrable_domain": registrable_domain(host)}
    if not dns.ok:
        rec["failure"] = {"stage": "dns", "reason": "NXDOMAIN/解析失败",
                          "detail": dns.error}
        rec["recommended_strategy"] = "人工复核域名是否迁移；不要重试轰炸"
        rec["levels"]["official_entry_reachable"] = False
        return _finalize(rec, cand)

    # ---- 2. robots ----
    robots = check_robots(cand.endpoint, http.ua, http.get_text_probe)
    rec["robots"] = asdict(robots)
    if robots.status == "disallowed":
        rec["failure"] = {"stage": "policy", "reason": "robots.txt 明确禁止采集该路径",
                          "detail": robots.robots_url}
        rec["recommended_strategy"] = "仅人工访问 / 联系官方授权；程序化采集不执行"
        rec["policy_blocked"] = True
        return _finalize(rec, cand)
    if robots.crawl_delay and robots.crawl_delay > http.limiter.min_interval:
        http.limiter.min_interval = float(robots.crawl_delay)
        rec["robots"]["applied_crawl_delay"] = robots.crawl_delay

    # ---- 3. 入口请求 ----
    resp = http.get(cand.endpoint, extra_headers=cand.http_headers or None)
    rec["request"] = resp.as_record()
    rec["levels"]["official_entry_reachable"] = resp.status is not None and resp.status < 500
    if resp.error_type and resp.status is None:
        rec["failure"] = {"stage": "transport", "reason": resp.error_type,
                          "detail": resp.error_message}
        rec["recommended_strategy"] = (
            "TLS 证书/协议问题→记录并人工确认；连接超时→换网络出口再测；"
            "SSRF 拦截→不重试")
        return _finalize(rec, cand)
    if resp.status and resp.status >= 400:
        auth = detect_api_auth_requirement(resp.status, resp.headers, resp.content)
        rec["auth_probe"] = auth
        rec["failure"] = {"stage": "http", "reason": "HTTP %d" % resp.status,
                          "detail": resp.reason}
        rec["recommended_strategy"] = (
            "401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入"
            if auth["requires_auth"] else
            "4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告）")
        return _finalize(rec, cand)
    if resp.not_modified:
        rec["levels"]["endpoint_reachable"] = True
        rec["note"] = "304 Not Modified（增量采集可用）"
        return _finalize(rec, cand)

    rec["levels"]["endpoint_reachable"] = True
    det = sniff_format(resp.content, resp.content_type)
    rec["detect"] = {"format": det.fmt, "mime": det.mime, "encoding": det.encoding,
                     "evidence": det.evidence[:8], "warning": det.text_warning}
    rec["content"] = {
        "bytes": resp.bytes_received,
        "sha256": exact_hash(resp.content[:200000].decode("utf-8", "ignore")) if resp.content else "",
        "truncated": resp.truncated,
    }
    if store_snapshots is not None:
        store_snapshots[cand.candidate_id] = {"endpoint": cand.endpoint,
                                              "format": det.fmt,
                                              "bytes": len(resp.content)}

    fmt = det.fmt
    # 期望与实测不一致时记录（不强行成功）
    if cand.endpoint_kind in ("rss", "atom") and fmt not in ("rss", "atom"):
        rec.setdefault("warnings", []).append(
            "expected_feed_but_got_%s" % fmt)

    parse: dict[str, Any] = {}
    # ---- 4. 按格式解析 ----
    if fmt in ("rss", "atom", "rdf", "xml_other"):
        feed = parse_feed(resp.content)
        if fmt in ("rss", "atom", "rdf") or feed.ok:
            parse = {
                "kind": "feed",
                "version": feed.version,
                "feed_title": feed.feed_title,
                "entry_count": feed.entry_count,
                "date_field_coverage": feed.date_field_coverage,
                "content_field_coverage": feed.content_field_coverage,
                "bozo": feed.bozo,
                "bozo_exception": feed.bozo_exception,
                "items": [asdict(i) for i in feed.items[:10]],
            }
            rec["levels"]["sample_obtained"] = feed.entry_count >= MIN_LIST_ITEMS
            # 样本"解析成功"：条目有链接 + 有日期，或条目带正文
            if feed.items:
                with_link = sum(1 for i in feed.items if i.link)
                with_date = sum(1 for i in feed.items if i.published or i.updated)
                with_content = sum(1 for i in feed.items if i.content_len > MIN_USABLE_TEXT)
                rec["levels"]["sample_parsed"] = (
                    with_link >= 1 and (with_date >= 1 or with_content >= 1))
                parse["item_quality"] = {
                    "with_link": with_link, "with_date": with_date,
                    "with_content_gt_%d" % MIN_USABLE_TEXT: with_content,
                    "total_sampled": len(feed.items),
                }
        else:
            sm = parse_sitemap(resp.content)
            if sm.ok:
                parse = {"kind": "sitemap", **sm.to_dict()}
                rec["levels"]["sample_obtained"] = bool(sm.url_count or sm.child_count)
                # sitemapindex：本身不含 URL，但子 sitemap 列表完整 → 视为"可解析列表"
                rec["levels"]["sample_parsed"] = bool(sm.url_count > 0 or sm.child_count > 0)
                if sm.kind == "sitemapindex":
                    parse["note"] = "sitemapindex：需再取 1 层子 sitemap 才能得到内容 URL"
            else:
                parse = {"kind": "xml_unknown", "error": "not a feed and not a sitemap",
                         "preview": resp.content[:300].decode("utf-8", "replace")}
                rec["levels"]["sample_obtained"] = False
                rec["levels"]["sample_parsed"] = False

    elif fmt == "json":
        try:
            data = json.loads(resp.content.decode(det.encoding or "utf-8", errors="replace"))
            struct = _structural_json_scan(data)
            parse = {"kind": "json", "root_type": type(data).__name__,
                     "record_array": struct}
            rec["levels"]["sample_obtained"] = struct["count"] > 0
            cov = struct.get("coverage") or {}
            if struct.get("single_object"):
                # 单记录端点：title/date/url/id 命中 ≥2 且至少有一个"非 id"字段
                rec["levels"]["sample_parsed"] = bool(
                    sum(1 for k in ("title", "date", "url") if cov.get(k, 0) > 0) >= 2)
            else:
                rec["levels"]["sample_parsed"] = bool(
                    struct["count"] > 0 and (cov.get("title", 0) > 0.5) and
                    (cov.get("date", 0) > 0.3 or cov.get("url", 0) > 0.5))
        except Exception as exc:  # noqa: BLE001
            parse = {"kind": "json", "error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}
        rec["auth_probe"] = detect_api_auth_requirement(resp.status, resp.headers, resp.content)

    elif fmt == "html":
        html = resp.content.decode(det.encoding or "utf-8", errors="replace")
        feeds = detect_feed_in_html(resp.content)
        traf = extract_trafilatura(html, cand.endpoint)
        read = extract_readability(html, cand.endpoint)
        bs4r = extract_bs4_heuristic(html, cand.endpoint)
        d = extract_date_from_html(html, cand.endpoint)
        links = _collect_links(html, cand.endpoint)
        parse = {
            "kind": "html",
            "discovered_feeds": feeds,
            "list_link_count": len(links),
            "list_links_sample": links[:8],
            "extract": {"trafilatura": traf.to_dict(),
                        "readability": read.to_dict(),
                        "bs4_heuristic": bs4r.to_dict()},
            "date": d.to_dict(),
        }
        best_len = max(len(traf.text), len(read.text), len(bs4r.text))
        rec["levels"]["sample_obtained"] = bool(links) or best_len > 0
        if cand.endpoint_kind in ("html_detail", "pdf_doc"):
            rec["levels"]["sample_parsed"] = best_len >= MIN_USABLE_TEXT
        else:
            # 列表页判据（严格）：
            #   有 ≥2 条"带日期"的链接，或 ≥5 条链接且页面正文 ≥600 字符。
            #   仅凭 1 条链接 + 300 字符正文不足以证明"这是一个可增量采集的列表页"。
            dated = [l for l in links if l.get("date")]
            rec["levels"]["sample_parsed"] = (len(dated) >= 2) or (len(links) >= 5 and best_len >= 600)
            parse["list_quality"] = {"links": len(links), "dated_links": len(dated),
                                     "best_text_len": best_len}

    elif fmt == "pdf":
        pdf = extract_pdf(resp.content)
        parse = {"kind": "pdf", **pdf.to_dict()}
        rec["levels"]["sample_obtained"] = pdf.ok
        rec["levels"]["sample_parsed"] = pdf.ok and pdf.chars >= MIN_USABLE_TEXT

    elif fmt == "csv":
        text = resp.content.decode(det.encoding or "utf-8", errors="replace")
        lines = [l for l in text.splitlines() if l.strip()][:500]
        cols = lines[0].split(",") if lines else []
        parse = {"kind": "csv", "rows_sampled": max(0, len(lines) - 1), "columns": cols[:20],
                 "header": lines[0][:300] if lines else ""}
        rec["levels"]["sample_obtained"] = len(lines) > 1
        rec["levels"]["sample_parsed"] = len(lines) > 1 and len(cols) >= 2

    else:
        parse = {"kind": fmt, "note": "unsupported format for structural parsing"}
        rec["levels"]["sample_obtained"] = resp.bytes_received > 0

    rec["parse"] = parse

    # ---- 5. 详情页样本（每源最多 1 篇）----
    if detail and rec["levels"]["sample_obtained"]:
        target = _pick_detail_target(cand, parse)
        # 详情目标等于入口本身时不能用来"升级"判定（自引用会虚增通过率）
        self_reference = bool(target) and url_key(target) == url_key(cand.endpoint)
        if target and not self_reference:
            dresp = http.get(target, extra_headers=cand.http_headers or None)
            drec = {"url": target, "request": dresp.as_record()}
            if dresp.ok and dresp.content:
                ddet = sniff_format(dresp.content, dresp.content_type)
                drec["detect"] = {"format": ddet.fmt, "encoding": ddet.encoding}
                if ddet.fmt == "pdf":
                    pdf = extract_pdf(dresp.content)
                    drec["pdf"] = pdf.to_dict()
                    drec["text_chars"] = pdf.chars
                    drec["date"] = {"date": pdf.date_hint, "source": "pdf_text_scan"
                                    if pdf.date_hint else None, "confidence": 0.5 if pdf.date_hint else 0.0}
                else:
                    html = dresp.content.decode(ddet.encoding or "utf-8", errors="replace")
                    traf = extract_trafilatura(html, target)
                    read = extract_readability(html, target)
                    bs4r = extract_bs4_heuristic(html, target)
                    d = extract_date_from_html(html, target)
                    drec["extract"] = {"trafilatura": traf.to_dict(),
                                       "readability": read.to_dict(),
                                       "bs4_heuristic": bs4r.to_dict()}
                    drec["date"] = d.to_dict()
                    drec["text_chars"] = max(len(traf.text), len(read.text), len(bs4r.text))
                    drec["text_digest"] = content_digest_for_change(traf.text or read.text or bs4r.text)
                    drec["text_sample"] = (traf.text or read.text or bs4r.text)[:600]
                    if store_snapshots is not None:
                        store_snapshots["detail_" + cand.candidate_id] = {
                            "url": target, "format": "html", "text": (traf.text or read.text)[:20000],
                            "html_bytes": len(dresp.content)}
            rec["detail"] = drec
            if drec.get("text_chars", 0) >= MIN_USABLE_TEXT:
                rec["levels"]["sample_parsed"] = True

    rec["recommended_strategy"] = _recommend(cand, rec)
    return _finalize(rec, cand)


def _collect_links(html: str, base_url: str, limit: int = 60) -> list[dict]:
    from bs4 import BeautifulSoup

    out: list[dict] = []
    try:
        soup = BeautifulSoup(html[:1500000], "lxml")
    except Exception:  # noqa: BLE001
        return out
    seen = set()
    base_host = host_of(base_url)
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        full = urljoin(base_url, href)
        if not full.startswith("http"):
            continue
        h = host_of(full)
        if h != base_host:
            continue
        if re.search(r"\.(css|js|png|jpg|jpeg|gif|svg|ico|woff2?)(\?|$)", full, re.I):
            continue
        text = a.get_text(" ", strip=True)[:160]
        if len(text) < 4:
            continue
        key = full.split("#")[0]
        if key in seen:
            continue
        seen.add(key)
        date = None
        m = re.search(r"(20\d{2})[-/年.](0?[1-9]|1[0-2])[-/月.](0?[1-9]|[12]\d|3[01])", full + " " + text)
        if not m:
            # 中文政府站常见紧凑格式：/202611/t20261127_1965949.html
            m = re.search(r"(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])", full)
        if m:
            date = "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))
        out.append({"url": full, "text": text, "date": date})
        if len(out) >= limit:
            break
    return out


def _pick_detail_target(cand: Candidate, parse: dict) -> str | None:
    if cand.detail_url:
        return cand.detail_url
    if parse.get("kind") == "feed":
        for item in parse.get("items") or []:
            if item.get("link"):
                return item["link"]
    if parse.get("kind") == "json":
        struct = parse.get("record_array") or {}
        return None
    if parse.get("kind") == "html":
        for l in parse.get("list_links_sample") or []:
            return l.get("url")
    return None


def _recommend(cand: Candidate, rec: dict) -> str:
    lv = rec["levels"]
    fmt = (rec.get("detect") or {}).get("format")
    if rec.get("failure"):
        st = rec["failure"]["stage"]
        if st == "policy":
            return "人工/授权访问；不纳入自动采集"
        if st in ("dns", "transport"):
            return "标记 degraded，退避后复测；连续 3 次失败转 suspended"
        if st == "http":
            if rec.get("auth_probe", {}).get("requires_auth"):
                return "需要凭据：注册免费 Key 或申请机构授权后以 free_key/institutional 接入"
            return "核对入口迁移（站点改版/URL 变更），人工确认新入口"
    if not lv["sample_obtained"]:
        if (rec.get("detect") or {}).get("format") == "html" and cand.endpoint_kind in ("js_render", "html_list"):
            return "HTML 无静态条目 → 需要 JS 渲染（Playwright）或改用 sitemap/官方 API"
        return "入口可达但无结构 → 需专门适配器（选择器/分页/鉴权）"
    if fmt in ("rss", "atom", "rdf"):
        return "直接使用 feed 轮询；保留 ETag/Last-Modified 做增量"
    if fmt == "json":
        return "JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流"
    if fmt == "html":
        return "HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次"
    if fmt == "pdf":
        return "PDF 直接下载 + PyMuPDF 抽取；监控文件大小/页数漂移"
    if fmt == "csv":
        return "开放数据文件整体下载，按行级主键做增量比对"
    return "人工确认采集方式"


def _finalize(rec: dict, cand: Candidate) -> dict:
    lv = rec["levels"]
    score = 0
    score += 20 if lv["official_entry_reachable"] else 0
    score += 25 if lv["endpoint_reachable"] else 0
    score += 20 if lv["sample_obtained"] else 0
    score += 35 if lv["sample_parsed"] else 0

    # 声明接入方式与实测格式严重不符时，压低能力分（例如声明 JSON API 实为 HTML 页面）
    obs = (rec.get("detect") or {}).get("format")
    mismatch = False
    if obs and cand.endpoint_kind in ("json_api", "xml_api", "sitemap") and obs == "html":
        mismatch = True
    if obs and cand.endpoint_kind in ("rss", "atom") and obs not in ("rss", "atom", "rdf"):
        mismatch = True
    if mismatch:
        rec.setdefault("warnings", []).append(
            "kind_format_mismatch: declared=%s observed=%s" % (cand.endpoint_kind, obs))
        score = min(score, 60)   # 最高只给 adapter_needed

    rec["capability_score"] = score
    rec["capability_class"] = (
        "direct" if score >= 90 else
        "adapter_needed" if score >= 60 else
        "limited" if score >= 20 else
        "manual_only"
    )
    if not rec.get("failure"):
        if score >= 90:
            rec["failure"] = None
        elif lv["sample_obtained"]:
            rec["failure"] = {"stage": "parse", "reason": "条目可得但字段/正文不足",
                              "detail": "check parse section"}
        elif lv["endpoint_reachable"]:
            rec["failure"] = {"stage": "discovery", "reason": "入口 2xx 但未发现可解析条目",
                              "detail": "check detect/parse section"}
    rec["reproducible"] = (
        "python -m se_v06.cli probe --url %s --kind %s" % (cand.endpoint, cand.endpoint_kind))
    return rec
