"""test_text.py —— 文本/URL/去重基础函数（不依赖数据库）"""
from __future__ import annotations

from app.processing import rules
from app.processing.text import (canonical_url, clean_html_text, content_hash, detect_language,
                                 normalize_for_hash, sim_ratio, sanitize_html)


def test_canonical_url_strips_tracking_and_case():
    a = canonical_url("HTTPS://WWW.Example.com/News/Item/?utm_source=x&id=3#frag")
    assert a == "https://example.com/News/Item?id=3"
    assert canonical_url("https://example.com/a/") == "https://example.com/a"


def test_detect_language_basic():
    assert detect_language("中国半导体出口管制新规发布") == "zh"
    assert detect_language("semiconductor export controls announced today") == "en"
    assert detect_language("半導体の輸出管理体制について") == "ja"


def test_clean_html_and_sanitize():
    html = "<div><script>alert(1)</script><b>Hello</b> &amp; <i>world</i></div>"
    assert clean_html_text(html) == "Hello & world"
    safe = sanitize_html('<p onclick="evil()">ok</p><script>bad()</script>')
    assert "onclick" not in safe and "script" not in safe and "ok" in safe


def test_content_hash_stable_and_sensitive():
    h1 = content_hash("标题", "正文内容" * 50)
    h2 = content_hash("标题", "正文内容" * 50)
    h3 = content_hash("标题2", "正文内容" * 50)
    assert h1 == h2 != h3


def test_sim_ratio_thresholds():
    assert sim_ratio("苹果发布 M6 芯片", "苹果发布M6芯片") > 0.95
    assert sim_ratio("Apple ships M6", "Senate passes budget bill") < 0.5


def test_normalize_for_hash_ignores_punctuation():
    assert normalize_for_hash("Hello, World!") == normalize_for_hash("hello world")


def test_prefilter_rejects_nav_and_ads_keeps_thin():
    keep, why = rules.prefilter("首页", "x" * 300, "", "https://a.com")
    assert not keep and "导航" in why
    keep, why = rules.prefilter("Great offer", "buy now discount code inside " * 10, "", "https://a.com")
    assert not keep and "广告" in why
    # 正文缺失但标题有信息 → 必须保留（任务书要求标注正文缺失而不是丢弃）
    keep, why = rules.prefilter("Fed raises rates by 25bp", "", "", "https://a.com")
    assert keep and why is None
