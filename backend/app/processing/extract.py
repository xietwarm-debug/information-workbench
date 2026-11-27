"""
extract.py —— 正文提取

策略（按成本从低到高）：
1. feed 自带全文（content:encoded / Atom content）→ 直接清洗；
2. 官方 API 的摘要字段 → 作为 summary，正文标记 partial；
3. 抓原网页 → trafilatura 提取正文；
4. 都失败 → 保留标题与摘要，extraction_status='failed'，并在 UI 明确标注"正文缺失"。

合规：不绕过付费墙/登录；遇到此类页面直接标记，不再尝试其他提取路径。
"""
from __future__ import annotations

from dataclasses import dataclass

import trafilatura

from .text import clean_html_text, detect_language, guess_meta, sanitize_html

PAYWALL_MARKERS = ("subscribe to read", "subscribers only", "subscriber-only",
                   "this content is for subscribers", "purchase this article",
                   "already a subscriber", "登录后阅读", "付费阅读", "订阅后可见")


@dataclass
class ExtractResult:
    status: str                 # ok / partial / failed / skipped
    content: str = ""           # 纯文本正文
    html: str = ""              # 清洗后的 HTML（用于安全渲染）
    language: str | None = None
    title: str | None = None
    published_hint: str | None = None
    note: str | None = None


def from_feed_html(html: str, title_hint: str | None = None) -> ExtractResult:
    if not html or len(clean_html_text(html)) < 120:
        return ExtractResult(status="failed", note="feed 正文过短")
    text = clean_html_text(html)
    return ExtractResult(status="ok", content=text, html=sanitize_html(html),
                         language=detect_language(text), title=title_hint,
                         note="来自 feed 全文")


def from_summary_only(summary: str, note: str = "仅有摘要/描述，正文缺失") -> ExtractResult:
    text = clean_html_text(summary)
    if not text:
        return ExtractResult(status="failed", note="无摘要也无正文")
    return ExtractResult(status="partial", content=text, html="", language=detect_language(text),
                         note=note)


def from_webpage(url: str, html: str) -> ExtractResult:
    """从原始网页 HTML 提取正文（html 已由调用方抓取，便于测试与复用）"""
    low = html[:200000].lower()
    for m in PAYWALL_MARKERS:
        if m in low:
            return ExtractResult(status="skipped", note="页面疑似付费墙，未做提取（不绕过）")
    text = ""
    try:
        text = trafilatura.extract(html, include_comments=False, include_tables=True,
                                   favor_recall=True, url=url) or ""
    except Exception as e:  # noqa: BLE001
        return ExtractResult(status="failed", note="trafilatura 异常：%s" % str(e)[:120])
    meta = guess_meta(html)
    if not text or len(text) < 120:
        desc = meta.get("description") or ""
        if desc:
            return ExtractResult(status="partial", content=desc, language=detect_language(desc),
                                 title=meta.get("title"), note="正文提取不足，回落到 meta 描述")
        return ExtractResult(status="failed", note="正文提取结果为空或过短",
                             title=meta.get("title"))
    return ExtractResult(status="ok", content=text, html="",
                         language=meta.get("lang") or detect_language(text),
                         title=meta.get("title"), published_hint=meta.get("published"),
                         note="trafilatura 网页提取")
