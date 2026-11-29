"""
dates.py — 原始发布时间抽取（Stage C / Stage D 共用）。

铁律（沿用 v0.4.2 的既有约定）：
  * 抽不到就是 None，**绝不用采集时间冒充发布时间**；
  * 每个结果都带上来源（source）与证据（evidence），便于人工复核；
  * 未来日期（> 采集时刻 + 24h）视为可疑，降级为 low confidence。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

META_DATE_KEYS = (
    ("article:published_time", 0.95),
    ("article:published", 0.9),
    ("og:published_time", 0.85),
    ("datepublished", 0.9),
    ("date", 0.6),
    ("pubdate", 0.85),
    ("publishdate", 0.85),
    ("publish_date", 0.85),
    ("dc.date.issued", 0.9),
    ("dc.date", 0.7),
    ("dcterms.issued", 0.9),
    ("citation_publication_date", 0.9),
    ("citation_date", 0.85),
    ("sailthru.date", 0.8),
    ("parsely-pub-date", 0.85),
    ("weibo:article:create_at", 0.8),
    ("release_date", 0.7),
    ("last-modified", 0.5),
)

ISO_RE = re.compile(
    r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?"
    r"(?:[T\s](\d{1,2}):(\d{2})(?::(\d{2}))?)?"
)
URL_DATE_RE = re.compile(r"/(20\d{2})[/\-_]?(0[1-9]|1[0-2])[/\-_]?(0[1-9]|[12]\d|3[01])(?:[/\-_.]|$)")


@dataclass
class DateResult:
    date: str | None = None            # ISO8601 (date or datetime)
    source: str | None = None
    confidence: float = 0.0
    evidence: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"date": self.date, "source": self.source,
                "confidence": round(self.confidence, 3),
                "evidence": self.evidence[:6], "warnings": self.warnings[:4]}


def _plausible(dt: datetime, now: datetime) -> tuple[bool, str | None]:
    if dt > now + timedelta(days=1):
        return False, "future_date"
    if dt.year < 1995:
        return False, "implausibly_old"
    return True, None


def _parse_iso_like(text: str) -> datetime | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        # 常见：2024-05-01T10:20:30Z / +08:00
        t = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(t[:32])
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        pass
    m = ISO_RE.search(text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hh = int(m.group(4) or 0)
        mm = int(m.group(5) or 0)
        ss = int(m.group(6) or 0)
        try:
            return datetime(y, mo, d, hh, mm, ss, tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _iter_jsonld_dates(obj) -> list[str]:
    out: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            lk = str(k).lower()
            if lk in ("datepublished", "datecreated", "uploaddate", "dateposted", "pubdate"):
                if isinstance(v, str):
                    out.append(v)
            elif isinstance(v, (dict, list)):
                out.extend(_iter_jsonld_dates(v))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(_iter_jsonld_dates(v))
    return out


def extract_date_from_html(html: str, url: str = "", now: datetime | None = None) -> DateResult:
    now = now or datetime.now(timezone.utc)
    res = DateResult()
    if not html:
        return res
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html[:1000000], "lxml")
    except Exception:  # noqa: BLE001
        soup = None

    candidates: list[tuple[float, datetime, str, str]] = []

    # 1) JSON-LD
    if soup is not None:
        for script in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.I)}):
            raw = script.string or script.get_text() or ""
            if not raw.strip():
                continue
            try:
                data = json.loads(raw)
            except Exception:  # noqa: BLE001
                continue
            for v in _iter_jsonld_dates(data)[:5]:
                dt = _parse_iso_like(v)
                if dt:
                    candidates.append((0.97, dt, "jsonld", v[:40]))

    # 2) meta / <time datetime>
    if soup is not None:
        meta_pairs: list[tuple[str, str]] = []
        for tag in soup.find_all("meta")[:400]:
            key = (tag.get("property") or tag.get("name") or tag.get("itemprop") or "").strip().lower()
            val = (tag.get("content") or "").strip()
            if key and val:
                meta_pairs.append((key, val))
        for key, val in meta_pairs:
            for want, conf in META_DATE_KEYS:
                if key == want:
                    dt = _parse_iso_like(val)
                    if dt:
                        candidates.append((conf, dt, "meta:%s" % key, val[:40]))
                    break
        for t in soup.find_all("time")[:20]:
            val = t.get("datetime") or t.get_text(" ", strip=True)
            dt = _parse_iso_like(val)
            if dt:
                candidates.append((0.8, dt, "time_tag", (val or "")[:40]))
                break

    # 3) URL 中的日期（只有年月日齐全且合理才算）
    m = URL_DATE_RE.search(url or "")
    if m:
        try:
            dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=timezone.utc)
            candidates.append((0.7, dt, "url_pattern", m.group(0)))
        except ValueError:
            pass

    # 4) htmldate（启发式，作为补充而非首选）
    if soup is not None:
        try:
            from htmldate import find_date
            guess = find_date(html, extensive_search=False, original_date=True,
                              url=url or None, outputformat="%Y-%m-%d")
            dt = _parse_iso_like(guess) if guess else None
            if dt:
                candidates.append((0.65, dt, "htmldate", str(guess)))
        except Exception as exc:  # noqa: BLE001
            res.evidence.append("htmldate_error=%s" % type(exc).__name__)

    # 5) 正文顶部正则（最后手段）
    if soup is not None and not candidates:
        text = (soup.get_text(" ", strip=True) or "")[:4000]
        m2 = ISO_RE.search(text)
        if m2:
            dt = _parse_iso_like(m2.group(0))
            if dt:
                candidates.append((0.4, dt, "body_regex", m2.group(0)))

    if not candidates:
        res.warnings.append("no_date_signal")
        return res

    # 置信度优先，其次时间更早（发布优先于更新）
    candidates.sort(key=lambda c: (-c[0], c[1]))
    for conf, dt, src, ev in candidates:
        ok, warn = _plausible(dt, now)
        if not ok and conf < 0.95:
            res.warnings.append("%s:%s" % (warn, src))
            continue
        if not ok:
            res.warnings.append("%s:%s(kept_with_caution)" % (warn, src))
        res.date = dt.astimezone(timezone.utc).isoformat()
        res.source = src
        res.confidence = conf if ok else conf * 0.5
        res.evidence.append("%s -> %s" % (src, ev))
        break

    if res.date is None and candidates:
        res.warnings.append("all_candidates_implausible")
    return res


def extract_date_from_url_only(url: str) -> DateResult:
    m = URL_DATE_RE.search(url or "")
    if not m:
        return DateResult(warnings=["no_url_date"])
    try:
        dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=timezone.utc)
    except ValueError:
        return DateResult(warnings=["bad_url_date"])
    return DateResult(date=dt.isoformat(), source="url_pattern", confidence=0.7,
                      evidence=[m.group(0)])
