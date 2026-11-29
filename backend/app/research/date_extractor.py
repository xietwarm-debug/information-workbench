"""
research/date_extractor.py —— 多级原始发布时间提取器（v0.4.2 §7.8）

优先级瀑布：
  1. 结构化 API / Crossref / RSS 元数据（高置信度 hit_published_at 或 hit_extra）
     -> API_METADATA / CROSSREF / RSS_META
  2. JSON-LD (`<script type="application/ld+json">`，支持 dict / list / `@graph` 嵌套)
     -> JSON_LD
  3. Open Graph & HTML `<meta>`（支持任意属性顺序）
     -> OPEN_GRAPH / HTML_META
  4. HTML `<time datetime="...">`
     -> TIME_TAG
  5. 站点特征与署名行（arXiv 提交日期 / YYMM 编号、政府/SEC 文头、中英文发布日期署名）
     -> SITE_ADAPTER / BYLINE
  6. URL 路径日期（`/2026/11/28/` 或 `/2026-11-28-`）
     -> URL_PATH (precision="DAY")
  7. `htmldate.find_date(html)` 兜底（仅对真实 HTML，校验年份 1990..now+1d 并防版权年误判）
     -> HTMLDATE
  8. 仅存在 `http_last_modified` 时：动态当前时间（5 分钟内）忽略；静态时间只记入 `updated_at` 与 `note`，
     `published_at` 保持 `None`、`precision="UNKNOWN"`、`source="UNKNOWN"`。

所有返回的 `datetime` 统一为 UTC naive（与 `models.Article.published_at` 口径一致）。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import html as html_lib
import json
import re
from typing import Any

TRUSTED_HIT_CONFIDENCE = {"HIGH", "EXACT", "API", "CROSSREF", "FEED", "RSS"}

_SCRIPT_JSONLD_RE = re.compile(
    r"<script\b[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
    re.I | re.S,
)
_META_TAG_RE = re.compile(r"<meta\b([^>]*?)>", re.I | re.S)
_TIME_TAG_RE = re.compile(r"<time\b([^>]*?)>(.*?)</time>", re.I | re.S)
_TIME_SELF_RE = re.compile(r"<time\b([^>]*?\bdatetime=[^>]*?)>", re.I | re.S)
_ATTR_RE = re.compile(
    r"([A-Za-z_:][\w:.\-]*)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s\"'>]+))",
    re.S,
)

_OG_PUB_KEYS = {
    "article:published_time", "og:published_time", "og:article:published_time",
    "article:published", "og:pubdate",
}
_OG_MOD_KEYS = {
    "article:modified_time", "og:updated_time", "og:article:modified_time",
    "og:modified_time",
}
_META_PUB_KEYS = {
    "pubdate", "publishdate", "publish_date", "published_date", "publish-date",
    "parsely-pub-date", "sailthru.date", "dc.date", "dc.date.issued",
    "dcterms.issued", "dcterms.created", "dc.created", "dcterms.date",
    "citation_publication_date", "citation_online_date", "citation_date",
    "prism.publicationdate", "cxenseparse:recs:publishtime", "date",
    "article.published", "datepublished",
}
_META_MOD_KEYS = {
    "lastmod", "last-modified", "dc.date.modified", "dcterms.modified",
    "datemodified", "updated_time",
}

_MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

_EN_MON_PAT = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc).replace(tzinfo=None)
    if now.tzinfo is not None:
        return now.astimezone(timezone.utc).replace(tzinfo=None)
    return now


def _to_utc_naive(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _plausible(dt: datetime | None, ref_now: datetime, *, max_future_days: int = 2) -> bool:
    if dt is None:
        return False
    if dt.year < 1990:
        return False
    if dt > ref_now + timedelta(days=max_future_days):
        return False
    return True


def _parse_flexible_date(raw: Any) -> tuple[datetime | None, str]:
    """解析常见 ISO / RFC2822 / 学术引用 / 中英文日期字符串，返回 `(utc_naive_dt, precision)`。"""
    if raw is None:
        return None, "UNKNOWN"
    if isinstance(raw, datetime):
        dt = _to_utc_naive(raw)
        prec = "EXACT" if (dt.hour or dt.minute or dt.second) else "DAY"
        return dt, prec
    if isinstance(raw, (list, tuple)) and raw:
        # Crossref date-parts 形态：[[2026, 11, 28]] 或 [2026, 11]
        parts = raw[0] if isinstance(raw[0], (list, tuple)) else raw
        try:
            nums = [int(x) for x in parts if x is not None]
            if len(nums) >= 3:
                return datetime(nums[0], nums[1], nums[2]), "DAY"
            if len(nums) == 2:
                return datetime(nums[0], nums[1], 1), "MONTH"
            if len(nums) == 1 and 1990 <= nums[0] <= 2100:
                return datetime(nums[0], 1, 1), "YEAR"
        except Exception:  # noqa: BLE001
            return None, "UNKNOWN"

    s = html_lib.unescape(str(raw)).strip()
    if not s:
        return None, "UNKNOWN"

    # 1) 纯年份 YYYY
    if re.fullmatch(r"(?:199\d|20\d{2})", s):
        return datetime(int(s), 1, 1), "YEAR"

    # 2) 年-月 YYYY-MM 或 YYYY/MM
    m = re.fullmatch(r"((?:199\d|20\d{2}))[\-/](0?[1-9]|1[0-2])", s)
    if m:
        return datetime(int(m.group(1)), int(m.group(2)), 1), "MONTH"

    # 3) 年-月-日（无具体时刻）YYYY-MM-DD / YYYY/MM/DD / YYYY.MM.DD
    m = re.fullmatch(r"((?:199\d|20\d{2}))[\-/.](0?[1-9]|1[0-2])[\-/.](0?[1-9]|[12]\d|3[01])", s)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))), "DAY"
        except ValueError:
            return None, "UNKNOWN"

    # 4) 紧凑 YYYYMMDD
    m = re.fullmatch(r"((?:199\d|20\d{2}))(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])", s)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))), "DAY"
        except ValueError:
            return None, "UNKNOWN"

    # 5) ISO 8601 带时刻（支持 Z、+0800、+08:00、毫秒）
    iso_cand = s.replace("/", "-")
    if re.match(r"^\d{4}-\d{1,2}-\d{1,2}[T ]\d{1,2}:\d{2}", iso_cand):
        norm_iso = re.sub(r"([+\-]\d{2})(\d{2})$", r"\1:\2", iso_cand.replace("Z", "+00:00").replace("z", "+00:00"))
        # 补齐单数月/日/时
        m_iso = re.match(
            r"^(\d{4})-(\d{1,2})-(\d{1,2})[T ](\d{1,2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?(.*)$",
            norm_iso,
        )
        if m_iso:
            y, mo, da, hh, mm, ss, _, tz_s = m_iso.groups()
            rebuilt = f"{int(y):04d}-{int(mo):02d}-{int(da):02d}T{int(hh):02d}:{int(mm):02d}:{int(ss or 0):02d}{tz_s or ''}"
            try:
                dt = datetime.fromisoformat(rebuilt)
                return _to_utc_naive(dt), "EXACT"
            except ValueError:
                pass
        try:
            dt = datetime.fromisoformat(norm_iso[:25])
            return _to_utc_naive(dt), "EXACT"
        except ValueError:
            pass

    # 6) 中文日期 YYYY年M月D日 [HH:MM[:SS]] 或 YYYY年M月
    m = re.search(
        r"((?:199\d|20\d{2}))\s*年\s*(\d{1,2})\s*月(?:\s*(\d{1,2})\s*日?(?:\s*(\d{1,2}):(\d{2})(?::(\d{2}))?)?)?",
        s,
    )
    if m:
        try:
            y, mo = int(m.group(1)), int(m.group(2))
            if m.group(3):
                da = int(m.group(3))
                if m.group(4) is not None:
                    return datetime(y, mo, da, int(m.group(4)), int(m.group(5)), int(m.group(6) or 0)), "EXACT"
                return datetime(y, mo, da), "DAY"
            return datetime(y, mo, 1), "MONTH"
        except ValueError:
            return None, "UNKNOWN"

    # 6.5) RFC 2822（RSS pubDate / HTTP Last-Modified，如 "Sat, 28 Nov 2026 14:14:16 GMT"，优先于无时刻自然日期以保留精确时分秒）
    if re.search(r"\b\d{1,2}:\d{2}(?::\d{2})?\s*(?:GMT|UTC|[+\-]\d{4})\b", s, re.I):
        try:
            dt = parsedate_to_datetime(s)
            if dt is not None:
                return _to_utc_naive(dt), "EXACT"
        except Exception:  # noqa: BLE001
            pass

    # 7) 英文自然日期：November 28, 2026 / 28 Nov 2026 / Nov 2026
    m = re.search(
        rf"\b({_EN_MON_PAT})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+((?:199\d|20\d{{2}}))"
        r"(?:\s+(?:at\s+)?(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(AM|PM|UTC|GMT)?)?\b",
        s, re.I,
    )
    if m:
        mon = _MONTH_MAP.get(m.group(1).lower().rstrip(".")[:4], _MONTH_MAP.get(m.group(1).lower()[:3]))
        if mon:
            try:
                da, yr = int(m.group(2)), int(m.group(3))
                if m.group(4) is not None:
                    hh, mm, ss = int(m.group(4)), int(m.group(5)), int(m.group(6) or 0)
                    ap = (m.group(7) or "").upper()
                    if ap == "PM" and hh < 12:
                        hh += 12
                    elif ap == "AM" and hh == 12:
                        hh = 0
                    return datetime(yr, mon, da, hh, mm, ss), "EXACT"
                return datetime(yr, mon, da), "DAY"
            except ValueError:
                pass

    m = re.search(
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_EN_MON_PAT})\.?,?\s+((?:199\d|20\d{{2}}))\b",
        s, re.I,
    )
    if m:
        mon = _MONTH_MAP.get(m.group(2).lower().rstrip(".")[:4], _MONTH_MAP.get(m.group(2).lower()[:3]))
        if mon:
            try:
                return datetime(int(m.group(3)), mon, int(m.group(1))), "DAY"
            except ValueError:
                pass

    m = re.fullmatch(rf"\s*({_EN_MON_PAT})\.?,?\s+((?:199\d|20\d{{2}}))\s*", s, re.I)
    if m:
        mon = _MONTH_MAP.get(m.group(1).lower().rstrip(".")[:4], _MONTH_MAP.get(m.group(1).lower()[:3]))
        if mon:
            return datetime(int(m.group(2)), mon, 1), "MONTH"

    # 8) RFC 2822（RSS pubDate / HTTP Last-Modified，如 "Sat, 28 Nov 2026 14:14:16 GMT"）
    try:
        dt = parsedate_to_datetime(s)
        if dt is not None:
            return _to_utc_naive(dt), "EXACT"
    except Exception:  # noqa: BLE001
        pass

    return None, "UNKNOWN"


def _attrs_of(attr_blob: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in _ATTR_RE.finditer(attr_blob or ""):
        k = m.group(1).lower()
        v = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else (m.group(4) or ""))
        out[k] = html_lib.unescape(v).strip()
    return out


def _collect_jsonld_nodes(obj: Any, out: list[dict]) -> None:
    if isinstance(obj, dict):
        out.append(obj)
        if "@graph" in obj and isinstance(obj["@graph"], list):
            for sub in obj["@graph"]:
                _collect_jsonld_nodes(sub, out)
        for k, v in obj.items():
            if k != "@graph" and isinstance(v, (dict, list)):
                _collect_jsonld_nodes(v, out)
    elif isinstance(obj, list):
        for item in obj:
            _collect_jsonld_nodes(item, out)


_JSONLD_ARTICLE_TYPES = {
    "newsarticle", "article", "blogposting", "report", "scholarlyarticle",
    "techarticle", "pressrelease", "webpage", "videoobject", "dataset",
    "socialmediaposting", "analysisnewsarticle",
}


def _extract_from_jsonld(html: str, ref_now: datetime) -> tuple[datetime | None, str, datetime | None]:
    best_pub: tuple[int, datetime, str] | None = None
    best_mod: datetime | None = None
    for m in _SCRIPT_JSONLD_RE.finditer(html):
        raw = html_lib.unescape(m.group(1)).strip()
        if not raw:
            continue
        # 容忍末尾多余逗号或 HTML 注释包裹
        cleaned = re.sub(r"^\s*<!--|-->\s*$", "", raw).strip()
        data = None
        for cand in (cleaned, re.sub(r",\s*([}\]])", r"\1", cleaned)):
            try:
                data = json.loads(cand)
                break
            except Exception:  # noqa: BLE001
                continue
        if data is None:
            continue
        nodes: list[dict] = []
        _collect_jsonld_nodes(data, nodes)
        for node in nodes:
            raw_t = node.get("@type")
            types = [str(x).lower() for x in raw_t] if isinstance(raw_t, list) else [str(raw_t or "").lower()]
            is_art_type = any(t.split("/")[-1] in _JSONLD_ARTICLE_TYPES for t in types)
            type_prio = 0 if is_art_type else 1

            for idx, key in enumerate(("datePublished", "dateCreated", "uploadDate")):
                if key in node and node[key]:
                    dt, prec = _parse_flexible_date(node[key])
                    if _plausible(dt, ref_now):
                        rank = type_prio * 10 + idx
                        if best_pub is None or rank < best_pub[0]:
                            best_pub = (rank, dt, prec)
                        break

            if best_mod is None and node.get("dateModified"):
                mdt, _ = _parse_flexible_date(node.get("dateModified"))
                if _plausible(mdt, ref_now):
                    best_mod = mdt

    if best_pub is not None:
        return best_pub[1], best_pub[2], best_mod
    return None, "UNKNOWN", best_mod


def _extract_from_meta(html: str, ref_now: datetime) -> tuple[datetime | None, str, str, datetime | None]:
    og_pub: tuple[datetime, str] | None = None
    meta_pub: tuple[datetime, str] | None = None
    mod_dt: datetime | None = None

    for m in _META_TAG_RE.finditer(html[:250000]):
        attrs = _attrs_of(m.group(1))
        content = attrs.get("content") or attrs.get("value") or ""
        if not content:
            continue
        keys = [attrs.get(k, "").lower() for k in ("property", "name", "itemprop", "http-equiv") if attrs.get(k)]
        for k in keys:
            if k in _OG_PUB_KEYS and og_pub is None:
                dt, prec = _parse_flexible_date(content)
                if _plausible(dt, ref_now):
                    og_pub = (dt, prec)
            elif k in _META_PUB_KEYS and meta_pub is None:
                dt, prec = _parse_flexible_date(content)
                if _plausible(dt, ref_now):
                    meta_pub = (dt, prec)
            elif (k in _OG_MOD_KEYS or k in _META_MOD_KEYS) and mod_dt is None:
                mdt, _ = _parse_flexible_date(content)
                if _plausible(mdt, ref_now):
                    mod_dt = mdt

    if og_pub is not None:
        return og_pub[0], og_pub[1], "OPEN_GRAPH", mod_dt
    if meta_pub is not None:
        return meta_pub[0], meta_pub[1], "HTML_META", mod_dt
    return None, "UNKNOWN", "", mod_dt


def _extract_from_time_tag(html: str, ref_now: datetime) -> tuple[datetime | None, str, datetime | None]:
    # 剥离 footer/nav 避免抓到页脚版权或侧栏时间
    cleaned = re.sub(r"(?is)<(footer|nav|aside)\b[^>]*>.*?</\1>", " ", html[:250000])
    best: tuple[int, datetime, str] | None = None
    mod_dt: datetime | None = None

    for m in _TIME_SELF_RE.finditer(cleaned):
        attrs = _attrs_of(m.group(1))
        dt_raw = attrs.get("datetime") or ""
        if not dt_raw:
            continue
        itemprop = (attrs.get("itemprop") or "").lower()
        cls = ((attrs.get("class") or "") + " " + (attrs.get("id") or "")).lower()
        dt, prec = _parse_flexible_date(dt_raw)
        if not _plausible(dt, ref_now):
            continue
        if "modified" in itemprop or "updated" in cls:
            if mod_dt is None:
                mod_dt = dt
            continue
        prio = 0 if ("datepublished" in itemprop or any(w in cls for w in ("pub", "post", "entry", "date"))) else 1
        if best is None or prio < best[0]:
            best = (prio, dt, prec)

    if best is not None:
        return best[1], best[2], mod_dt
    return None, "UNKNOWN", mod_dt


def _extract_from_site_and_byline(url: str, text: str, html: str, ref_now: datetime) -> tuple[datetime | None, str, str, str]:
    """返回 `(dt, precision, source, note)`。"""
    head_text = (text or "")[:3500]
    if not head_text and html:
        head_text = re.sub(r"\s+", " ", re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>|<[^>]+>", " ", html[:15000])).strip()[:3500]

    # 1) arXiv 提交日期或 arXiv ID (YYMM.NNNNN)
    arxiv_sub = re.search(
        rf"\[?\bSubmitted\s+on\s+(\d{{1,2}}\s+{_EN_MON_PAT}\.?\s+\d{{4}})\b\]?",
        head_text + " " + (html or "")[:20000], re.I,
    )
    if arxiv_sub:
        dt, prec = _parse_flexible_date(arxiv_sub.group(1))
        if _plausible(dt, ref_now):
            return dt, prec, "SITE_ADAPTER", "arXiv submission date"

    arxiv_id = re.search(
        r"(?:arxiv\.org/(?:abs|pdf|html)/|\barxiv\s*:\s*)(\d{2})(\d{2})\.\d{4,5}",
        (url or "") + " " + head_text[:800], re.I,
    )
    if arxiv_id:
        yy, mm = int(arxiv_id.group(1)), int(arxiv_id.group(2))
        yr = (2000 + yy) if yy <= 89 else (1900 + yy)
        if 1 <= mm <= 12:
            dt = datetime(yr, mm, 1)
            if _plausible(dt, ref_now, max_future_days=32):
                return dt, "MONTH", "SITE_ADAPTER", f"arXiv ID {yy:02d}{mm:02d}"

    # 2) 中文显式署名字段（发布时间：2026年11月28日 / 成文日期：2026-11-28 等）
    m_zh_label = re.search(
        r"(?:发布时间|发布日期|发表时间|发表日期|成文日期|发文日期|印发日期|公布日期|公开日期|刊发时间|上线时间)"
        r"\s*[:：]?\s*"
        r"((?:199\d|20\d{2})\s*[年\-/.]\s*\d{1,2}\s*[月\-/.]\s*\d{1,2}\s*日?(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?)",
        head_text,
    )
    if m_zh_label:
        dt, prec = _parse_flexible_date(m_zh_label.group(1))
        if _plausible(dt, ref_now):
            return dt, prec, "BYLINE", "中文发布时间标注"

    # 3) 英文显式署名或政府/新闻稿文头（Published November 28, 2026 / For Immediate Release: ...）
    m_en_label = re.search(
        r"(?:Published|Posted|Released|Issued|Updated\s+and\s+published|For\s+Immediate\s+Release|Press\s+Release)"
        r"(?:\s+(?:on|at|date))?\s*[:\-—–|]?\s*"
        rf"({_EN_MON_PAT}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+(?:199\d|20\d{{2}})"
        rf"(?:\s+(?:at\s+)?\d{{1,2}}:\d{{2}}(?::\d{{2}})?\s*(?:AM|PM|UTC|GMT)?)?"
        rf"|\d{{1,2}}\s+{_EN_MON_PAT}\.?,?\s+(?:199\d|20\d{{2}})"
        r"|(?:199\d|20\d{2})-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01]))",
        head_text[:2000], re.I,
    )
    if m_en_label:
        dt, prec = _parse_flexible_date(m_en_label.group(1))
        if _plausible(dt, ref_now):
            src = "SITE_ADAPTER" if "immediate release" in m_en_label.group(0).lower() else "BYLINE"
            return dt, prec, src, "英文署名/文头日期"

    # 4) 通讯社英文电头：SAN FRANCISCO, November 28, 2026 /PRNewswire/ -- 或 WASHINGTON, Nov. 28, 2026 —
    m_dateline = re.search(
        r"(?:^|\n)\s*[A-Z][A-Z\s,.]{1,35},\s*"
        rf"({_EN_MON_PAT}\.?\s+\d{{1,2}},?\s+(?:199\d|20\d{{2}}))\s*(?:/|--|—|–|-|\()",
        head_text[:800],
    )
    if m_dateline:
        dt, prec = _parse_flexible_date(m_dateline.group(1))
        if _plausible(dt, ref_now):
            return dt, prec, "SITE_ADAPTER", "通讯社/新闻稿电头日期"

    # 5) 中文电头或文首署名日期（如 "新华社北京2026年11月28日电" 或前 400 字独立日期行，排除未来计划语境）
    for m_zh in re.finditer(
        r"((?:199\d|20\d{2})\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日(?:\s*\d{1,2}:\d{2}(?::\d{2})?)?)",
        head_text[:600],
    ):
        prefix = head_text[max(0, m_zh.start() - 8):m_zh.start()]
        suffix = head_text[m_zh.end():m_zh.end() + 6]
        if re.search(r"(?:将于|拟于|计划于|预计于|截至|自$|到$|至$)", prefix) or suffix.startswith(("起", "前", "止")):
            continue
        # 在电头（电/讯/发布/印发/消息）或独立行出现
        line_ctx = (
            "\n" in head_text[max(0, m_zh.start() - 3):m_zh.start() + 1]
            or m_zh.start() < 80
            or bool(re.search(r"(?:电|讯|发布|公布|印发|消息|报道|来源)", prefix + suffix))
        )
        if line_ctx:
            dt, prec = _parse_flexible_date(m_zh.group(1))
            if _plausible(dt, ref_now):
                return dt, prec, "BYLINE", "中文文首/电头日期"

    return None, "UNKNOWN", "", ""


def _extract_from_url(url: str, ref_now: datetime) -> tuple[datetime | None, str]:
    if not url:
        return None, "UNKNOWN"
    # 排除静态资源上传目录常见误判（如 /wp-content/uploads/2024/01/logo.png），仅取文章路径完整年月日
    m = re.search(
        r"/(?:199\d|20[0-3]\d)[\-/](?:0[1-9]|1[0-2])[\-/](?:0[1-9]|[12]\d|3[01])(?=/|\-|_|\.|$)",
        url,
    )
    if m:
        nums = re.findall(r"\d+", m.group(0))
        if len(nums) == 3:
            try:
                dt = datetime(int(nums[0]), int(nums[1]), int(nums[2]))
                if _plausible(dt, ref_now, max_future_days=1):
                    return dt, "DAY"
            except ValueError:
                pass
    return None, "UNKNOWN"


def _extract_with_htmldate(html: str, ref_now: datetime) -> tuple[datetime | None, str]:
    if not html or len(html) < 80 or "<" not in html or ">" not in html:
        return None, "UNKNOWN"
    # 必须包含真实 HTML 结构标签，避免纯文本带尖括号误触
    if not re.search(r"<(?:html|head|body|article|div|p|main|section|span|h1)\b", html[:20000], re.I):
        return None, "UNKNOWN"
    try:
        import htmldate
        found = htmldate.find_date(html[:250000], original_date=True, outputformat="%Y-%m-%d")
        if not found:
            return None, "UNKNOWN"
        dt, prec = _parse_flexible_date(found)
        if not _plausible(dt, ref_now, max_future_days=1):
            return None, "UNKNOWN"
        # 拦截 htmldate 把页脚 "© 2026" 版权年份硬凑成 "2026-01-01" 的经典误报
        if dt.month == 1 and dt.day == 1:
            low = html.lower()
            jan1_clues = (
                f"{dt.year}-01-01", f"{dt.year}/01/01", f"{dt.year}.01.01",
                "january 1", "jan 1,", "jan. 1", "1 january", "1月1日", f"{dt.year}年1月1日",
            )
            if not any(c in low for c in jan1_clues):
                return None, "UNKNOWN"
        return dt, prec
    except Exception:  # noqa: BLE001
        return None, "UNKNOWN"


def extract_publication_date(
    *,
    html: str = "",
    url: str = "",
    text: str = "",
    hit_published_at: str | None = None,
    hit_date_confidence: str | None = None,
    hit_extra: dict | None = None,
    http_last_modified: str | None = None,
    now: datetime | None = None,
) -> dict:
    """按 8 级优先级提取文章真实发布时间，绝不用采集时间或动态响应头冒充发布时间。"""
    ref_now = _utc_now(now)
    updated_at: datetime | None = None

    # 预先解析 HTTP Last-Modified（供 updated_at 兜底与第 8 级判断使用）
    lm_dt: datetime | None = None
    lm_dynamic = False
    if http_last_modified:
        parsed_lm, _ = _parse_flexible_date(http_last_modified)
        if _plausible(parsed_lm, ref_now, max_future_days=1):
            if abs((ref_now - parsed_lm).total_seconds()) <= 300:
                lm_dynamic = True
            else:
                lm_dt = parsed_lm

    # ------------------------------------------------------------ 1) API / Crossref / RSS 结构化元数据
    conf_up = (hit_date_confidence or "").strip().upper()
    extra = hit_extra if isinstance(hit_extra, dict) else {}

    def _classify_meta_source() -> str:
        prov = str(extra.get("provider") or "").lower()
        if conf_up == "CROSSREF" or "crossref" in prov or any(
            k in extra for k in ("crossref_published", "published_print", "published_online", "issued")
        ):
            return "CROSSREF"
        if conf_up in ("FEED", "RSS") or any(k in extra for k in ("rss_pubdate", "feed_published")):
            return "RSS_META"
        return "API_METADATA"

    if hit_published_at and conf_up in TRUSTED_HIT_CONFIDENCE:
        dt, prec = _parse_flexible_date(hit_published_at)
        if _plausible(dt, ref_now):
            return {
                "published_at": dt, "updated_at": lm_dt,
                "source": _classify_meta_source(), "precision": prec,
                "note": f"structured hit metadata ({conf_up})",
            }

    for key in ("crossref_published", "published_online", "published_print", "issued",
                "rss_pubdate", "feed_published", "api_published_at", "published_at", "publishedDate"):
        if key in extra and extra[key]:
            dt, prec = _parse_flexible_date(extra[key])
            if _plausible(dt, ref_now):
                src = "CROSSREF" if key in ("crossref_published", "published_online", "published_print", "issued") else (
                    "RSS_META" if key in ("rss_pubdate", "feed_published") else _classify_meta_source()
                )
                return {
                    "published_at": dt, "updated_at": lm_dt,
                    "source": src, "precision": prec,
                    "note": f"hit_extra[{key}]",
                }

    # ------------------------------------------------------------ 2) JSON-LD
    if html:
        j_pub, j_prec, j_mod = _extract_from_jsonld(html, ref_now)
        if j_mod is not None:
            updated_at = j_mod
        if j_pub is not None:
            return {
                "published_at": j_pub, "updated_at": updated_at or lm_dt,
                "source": "JSON_LD", "precision": j_prec, "note": "",
            }

    # ------------------------------------------------------------ 3) Open Graph & HTML <meta>
    if html:
        m_pub, m_prec, m_src, m_mod = _extract_from_meta(html, ref_now)
        if m_mod is not None and updated_at is None:
            updated_at = m_mod
        if m_pub is not None:
            return {
                "published_at": m_pub, "updated_at": updated_at or lm_dt,
                "source": m_src, "precision": m_prec, "note": "",
            }

    # ------------------------------------------------------------ 4) HTML <time datetime="...">
    if html:
        t_pub, t_prec, t_mod = _extract_from_time_tag(html, ref_now)
        if t_mod is not None and updated_at is None:
            updated_at = t_mod
        if t_pub is not None:
            return {
                "published_at": t_pub, "updated_at": updated_at or lm_dt,
                "source": "TIME_TAG", "precision": t_prec, "note": "",
            }

    # ------------------------------------------------------------ 5) 站点特征与署名行
    s_pub, s_prec, s_src, s_note = _extract_from_site_and_byline(url, text, html, ref_now)
    if s_pub is not None:
        return {
            "published_at": s_pub, "updated_at": updated_at or lm_dt,
            "source": s_src, "precision": s_prec, "note": s_note,
        }

    # ------------------------------------------------------------ 6) URL 路径日期
    u_pub, u_prec = _extract_from_url(url, ref_now)
    if u_pub is not None:
        return {
            "published_at": u_pub, "updated_at": updated_at or lm_dt,
            "source": "URL_PATH", "precision": u_prec, "note": "extracted from URL path",
        }

    # ------------------------------------------------------------ 7) htmldate 兜底
    h_pub, h_prec = _extract_with_htmldate(html, ref_now)
    if h_pub is not None:
        return {
            "published_at": h_pub, "updated_at": updated_at or lm_dt,
            "source": "HTMLDATE", "precision": h_prec, "note": "htmldate fallback",
        }

    # ------------------------------------------------------------ 8) 仅存在 HTTP Last-Modified 或彻底无日期
    if lm_dynamic:
        return {
            "published_at": None, "updated_at": updated_at,
            "source": "UNKNOWN", "precision": "UNKNOWN",
            "note": "HTTP Last-Modified 落在最近 5 分钟内（疑似动态生成时间），未采信为发布时间",
        }
    if lm_dt is not None:
        return {
            "published_at": None, "updated_at": updated_at or lm_dt,
            "source": "UNKNOWN", "precision": "UNKNOWN",
            "note": f"页面无显式发布日期；HTTP Last-Modified ({lm_dt.isoformat()}) 仅记为更新时间，不冒充发布时间",
        }
    return {
        "published_at": None, "updated_at": updated_at,
        "source": "UNKNOWN", "precision": "UNKNOWN",
        "note": "页面未提供可解析的发布日期（API/JSON-LD/meta/time/署名/URL 均无）",
    }
