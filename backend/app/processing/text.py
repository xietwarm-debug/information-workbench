"""
text.py —— 文本与 URL 规范化、清洗、语言识别、相似度

这些函数是去重、搜索、AI 输入前置处理的共同基础，必须保持纯函数（便于单测）。
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
                   "utm_id", "gclid", "fbclid", "yclid", "mc_cid", "mc_eid", "spm",
                   "ref", "referrer", "from", "source", "_hsenc", "_hsmi", "igshid"}

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
LATIN_RE = re.compile(r"[A-Za-z]")
CYRILLIC_RE = re.compile(r"[\u0400-\u04ff]")
ARABIC_RE = re.compile(r"[\u0600-\u06ff]")
KANA_RE = re.compile(r"[\u3040-\u30ff]")
HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.I | re.S)
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"[ \t\u00a0\u3000]+")
NL_RE = re.compile(r"\n{3,}")
HTML_ESCAPE = {"&nbsp;": " ", "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"',
               "&#39;": "'", "&apos;": "'", "&mdash;": "—", "&ndash;": "–", "&hellip;": "…"}


def canonical_url(url: str) -> str:
    """去掉跟踪参数、锚点、末尾斜杠，统一小写 host，用于精确去重"""
    if not url:
        return ""
    try:
        p = urlparse(url.strip())
    except ValueError:
        return url.strip()
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=False)
         if k.lower() not in TRACKING_PARAMS]
    path = re.sub(r"/+$", "", p.path or "/")
    netloc = p.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    return urlunparse((p.scheme.lower() or "https", netloc, path, "", urlencode(q), ""))


def clean_html_text(html: str) -> str:
    if not html:
        return ""
    s = SCRIPT_STYLE_RE.sub(" ", html)
    s = TAG_RE.sub(" ", s)
    for k, v in HTML_ESCAPE.items():
        s = s.replace(k, v)
    s = unicodedata.normalize("NFKC", s)
    s = WS_RE.sub(" ", s)
    return NL_RE.sub("\n\n", s).strip()


def sanitize_html(html: str) -> str:
    """极简白名单清洗：去掉脚本/样式/事件属性/iframe，保留基本排版标签"""
    if not html:
        return ""
    s = SCRIPT_STYLE_RE.sub("", html)
    s = re.sub(r"<iframe[^>]*>.*?</iframe>", "", s, flags=re.I | re.S)
    s = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", s, flags=re.I)
    s = re.sub(r"javascript:", "", s, flags=re.I)
    return s


def detect_language(text: str) -> str | None:
    """粗粒度语言识别（足够用于筛选与展示，不追求学术精度）"""
    if not text:
        return None
    sample = text[:2000]
    counts = {
        "zh": len(CJK_RE.findall(sample)),
        "ja": len(KANA_RE.findall(sample)),
        "ko": len(HANGUL_RE.findall(sample)),
        "ru": len(CYRILLIC_RE.findall(sample)),
        "ar": len(ARABIC_RE.findall(sample)),
        "en": len(LATIN_RE.findall(sample)),
    }
    if counts["ja"] > 3:
        return "ja"
    if counts["ko"] > 3:
        return "ko"
    if counts["zh"] > max(3, counts["en"] // 4):
        return "zh"
    if counts["ru"] > 10:
        return "ru"
    if counts["ar"] > 10:
        return "ar"
    if counts["en"] > 10:
        return "en"
    return None


def content_hash(title: str, body: str, published_iso: str | None = None) -> str:
    """内容指纹：标题 + 正文前 4000 字（+ 发布时间）。
    不含 +published 时更利于识别"同一内容被重新发布"。"""
    base = "|".join([normalize_for_hash(title), normalize_for_hash(body[:4000])])
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def normalize_for_hash(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"[\s\u200b-\u200d\ufeff]+", "", s)
    s = re.sub(r"[“”\"'‘’·•,，。.、;；:：!！?？()（）\[\]【】<>《》-]", "", s)
    return s


def sim_ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, normalize_for_hash(a)[:400],
                           normalize_for_hash(b)[:400]).ratio()


def first_sentence(text: str, max_len: int = 220) -> str:
    t = (text or "").strip()
    if not t:
        return ""
    m = re.split(r"(?<=[。！？.!?])\s+", t, maxsplit=1)
    s = m[0] if m else t
    return (s[:max_len] + "…") if len(s) > max_len else s


def guess_meta(html: str) -> dict:
    """从 HTML 头部抓取 og/meta 信息（正文提取失败时的兜底）"""
    out: dict[str, str] = {}
    if not html:
        return out
    head = html[:60000]
    for prop, key in (("og:title", "title"), ("og:description", "description"),
                      ("article:published_time", "published"),
                      ("og:url", "url"), ("og:site_name", "site")):
        m = re.search(r'<meta[^>]+(?:property|name)=["\']%s["\'][^>]+content=["\']([^"\']+)'
                      % re.escape(prop), head, re.I)
        if m:
            out[key] = clean_html_text(m.group(1))
    m = re.search(r"<title[^>]*>(.*?)</title>", head, re.I | re.S)
    if m and "title" not in out:
        out["title"] = clean_html_text(m.group(1))
    m = re.search(r"<html[^>]+lang=[\"']([a-zA-Z-]{2,10})", head, re.I)
    if m:
        out["lang"] = m.group(1)[:2].lower()
    return out
