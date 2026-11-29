"""
test_se_v06.py — se_v06 工具箱的离线自动化测试（不访问外网）。

覆盖：
  * safety: SSRF 网段判定、协议白名单
  * registry: URL 规范化、稳定 ID、独立性计数、镜像候选发现、质量评分
  * detect: 格式识别与编码解码
  * feeds: RSS/Atom 解析与字段覆盖率
  * html_extract: 适配器在构造页面上的行为
  * dates: 发布日期瀑布（JSON-LD / meta / time / URL）
  * fingerprint: 精确/近似重复判定
  * pdf_extract: 非法 PDF 的错误路径
  * sitemap: urlset / sitemapindex
  * gemini_validate: schema + 语义 + 重复 + 状态一致性
  * report: 聚合口径
运行：pytest -q tests/test_se_v06.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from se_v06 import dates, detect, feeds, fingerprint, gemini_validate, html_extract, pdf_extract, registry, report, safety, sitemap  # noqa: E402

RSS_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<title>Sample Feed</title><link>https://example.gov/</link><language>en</language>
<item><title>First item</title><link>https://example.gov/a</link>
<description>Hello world</description>
<pubDate>Wed, 26 Nov 2026 10:00:00 GMT</pubDate><guid>urn:1</guid></item>
<item><title>Second item</title><link>https://example.gov/b</link>
<pubDate>Thu, 27 Nov 2026 11:30:00 GMT</pubDate><guid>urn:2</guid></item>
</channel></rss>"""

ATOM_SAMPLE = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<title>Atom Sample</title><link href="https://example.org/"/>
<entry><title>E1</title><link rel="alternate" href="https://example.org/e1"/>
<updated>2026-11-25T08:00:00Z</updated><id>tag:x,2026:1</id>
<content type="html">&lt;p&gt;body text&lt;/p&gt;</content></entry>
</feed>"""

HTML_ARTICLE = """<!doctype html><html lang="zh-CN"><head>
<meta charset="utf-8"><title>测试文章标题 - 某部门</title>
<meta property="article:published_time" content="2026-11-20T09:30:00+08:00">
<script type="application/ld+json">{"@context":"https://schema.org","@type":"NewsArticle",
"datePublished":"2026-11-20T09:30:00+08:00","headline":"测试文章标题"}</script>
</head><body>
<nav><a href="/">首页</a><a href="/login">登录</a><a href="/about">关于我们</a></nav>
<div class="article-content"><h1>测试文章标题</h1>
<p>这是第一段正文内容，用于验证正文抽取的段落识别能力。这里补充一些长度以使正文达到可用阈值。</p>
<p>这是第二段正文，包含数字 2026 和单位信息，用于验证表格与数字保留情况。继续填充文本以满足最小长度要求。</p>
<table><tr><th>指标</th><th>数值</th></tr><tr><td>产量</td><td>120</td></tr></table>
</div>
<footer>Copyright 2026 版权所有 隐私政策</footer>
</body></html>"""


# ---------------------------------------------------------------- safety
def test_scheme_whitelist():
    assert safety.check_scheme("https://example.com/x") == "example.com"
    for bad in ("file:///etc/passwd", "ftp://example.com", "gopher://x:70/_"):
        with pytest.raises(safety.UnsafeURLError):
            safety.check_scheme(bad)


@pytest.mark.parametrize("ip,expected", [
    ("10.0.0.1", False),
    ("127.0.0.1", False),
    ("169.254.169.254", False),
    ("192.168.1.1", False),
    ("100.64.1.1", False),
    ("::1", False),
    ("fd00::1", False),
    ("8.8.8.8", True),
    ("2606:4700::1111", True),
])
def test_public_ip_classification(ip, expected):
    assert safety.is_public_ip(ip) is expected


# -------------------------------------------------------------- registry
def test_normalize_url_rules():
    n = registry.normalize_url
    assert n("HTTPS://Example.COM:443/A/B/?utm_source=x&b=2&a=1#frag") == \
        "https://example.com/A/B/?a=1&b=2"
    assert n("https://example.com") == "https://example.com/"
    assert n("https://example.com/index.html") == "https://example.com/"
    assert n("https://example.com/Path//Double") == "https://example.com/Path/Double/"
    # 跟踪参数被剥离
    assert "utm_" not in n("https://e.com/p?utm_campaign=z&id=3")
    # 无 scheme 自动补 https
    assert n("example.com/news") == "https://example.com/news/"


def test_url_key_ignores_scheme():
    assert registry.url_key("http://example.com/a") == registry.url_key("https://example.com/a")


def test_registrable_domain():
    rd = registry.registrable_domain
    assert rd("rss.arxiv.org") == "arxiv.org"
    assert rd("eutils.ncbi.nlm.nih.gov") == "nih.gov"
    assert rd("www.stats.gov.cn") == "stats.gov.cn"
    assert rd("data.api.gov.uk") == "api.gov.uk"
    assert rd("example.com") == "example.com"


def test_ids_are_stable_and_typed():
    a1 = registry.make_id("source", "https://a.example/x")
    a2 = registry.make_id("source", "https://a.example/x")
    assert a1 == a2 and a1.startswith("src_") and len(a1) == 4 + 16
    assert registry.make_id("organization", "x") != registry.make_id("publisher", "x")
    with pytest.raises(ValueError):
        registry.make_id("unknown_kind", "x")


def test_independence_count_levels():
    recs = [
        {"source_id": "s1", "organization_id": "o1", "source_group_id": "g1"},
        {"source_id": "s2", "organization_id": "o1", "source_group_id": "g1"},
        {"source_id": "s3", "organization_id": "o2", "source_group_id": "g2"},
    ]
    assert registry.independence_count(recs, "org") == 2
    assert registry.independence_count(recs, "group") == 2
    inf = registry.inflation_report(recs)
    assert inf["source_count"] == 3 and inf["organization_count"] == 2
    assert inf["naive_inflation_ratio"] == 1.5


def test_duplicate_and_conflict_detection():
    r1 = registry.SourceRecord("src_a", "org_1", "pub_1", endpoint="https://a.com/feed/")
    r2 = registry.SourceRecord("src_b", "org_1", "pub_1", endpoint="http://a.com/feed")
    dups = registry.find_duplicate_endpoints([r1, r2])
    assert dups and len(dups[0]["source_ids"]) == 2
    r3 = registry.SourceRecord("src_a", "org_2", "pub_2", endpoint="https://b.com/feed/")
    assert registry.find_identity_conflicts([r1, r3])


def test_mirror_candidate_rules():
    recs = [
        registry.SourceRecord("s1", "o1", "p1", endpoint="https://www.a.com/rss"),
        registry.SourceRecord("s2", "o1", "p1", endpoint="https://news.a.com/rss"),
    ]
    out = registry.find_mirror_candidates(recs)
    assert any(o["rule"] == "R1_same_registrable_domain" for o in out)
    # R3: same path, different host
    recs2 = [
        registry.SourceRecord("s1", "o1", "p1", endpoint="https://mirror1.com/rss/news.xml"),
        registry.SourceRecord("s2", "o2", "p2", endpoint="https://mirror2.com/rss/news.xml"),
    ]
    out2 = registry.find_mirror_candidates(recs2)
    assert any(o["rule"] == "R3_same_path_different_host" for o in out2)


def test_quality_score_tiers():
    best = registry.quality_score({k: 1.0 for k in registry.QUALITY_WEIGHTS})
    assert best == (100.0, "A")
    worst = registry.quality_score({})
    assert worst[0] == 0.0 and worst[1] == "E"
    mid = registry.quality_score({"access": 1, "metadata": 1, "freshness": 1,
                                  "authority": 1, "stability": 0, "legal": 1})
    assert 80 <= mid[0] < 100


def test_status_transition_table_complete():
    for st in registry.STATUSES:
        assert st in registry.STATUS_TRANSITIONS
    assert "likely_dead" in registry.STATUS_TRANSITIONS["probed"]


# ---------------------------------------------------------------- detect
def test_sniff_formats():
    assert detect.sniff_format(RSS_SAMPLE).fmt == "rss"
    assert detect.sniff_format(ATOM_SAMPLE).fmt == "atom"
    assert detect.sniff_format(b"%PDF-1.7\n...").fmt == "pdf"
    assert detect.sniff_format(b'{"a":1}').fmt == "json"
    assert detect.sniff_format(HTML_ARTICLE.encode()).fmt == "html"
    assert detect.sniff_format(b"a,b,c\n1,2,3\n4,5,6\n").fmt == "csv"
    assert detect.sniff_format(b"").fmt == "empty"
    sm = b'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></urlset>'
    assert detect.sniff_format(sm).fmt == "xml_other"


def test_encoding_chain_gb18030_meta():
    body = '<html><head><meta charset="gb18030"></head><body>中文内容测试</body></html>'
    raw = body.encode("gb18030")
    det = detect.decode_bytes(raw, "text/html")
    assert "gb18030" in det.encoding.lower() or "gbk" in det.encoding.lower()
    assert "中文内容测试" in raw.decode(det.encoding, errors="replace")


def test_auth_requirement_detection():
    out = detect.detect_api_auth_requirement(401, {"WWW-Authenticate": "Bearer"}, b"")
    assert out["requires_auth"] is True
    out2 = detect.detect_api_auth_requirement(200, {}, b'{"results":[]}')
    assert out2["requires_auth"] is False


# ----------------------------------------------------------------- feeds
def test_feed_parse_and_coverage():
    f = feeds.parse_feed(RSS_SAMPLE)
    assert f.ok and f.entry_count == 2 and f.version.startswith("rss")
    assert f.date_field_coverage["with_published"] == 1.0
    assert f.content_field_coverage["with_link"] == 1.0
    a = feeds.parse_feed(ATOM_SAMPLE)
    assert a.ok and a.entry_count == 1
    assert a.items[0].link == "https://example.org/e1"
    assert a.content_field_coverage["with_content"] == 1.0


def test_feed_parse_failure_is_reported():
    f = feeds.parse_feed(b"<html><body>not a feed</body></html>")
    assert f.ok is False and f.parse_error


def test_feed_discovery_in_html():
    html = '<link rel="alternate" type="application/rss+xml" href="/feed.xml" title="RSS">'
    found = feeds.detect_feed_in_html(html.encode())
    assert found and found[0].startswith("/feed.xml")


# ------------------------------------------------------------ html_extract
def test_three_adapters_extract_body_and_skip_nav():
    res = html_extract.run_all(HTML_ARTICLE, "https://example.gov/news/1")
    for name, r in res.items():
        assert r.ok, "%s failed: %s" % (name, r.error)
    traf = res["trafilatura"]
    assert "第一段正文" in traf.text
    assert "版权所有" not in traf.text or traf.metrics.get("nav_ratio", 0) <= 0.25
    assert traf.title


def test_selector_adapter_respects_config():
    r = html_extract.extract_selector(HTML_ARTICLE, ["div.article-content"])
    assert r.ok and "第一段正文" in r.text
    r2 = html_extract.extract_selector(HTML_ARTICLE, [])
    assert r2.ok is False


def test_metrics_detect_navigation_noise():
    noisy = "\n".join(["首页", "登录", "注册", "订阅", "分享", "评论"] * 3)
    m = html_extract._text_metrics(noisy)
    assert m["nav_ratio"] > 0.5


# ----------------------------------------------------------------- dates
def test_date_from_jsonld_and_meta():
    d = dates.extract_date_from_html(HTML_ARTICLE, "https://example.gov/news/1")
    assert d.date is not None
    assert d.source == "jsonld"
    assert d.date.startswith("2026-11-20")


def test_date_from_time_tag_only():
    html = '<html><body><time datetime="2026-10-01T08:00:00Z">10月1日</time><p>body</p></body></html>'
    d = dates.extract_date_from_html(html, "https://x.example/a")
    assert d.date and d.source == "time_tag"


def test_date_from_url_pattern():
    d = dates.extract_date_from_html("<html><body><p>no meta</p></body></html>",
                                     "https://example.gov/2026/07/15/news.html")
    assert d.date and d.date.startswith("2026-07-15")


def test_date_absent_stays_none():
    d = dates.extract_date_from_html("<html><body><p>text only</p></body></html>",
                                     "https://example.gov/news")
    assert d.date is None
    assert "no_date_signal" in d.warnings


def test_future_date_is_flagged():
    html = ('<html><head><meta property="article:published_time" content="2099-01-01T00:00:00Z">'
            "</head><body><p>x</p></body></html>")
    d = dates.extract_date_from_html(html, "https://x.example/a")
    assert any("future_date" in w for w in d.warnings)


# ----------------------------------------------------------- fingerprint
def test_fingerprint_exact_and_near_dup():
    a = "国家统计局发布2026年10月工业增加值同比增长5.3%，制造业投资保持较快增长。" * 3
    b = a.replace("5.3", "5.4")
    assert fingerprint.compare(a, a).verdict == "exact"
    v = fingerprint.compare(a, b)
    assert v.verdict in ("near_dup", "similar_topic")
    c = "OpenAI announced a new reasoning model with improved math benchmark scores today." * 3
    assert fingerprint.compare(a, c).verdict == "distinct"


def test_fingerprint_does_not_merge_translations():
    zh = "国家统计局今日发布数据显示工业增加值同比增长百分之五点三。" * 3
    en = "The National Bureau of Statistics reported industrial output up 5.3 percent year on year." * 3
    assert fingerprint.compare(zh, en).verdict == "distinct"


def test_change_digest_stability():
    d1 = fingerprint.content_digest_for_change("abc  def")
    d2 = fingerprint.content_digest_for_change("abc def")
    assert d1 == d2


# ------------------------------------------------------------------- pdf
def test_pdf_invalid_bytes_reports_error():
    r = pdf_extract.extract_pdf(b"not a pdf at all")
    assert r.ok is False and r.error


# --------------------------------------------------------------- sitemap
def test_sitemap_urlset_and_index():
    urlset = b"""<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <url><loc>https://a.example/1</loc><lastmod>2026-11-01</lastmod></url>
    <url><loc>https://a.example/2</loc></url></urlset>"""
    s = sitemap.parse_sitemap(urlset)
    assert s.ok and s.kind == "urlset" and s.url_count == 2 and s.with_lastmod == 1
    idx = b"""<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <sitemap><loc>https://a.example/s1.xml</loc></sitemap></sitemapindex>"""
    s2 = sitemap.parse_sitemap(idx)
    assert s2.ok and s2.kind == "sitemapindex" and s2.child_count == 1
    assert sitemap.discover_from_robots("User-agent: *\nSitemap: https://a.example/sm.xml") == \
        ["https://a.example/sm.xml"]


# ------------------------------------------------------- gemini_validate
def _good_record(**over) -> dict:
    rec = {
        "source_id": "src_aaaaaaaaaaaaaaaa",
        "organization_id": "org_aaaaaaaaaaaaaaaa",
        "publisher_id": "pub_aaaaaaaaaaaaaaaa",
        "source_group_id": "src_aaaaaaaaaaaaaaaa",
        "independence_key": "org_aaaaaaaaaaaaaaaa",
        "display_name": "Example Feed",
        "organization_name": "Example Org",
        "publisher_name": "Example Publisher",
        "country": "US",
        "languages": ["en"],
        "domain_category": "research",
        "endpoint": "https://example.gov/feed.xml",
        "endpoint_kind": "rss",
        "observed_format": "rss",
        "access_mode": "open",
        "status": "verified",
        "evidence": ["https://example.gov/"],
        "probe": {"sample_parsed": True, "sample_obtained": True, "endpoint_reachable": True,
                  "official_entry_reachable": True, "lts_stable": None, "date_available": True},
        "verification": {"method": "live_probe", "verified_at": "2026-11-29T00:00:00Z",
                         "needs_manual_review": False},
        "quality": {"access": 1, "metadata": 1, "freshness": 1, "authority": 1,
                    "stability": 0.5, "legal": 0.9, "score": 88.0, "tier": "A"},
    }
    rec.update(over)
    return rec


def test_validate_good_record_has_no_errors():
    out = gemini_validate.validate_records([_good_record()],
                                           ROOT.parents[1] / "docs/v0.6/source_engineering/06_SOURCE_REGISTRY_SCHEMA.json")
    errs = [i for i in out.issues if i.severity == "error"]
    assert not errs, [e.message for e in errs]


def test_validate_missing_fields_and_bad_url():
    bad = _good_record(endpoint="example.gov/feed", organization_name="")
    bad.pop("publisher_name")
    out = gemini_validate.validate_records([bad])
    codes = {i.code for i in out.issues}
    assert "MISSING_FIELD" in codes and "URL_SCHEME" in codes


def test_validate_rejects_blank_evidence_for_verified():
    rec = _good_record(evidence=[])
    out = gemini_validate.validate_records([rec])
    assert any(i.code == "NO_EVIDENCE" for i in out.issues)


def test_validate_kind_format_mismatch_and_lts_overclaim():
    rec = _good_record(endpoint_kind="json_api", observed_format="html")
    rec["probe"] = dict(rec["probe"], lts_stable=True)
    out = gemini_validate.validate_records([rec])
    codes = {i.code for i in out.issues}
    assert "KIND_FORMAT_MISMATCH" in codes and "LTS_OVERCLAIM" in codes


def test_validate_duplicate_endpoint_detected():
    a = _good_record()
    # 同资源不同 scheme（http/https 应视为同一入口）
    b = _good_record(source_id="src_bbbbbbbbbbbbbbbb", display_name="Dup",
                     endpoint="http://example.gov/feed.xml")
    out = gemini_validate.validate_records([a, b])
    assert out.duplicates and any(i.code == "DUPLICATE_ENDPOINT" for i in out.issues)


def test_validate_ranking_orders_by_probe_and_quality():
    weak = _good_record(source_id="src_cccccccccccccccc", display_name="Weak",
                        quality={"score": 40, "tier": "D"}, status="probed",
                        probe={"sample_parsed": False, "sample_obtained": False})
    strong = _good_record()
    out = gemini_validate.validate_records([weak, strong])
    assert out.ranked[0]["display_name"] == "Example Feed"


def test_validate_incremental_state_produces_no_task():
    rec = _good_record()
    first = gemini_validate.validate_records([rec], None, None)
    assert first.probe_tasks
    state = {"validated": {rec["source_id"]: {"fingerprint": first.records[0]["_fingerprint"]}}}
    second = gemini_validate.validate_records([_good_record()], None, state)
    assert second.probe_tasks == []
    assert any(i.code == "UNCHANGED" for i in second.issues)


def test_validate_csv_input(tmp_path):
    csv_path = tmp_path / "in.csv"
    csv_path.write_text("source_id,display_name,endpoint,endpoint_kind\n"
                        "src_x,Name,https://e.com/f.xml,rss\n", encoding="utf-8")
    rows = gemini_validate.load_input(csv_path)
    assert rows[0]["source_id"] == "src_x"


# ---------------------------------------------------------------- report
def test_report_summary_and_csv(tmp_path):
    recs = [
        {"candidate_id": "a", "display_name": "A", "domain_category": "research",
         "endpoint_kind_expected": "rss", "levels": {"official_entry_reachable": True,
                                                     "endpoint_reachable": True,
                                                     "sample_obtained": True,
                                                     "sample_parsed": True},
         "request": {"status": 200, "elapsed_ms": 100, "bytes_received": 1000},
         "detect": {"format": "rss"}, "parse": {"kind": "feed", "entry_count": 10},
         "detail": {"text_chars": 1200, "date": {"date": "2026-11-01"}},
         "capability_class": "direct"},
        {"candidate_id": "b", "display_name": "B", "domain_category": "health",
         "endpoint_kind_expected": "html_list", "levels": {"official_entry_reachable": True,
                                                           "endpoint_reachable": False,
                                                           "sample_obtained": False,
                                                           "sample_parsed": False},
         "request": {"status": 403, "elapsed_ms": 50, "bytes_received": 200},
         "detect": {"format": None}, "parse": {"kind": "unknown"},
         "failure": {"stage": "http", "reason": "HTTP 403"},
         "capability_class": "manual_only"},
    ]
    s = report.summarize(recs)
    assert s["total"] == 2
    assert s["levels"]["sample_parsed"]["count"] == 1
    assert "http/HTTP 403" in s["failure_stages"]
    out_csv = tmp_path / "out.csv"
    report.write_csv(recs, out_csv)
    assert "sample_parsed" in out_csv.read_text(encoding="utf-8-sig")


# ------------------------------------------------------------- probe unit
def test_probe_structural_json_scan():
    from se_v06.probe import _structural_json_scan

    data = {"meta": {"n": 1}, "results": [
        {"title": "t1", "published": "2026-01-01", "link": "https://x/1"},
        {"title": "t2", "published": "2026-01-02", "link": "https://x/2"},
    ]}
    s = _structural_json_scan(data)
    assert s["count"] == 2 and s["path"].endswith("results")
    assert s["coverage"]["title"] == 1.0 and s["coverage"]["date"] == 1.0
    assert s["coverage"]["url"] == 1.0


def test_probe_collect_links_filters_and_dates():
    from se_v06.probe import _collect_links

    html = ('<html><body>'
            '<a href="/2026/05/01/a.html">A title here</a>'
            '<a href="https://other.example/b">B offsite</a>'
            '<a href="/style.css">css</a>'
            '<a href="#x">anchor</a>'
            "</body></html>")
    links = _collect_links(html, "https://example.gov/news/")
    assert len(links) == 1
    assert links[0]["date"] == "2026-05-01"

# ------------------------------------------------------- rate limiter (回归)
def test_rate_limiter_does_not_accumulate():
    """回归：HostRateLimiter 曾把 wait_s 重复计入 next_allowed，导致间隔按 n×interval 增长。

    Stage F 本地实测：1.625 → 3.407 → 4.734 → 6.453 秒（应为常数）。
    这里用 0.05s 间隔连续取 5 次，要求扣除首次后的间隔都落在 [1.0, 3.0]×interval。
    """
    import time as _t

    from se_v06.fetch import HostRateLimiter

    lim = HostRateLimiter(min_interval=1.0)   # 硬下限 1.0s，测试用最短间隔
    gaps = []
    for _ in range(5):
        t0 = _t.monotonic()
        lim.wait("example.com")
        gaps.append(_t.monotonic() - t0)
    steady = gaps[1:]
    assert all(g < 1.6 for g in steady), gaps
    # 单调累加的缺陷会让最后一个间隔 > 3 倍首个间隔
    assert steady[-1] < steady[0] * 3, gaps
