"""
adapters/json_generic.py —— 声明式 JSON/XML API 适配器（含结构扫描，移植 se_v06/probe.py::_structural_json_scan）

核心立场：**不猜 API 契约**。
- 有声明映射（record_path/title_field/date_field/url_field/id_field）→ 按映射渲染记录；
  某个字段在记录里缺失时只记 issue，不崩、不伪造空值。
- 没有声明映射 → 允许做结构扫描"告诉运维记录数组在哪一层、字段覆盖率多少"，
  但结果一律判 `ADAPTER_REQUIRED`（HAL 默认响应这类超媒体 API 就是典型：记录藏在
  `_embedded` 里且字段名是业务黑话，扫描能定位但不能替人决定语义）。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin

from ...collectors.base import CollectedItem
from ...processing.text import clean_html_text
from .base import (Adapter, AdapterContext, AdapterResult, ErrorType, detect_encoding_or_text,
                   fetch_once, not_modified_result)

MIN_USABLE_TEXT = 300

# 语义字段 → 键名正则（逐字移植 se_v06/probe.py:65-74）
FIELD_PATTERNS = {
    "title": r"(?i)^(title|titles|name|names|headline|subject|display_name|full_?title)(_[a-z]{1,6})?$",
    "date": r"(?i)^(date|dates|time|published|pubdate|pub_date|publish|publ_date|created|updated|"
            r"issued|issued_date|release|released|produceddate)(_[a-z]{1,6})?$",
    "url": r"(?i)^(url|urls|link|href|permalink|html_url|web_url|detail_url|landing_page|fulltext_url)"
           r"(_[a-z]{1,6})?$",
    "id": r"(?i)^(id|guid|identifier|doi|pmid|pmcid|arxiv|arxiv_id|code|symbol|accession)"
          r"(_[a-z]{1,6})?$",
}


def _filled(value: Any) -> bool:
    return value not in (None, "", [], {})


def structural_json_scan(obj: Any, depth: int = 0) -> dict:
    """
    在不了解 API 契约的前提下，定位"记录数组"在哪一层并给出字段覆盖率。

    排序：语义字段命中数 > 深度浅 > 元素多（避免选到 `items[0].nested` 这种长但无意义的数组）。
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
        candidates.append(((hits, -d, min(len(lst), 200)),
                           {"path": path, "count": len(lst), "fields": fields,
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
        return candidates[0][1]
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
            return {"path": "$", "count": 1, "fields": {}, "coverage": cov, "depth": 0,
                    "single_object": True}
    return {"path": None, "count": 0, "fields": {}, "coverage": {}, "depth": None}


def pluck(data: Any, path: str | None) -> Any:
    """
    按声明路径取值。支持 `items`、`data.records`、`$.result.rows`、`items.0.rows`。
    取不到返回 None（由调用方判 CONFIG/PARSE，不抛异常）。
    """
    if not path:
        return data
    node = data
    for part in [p for p in str(path).replace("$.", "").split(".") if p]:
        if part in ("$", ""):
            continue
        if isinstance(node, list):
            try:
                node = node[int(part)]
                continue
            except (ValueError, IndexError):
                return None
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _record_field(rec: dict, field: str | None, fallback_pattern: str | None = None) -> Any:
    """按声明字段取值；声明为空时才用语义正则兜底（兜底也只用第一条命中）。"""
    if field:
        return rec.get(field)
    if fallback_pattern:
        for k in rec:
            if re.search(fallback_pattern, str(k)) and _filled(rec.get(k)):
                return rec.get(k)
    return None


def _parse_date(value: Any) -> datetime | None:
    if not _filled(value):
        return None
    if isinstance(value, (int, float)):
        try:                     # Unix 时间戳（秒 / 毫秒）
            ts = float(value)
            if ts > 1e11:
                ts /= 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return None
    text = str(value).strip().replace("Z", "+00:00")
    for candidate in (text, text.replace(" ", "T", 1)):
        try:
            dt = datetime.fromisoformat(candidate)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d %b %Y", "%b %d, %Y", "%Y%m%d"):
        try:
            return datetime.strptime(text[:32], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


class JsonAdapter(Adapter):
    """声明式 JSON 适配器。配置示例：
    {"record_path": "data.items", "title_field": "headline", "date_field": "published_at",
     "url_field": "link", "id_field": "id"}
    """
    kind = "json"
    adapter_name = "json_generic"
    degradation_path = "json_to_html_list"
    default_config = {"record_path": None, "title_field": "title", "date_field": "date",
                      "url_field": "url", "id_field": "id"}

    def validate_config(self, config: dict) -> list[str]:
        cfg = config or {}
        mapping = cfg.get("mapping") if isinstance(cfg.get("mapping"), dict) else cfg
        errs: list[str] = []
        if mapping.get("record_path") and not isinstance(mapping["record_path"], str):
            errs.append("record_path 必须是字符串路径（如 data.items）")
        return errs

    def probe(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    def collect(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    # ------------------------------------------------------------------ 内部
    def _mapping(self, ctx: AdapterContext) -> dict:
        """声明映射：`config.mapping` 优先（可嵌套），否则扁平 config；缺省值来自 default_config。"""
        cfg = dict(self.default_config)
        raw = ctx.config or {}
        nested = raw.get("mapping")
        if isinstance(nested, dict):
            cfg.update({k: v for k, v in nested.items()})
        else:
            cfg.update({k: v for k, v in raw.items() if v is not None and k != "mapping"})
        return cfg

    def _run(self, ctx: AdapterContext) -> AdapterResult:
        return self._run_with_headers(ctx, None)

    def _run_with_headers(self, ctx: AdapterContext,
                          headers: dict | None) -> AdapterResult:
        out, early = fetch_once(ctx, accept="application/json;q=0.9, */*;q=0.5",
                                etag=ctx.etag, last_modified=ctx.last_modified,
                                extra_headers=headers)
        if early is not None:
            return early
        if out.not_modified:
            return not_modified_result(ctx, out)

        det = detect_encoding_or_text(out.content, out.content_type)
        res = AdapterResult(ok=False, items=[], http_status=out.status, etag=out.etag,
                            last_modified=out.last_modified, requests_used=ctx.budget.used,
                            elapsed_ms=out.total_ms, bytes_received=out.bytes_received,
                            observed_format=det.fmt, final_url=out.final_url,
                            content_type=out.content_type, encoding=det.encoding,
                            truncated=out.truncated,
                            levels={"sample_obtained": False, "sample_parsed": False},
                            raw={"detect": det.as_dict()})
        try:
            data = json.loads(out.content.decode(det.encoding or "utf-8", "replace"))
        except Exception as exc:  # noqa: BLE001
            res.error_type = ErrorType.PARSE.value
            res.reason_code = "JSON_PARSE_ERROR"
            res.error_message = "JSON 解析失败：%s: %s" % (type(exc).__name__, str(exc)[:200])
            res.add_issue("PARSE_ERROR", severity="error", field_="endpoint",
                          message=res.error_message)
            return res

        mapping = self._mapping(ctx)
        record_path = mapping.get("record_path")
        if record_path:
            records = pluck(data, record_path)
            if records is None:
                scan = structural_json_scan(data)
                res.raw["structural_scan"] = scan
                res.error_type = ErrorType.CONFIG.value
                res.reason_code = "RECORD_PATH_NOT_FOUND"
                res.error_message = "声明路径 %r 在响应中不存在" % record_path
                res.add_issue("RECORD_PATH_NOT_FOUND", severity="error",
                              field_="record_path",
                              message="%s；结构扫描：path=%s count=%s"
                                      % (res.error_message, scan.get("path"),
                                         scan.get("count"))[:500])
                res.note = res.error_message
                return res
        elif isinstance(data, list):
            records = data          # 根就是记录数组：唯一无歧义的形态，允许直接渲染
        else:
            # 根是对象且没有声明 record_path：**不猜**（HAL/JSON:API 这类超媒体响应会把人带偏）
            scan = structural_json_scan(data)
            res.raw["structural_scan"] = scan
            res.error_type = ErrorType.ADAPTER.value
            res.reason_code = "ADAPTER_REQUIRED"
            res.error_message = ("响应里没有声明映射（record_path），"
                                 "无法在不猜契约的前提下渲染记录")
            res.add_issue("ADAPTER_REQUIRED", severity="warning", field_="adapter_config",
                          message=("%s；结构扫描：path=%s count=%s coverage=%s"
                                   % (res.error_message, scan.get("path"),
                                      scan.get("count"), scan.get("coverage")))[:500])
            res.note = res.error_message
            return res

        if isinstance(records, dict):
            records = [records]
        if not isinstance(records, list):
            res.error_type = ErrorType.PARSE.value
            res.reason_code = "RECORDS_NOT_LIST"
            res.error_message = "record_path 指向的不是数组也不是对象"
            res.add_issue("PARSE_ERROR", severity="error", field_="record_path",
                          message=res.error_message)
            return res

        title_field = mapping.get("title_field")
        date_field = mapping.get("date_field")
        url_field = mapping.get("url_field")
        id_field = mapping.get("id_field")
        if not any((title_field, date_field, url_field, id_field)):
            res.error_type = ErrorType.ADAPTER.value
            res.reason_code = "ADAPTER_REQUIRED"
            res.error_message = "只有 record_path，缺少 title/date/url/id 字段映射"
            res.add_issue("ADAPTER_REQUIRED", severity="warning", field_="adapter_config",
                          message=res.error_message)
            return res

        items: list[CollectedItem] = []
        missing = {"title": 0, "date": 0, "url": 0, "id": 0}
        base_url = ctx.endpoint_url
        for rec in records[: max(1, int(ctx.max_items))]:
            if not isinstance(rec, dict):
                res.add_issue("RECORD_NOT_OBJECT", severity="warning", field_="records",
                              message="数组元素不是对象，已跳过")
                continue
            title = _record_field(rec, title_field, FIELD_PATTERNS["title"])
            url = _record_field(rec, url_field, FIELD_PATTERNS["url"])
            date_val = _record_field(rec, date_field, FIELD_PATTERNS["date"])
            rid = _record_field(rec, id_field, FIELD_PATTERNS["id"])
            if not _filled(title):
                missing["title"] += 1
            if not _filled(date_val):
                missing["date"] += 1
            if not _filled(url):
                missing["url"] += 1
            if not _filled(rid):
                missing["id"] += 1
            link = str(url).strip() if _filled(url) else ""
            if link and not link.startswith(("http://", "https://")):
                link = urljoin(base_url, link)
            if not link and not _filled(title):
                continue                       # 既无标题又无链接：无法入库，跳过（已计数）
            items.append(CollectedItem(
                url=link or base_url,
                title=clean_html_text(str(title))[:400] if _filled(title) else "",
                summary="",
                published_at=_parse_date(date_val),
                guid=str(rid)[:300] if _filled(rid) else None,
                raw={"record_keys": sorted(rec.keys())[:30]},
            ))

        for field_name, count in missing.items():
            if count:
                declared = {"title": title_field, "date": date_field, "url": url_field,
                            "id": id_field}[field_name] or FIELD_PATTERNS[field_name]
                res.add_issue("FIELD_MISSING", severity="warning", field_=str(declared)[:60],
                              message="%d/%d 条记录缺少 %s 字段"
                                      % (count, len(records), field_name))

        res.items = items
        res.sample_count = len(records)
        cov = {"title": 1 - missing["title"] / max(1, len(records)),
               "date": 1 - missing["date"] / max(1, len(records)),
               "url": 1 - missing["url"] / max(1, len(records)),
               "id": 1 - missing["id"] / max(1, len(records))}
        res.raw["field_coverage"] = {k: round(v, 3) for k, v in cov.items()}
        res.levels["sample_obtained"] = len(records) >= 1
        res.levels["sample_parsed"] = bool(len(items) >= 1 and cov["title"] > 0.5
                                           and (cov["date"] > 0.3 or cov["url"] > 0.5))
        res.ok = bool(items)
        res.date_available = cov["date"] > 0
        res.date_source = "json_date_field" if res.date_available else None
        res.text_chars = sum(len(i.title) + len(i.summary) for i in items)
        res.detail_url = next((i.url for i in items if i.url and i.url != base_url), None)
        if not res.ok:
            res.error_type = ErrorType.PARSE.value
            res.reason_code = "NO_USABLE_RECORDS"
            res.error_message = "记录数组存在但没有一条能渲染出标题/链接"
        sample_keys = sorted(records[0].keys())[:8] if records and isinstance(
            records[0], dict) else []
        res.note = "%d 条记录（keys=%s）" % (len(records), ",".join(sample_keys) or "-")
        return res


ADAPTER = JsonAdapter()
