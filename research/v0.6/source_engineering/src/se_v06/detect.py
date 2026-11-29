"""
detect.py — 响应内容类型识别与编码检测。

不做"猜格式"式的花活：先看 HTTP header，再看 magic bytes，最后才看正文特征。
所有判断都返回 evidence 字符串，便于报告里复现。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

FEED_CONTENT_TYPES = (
    "application/rss+xml", "application/atom+xml", "application/rdf+xml",
    "application/x-rss+xml", "text/xml", "application/xml",
)

FORMAT_NAMES = (
    "rss", "atom", "rdf", "xml_other", "json", "html", "pdf", "csv",
    "text", "binary", "empty", "unknown",
)


@dataclass
class Detection:
    fmt: str
    encoding: str = ""
    encoding_source: str = ""
    charset_from_header: str | None = None
    evidence: list[str] = field(default_factory=list)
    mime: str = ""
    text_warning: str | None = None


def charset_from_content_type(content_type: str) -> str | None:
    m = re.search(r"charset\s*=\s*\"?([\w\-:.]+)\"?", content_type or "", re.I)
    return m.group(1).lower() if m else None


def decode_bytes(data: bytes, content_type: str = "") -> Detection:
    """按 header → BOM → 统计检测的顺序解码，并记录每步依据。"""
    ev: list[str] = []
    header_cs = charset_from_content_type(content_type)
    if header_cs:
        ev.append("charset_from_header=%s" % header_cs)

    # BOM
    for bom, name in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")):
        if data.startswith(bom):
            ev.append("bom=%s" % name)
            header_cs = header_cs or name

    text: str | None = None
    used = ""
    if header_cs:
        try:
            text = data.decode(header_cs, errors="replace")
            used = header_cs
            ev.append("decoded_with_header_charset")
        except (LookupError, UnicodeDecodeError):
            ev.append("header_charset_decode_failed")

    if text is None:
        # 正文内 meta charset（HTML 早期声明）
        head = data[:4096]
        m = re.search(rb"charset\s*=\s*[\"']?([\w\-:.]+)", head, re.I)
        if m:
            guess = m.group(1).decode("ascii", "ignore").lower()
            try:
                text = data.decode(guess, errors="replace")
                used = guess
                ev.append("decoded_with_meta_charset=%s" % guess)
            except (LookupError, UnicodeDecodeError):
                ev.append("meta_charset_decode_failed=%s" % guess)

    if text is None:
        try:
            from charset_normalizer import from_bytes
            best = from_bytes(data).best()
            if best is not None:
                text = str(best)
                used = best.encoding or "charset-normalizer"
                ev.append("decoded_with_charset_normalizer=%s(chaos=%.2f)" % (
                    best.encoding, best.chaos if best.chaos is not None else -1))
        except Exception as exc:  # noqa: BLE001
            ev.append("charset_normalizer_error=%s" % type(exc).__name__)

    if text is None:
        text = data.decode("utf-8", errors="replace")
        used = "utf-8-replace"
        ev.append("fallback_utf8_replace")

    det = Detection(fmt="unknown", encoding=used, encoding_source=",".join(ev),
                    charset_from_header=header_cs, evidence=ev, mime=(content_type or "").split(";")[0].strip().lower())

    # CJK 比例（帮助判断"乱码/编码错配"）
    sample = text[:20000]
    if sample:
        cjk = sum(1 for ch in sample if "\u4e00" <= ch <= "\u9fff")
        repl = sample.count("\ufffd")
        if repl > max(20, len(sample) // 200):
            det.text_warning = "high_replacement_char_ratio=%d" % repl
        det.evidence.append("cjk_chars=%d/%d" % (cjk, len(sample)))
    return det


def sniff_format(data: bytes, content_type: str = "") -> Detection:
    """格式识别：magic bytes → header mime → 正文特征。"""
    det = decode_bytes(data, content_type)
    mime = det.mime
    # BOM 会破坏"首字符是 <"的判断（实测美联储 feed 带 UTF-8 BOM）
    stripped = data
    for bom in (b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff"):
        if stripped.startswith(bom):
            stripped = stripped[len(bom):]
            break
    head = stripped[:2048].lstrip()
    lowered = head.lower()

    if not data:
        det.fmt = "empty"
        return det

    if data.startswith(b"%PDF-"):
        det.fmt = "pdf"
        det.evidence.append("magic=%PDF-")
        return det

    if mime in ("application/pdf",):
        det.fmt = "pdf"
        det.evidence.append("mime=application/pdf")
        return det

    # XML 家族（含 text/xml 声明但内容是 feed 的情况）
    xml_like = (lowered.startswith(b"<?xml") or lowered.startswith(b"<rss")
                or lowered.startswith(b"<feed") or lowered.startswith(b"<rdf:rdf")
                or lowered.startswith(b"<urlset") or lowered.startswith(b"<sitemapindex")
                or mime in FEED_CONTENT_TYPES)
    if xml_like:
        text = _text_of(data, det)
        low = text[:4000].lower()
        if "<rss" in low or "<rdf:rdf" in low:
            det.fmt = "rss"
            det.evidence.append("xml_root=rss/rdf")
        elif "<feed" in low and ("<entry" in low or "w3.org/2005/atom" in low):
            det.fmt = "atom"
            det.evidence.append("xml_root=atom:feed")
        elif "<urlset" in low or "<sitemapindex" in low:
            det.fmt = "xml_other"
            det.evidence.append("xml_root=sitemap")
        else:
            det.fmt = "xml_other"
            det.evidence.append("xml_root=other")
        return det

    # JSON
    if mime in ("application/json", "application/ld+json") or head[:1] in (b"{", b"["):
        text = _text_of(data, det).lstrip()
        if text[:1] in ("{", "["):
            try:
                json.loads(text[: 5 * 1024 * 1024] if len(text) < 5 * 1024 * 1024 else text)
                det.fmt = "json"
                det.evidence.append("json_parse_ok")
                return det
            except Exception:  # noqa: BLE001
                det.evidence.append("json_parse_failed")
                if "json" in mime:
                    det.fmt = "json"
                    return det

    # HTML
    if b"<html" in lowered or b"<!doctype html" in lowered or mime in ("text/html", "application/xhtml+xml"):
        det.fmt = "html"
        det.evidence.append("html_marker")
        return det

    # CSV / TSV
    if mime in ("text/csv", "application/csv") or (head.count(b",") > 5 and head.count(b"\n") > 2
                                                  and not head.startswith(b"<")):
        det.fmt = "csv"
        det.evidence.append("csv_like")
        return det

    if mime.startswith("text/"):
        det.fmt = "text"
        det.evidence.append("mime=%s" % mime)
        return det

    # 可打印比例判定
    sample = data[:4096]
    printable = sum(1 for b in sample if 32 <= b <= 126 or b in (9, 10, 13) or b >= 0x80)
    if sample and printable / len(sample) > 0.92:
        det.fmt = "text"
        det.evidence.append("printable_ratio=%.2f" % (printable / len(sample)))
        return det

    det.fmt = "binary"
    det.evidence.append("binary_ratio=%.2f" % (1 - printable / max(1, len(sample))))
    return det


def _text_of(data: bytes, det: Detection) -> str:
    try:
        return data.decode(det.encoding or "utf-8", errors="replace")
    except LookupError:
        return data.decode("utf-8", errors="replace")


def detect_api_auth_requirement(status: int | None, headers: dict, body: bytes) -> dict:
    """
    识别"该入口是否需要认证"。只看证据，不猜：
      - 401/403 + WWW-Authenticate
      - 响应体出现 api key / token / unauthorized 字样
      - 429 + 明确的 rate limit header
    """
    h = {k.lower(): v for k, v in (headers or {}).items()}
    text = ""
    if body:
        text = body[:4096].decode("utf-8", "replace").lower()
    out = {"requires_auth": False, "signals": []}
    if status in (401, 403):
        out["requires_auth"] = True
        out["signals"].append("status=%s" % status)
    if "www-authenticate" in h:
        out["requires_auth"] = True
        out["signals"].append("www-authenticate=%s" % h["www-authenticate"][:120])
    for kw in ("api key", "apikey", "api_key", "access token", "unauthorized", "invalid key",
               "subscription", "sign in to continue", "登录后", "需要登录", "无权限"):
        if kw in text:
            out["signals"].append("body_kw=%s" % kw)
            if kw in ("api key", "apikey", "api_key", "access token", "unauthorized", "invalid key",
                      "登录后", "需要登录"):
                out["requires_auth"] = True
    if status == 429:
        out["signals"].append("status=429")
        for hk in ("x-ratelimit-limit", "retry-after", "ratelimit-limit"):
            if hk in h:
                out["signals"].append("%s=%s" % (hk, h[hk][:60]))
    return out
