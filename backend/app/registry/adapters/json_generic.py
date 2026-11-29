"""
adapters/json_generic.py —— 声明式 JSON/XML API 适配器（含结构扫描，移植 se_v06/probe.py::_structural_json_scan）

核心立场：**不猜 API 契约**。
- 有声明映射（record_path/title_field/date_field/url_field/id_field）→ 按映射渲染记录；
  某个字段在记录里缺失时只记 issue，不崩、不伪造空值。
- 没有声明映射 → 允许做结构扫描"告诉运维记录数组在哪一层、字段覆盖率多少"，
  但结果一律判 `ADAPTER_REQUIRED`（HAL 默认响应这类超媒体 API 就是典型：记录藏在
  `_embedded` 里且字段名是业务黑话，扫描能定位但不能替人决定语义）。

v0.6.1 补齐的缺口（都只在"有声明"的前提下生效，不引入新的猜测）：
  1. **路径**：点号路径之外支持 JSONPath-lite（`$.a.b[0].c`、`$[1]`、`[1][2]`），
     以及"数组套数组"（World Bank 的 `[meta, [rows]]`）的显式/自动解包；
  2. **字段别名列表**：`title_field: ["title", "title_s", "name"]` 按序取第一个非空；
  3. **按记录再嵌套**：`title_field: "metadata.title"`（记录内部的点号路径）；
  4. **分页**：`pagination: {kind: offset|cursor|page, param, size_param, page_size, max_pages}`；
  5. **时间格式**：`date_format: iso|epoch|epoch_ms|yyyymmdd|custom:%d/%m/%Y`；
  6. **单位与周期透传**：`unit_field` / `period_field` → 进 `item.raw` 与 `results.raw` 覆盖率；
  7. **溯源**：每条记录保留 `raw["record"]`（裁剪后的原始记录），不再只有键名。
  8. **SDMX/JSON-stat 分流**：统计响应交给 `sdmx` 适配器解析成数据点，
     绝不把统计载荷当"文章记录"硬渲染（见 `sdmx.looks_like_sdmx`）。
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qsl, urlencode

from ...collectors.base import CollectedItem
from ...processing.text import clean_html_text
from .base import (Adapter, AdapterContext, AdapterResult, ErrorType,
                   detect_encoding_or_text, fetch_once, not_modified_result)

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

# 原始记录入库前的裁剪上限（溯源要留下，但不能把整份响应塞进每一条条目）
RAW_RECORD_MAX_KEYS = 40
RAW_RECORD_MAX_STR = 400


def _filled(value: Any) -> bool:
    return value not in (None, "", [], {})


# ============================================================ 路径：点号 + JSONPath-lite
_PATH_TOKEN_RE = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def parse_path(path: str | None) -> list:
    """`$.a.b[0].c` → ['a','b',0,'c']；`data.items` → ['data','items']；`[1]` → [1]。"""
    if not path:
        return []
    text = str(path).strip()
    if text.startswith("$"):
        text = text[1:]
    text = text.lstrip(".")
    tokens: list = []
    for m in _PATH_TOKEN_RE.finditer(text):
        key, idx = m.group(1), m.group(2)
        if idx is not None:
            tokens.append(int(idx))
        elif key is not None:
            k = key.strip()
            if not k or k == "$":
                continue
            tokens.append(int(k) if k.isdigit() else k)
    return tokens


def resolve_path(data: Any, path: str | None) -> Any:
    """
    按解析后的 token 逐层取值；任一层不存在返回 None（不抛异常）。

    数字 token 在数组上是下标，在对象上先试 int 键再试它的字符串形式
    （`items.0.rows` 这类旧写法要能继续用）。
    """
    node = data
    for tok in parse_path(path):
        if isinstance(tok, int):
            if isinstance(node, list):
                try:
                    node = node[tok]
                except IndexError:
                    return None
                continue
            if isinstance(node, dict):
                if tok in node:
                    node = node[tok]
                elif str(tok) in node:
                    node = node[str(tok)]
                else:
                    return None
                continue
            return None
        if isinstance(node, dict):
            if tok not in node:
                return None
            node = node[tok]
            continue
        if isinstance(node, list):
            # 字符串 token 对数组没有确定语义 → 不猜
            return None
        return None
    return node


def pluck(data: Any, path: str | None) -> Any:
    """
    按声明路径取值。支持 `items`、`data.records`、`$.result.rows`、`items.0.rows`、`$.a[1].b`。
    取不到返回 None（由调用方判 CONFIG/PARSE，不抛异常）。
    """
    if not path:
        return data
    return resolve_path(data, path)


def find_record_lists(obj: Any, prefix: str = "$", depth: int = 0) -> list[tuple[str, list]]:
    """
    找出"元素全是对象"的数组路径（用于数组套数组 `[meta, [rows]]` 的**显式**解包与提示）。

    只列路径，不替人拍板语义；返回值给 issue / raw 里的 `candidate_paths`。
    """
    out: list[tuple[str, list]] = []
    if depth > 3:
        return out
    if isinstance(obj, list):
        if obj and all(isinstance(x, dict) for x in obj[: min(5, len(obj))]):
            out.append((prefix, obj))
        for i, v in enumerate(obj[:5]):
            out.extend(find_record_lists(v, "%s[%d]" % (prefix, i), depth + 1))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            out.extend(find_record_lists(v, "%s.%s" % (prefix, k) if prefix != "$"
                                         else "$.%s" % k, depth + 1))
    return out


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


# ============================================================ 字段与日期
def _record_field(rec: dict, field: Any, fallback_pattern: str | None = None) -> Any:
    """
    按声明字段取值。`field` 可以是：
      * 字符串：普通键名，或记录内部的点号/下标路径（`metadata.title`、`items[0].name`）；
      * 别名列表：按顺序取第一个非空（`["title", "title_s", "name"]`）。
    声明为空时才用语义正则兜底（兜底也只用第一条命中）。
    """
    if isinstance(field, (list, tuple)):
        for item in field:
            val = _record_field(rec, item)
            if _filled(val):
                return val
        return None
    if field:
        direct = rec.get(field)
        if _filled(direct) or not isinstance(field, str) or not re.search(r"[.\[]", field):
            return direct
        nested = resolve_path(rec, field)
        return nested if nested is not None else direct
    if fallback_pattern:
        for k in rec:
            if re.search(fallback_pattern, str(k)) and _filled(rec.get(k)):
                return rec.get(k)
    return None


# 时间格式别名（`date_format` 配置的取值）
DATE_FORMAT_ALIASES = {
    "iso": None,             # 交给 fromisoformat 走
    "iso8601": None,
    "epoch": "epoch",
    "unix": "epoch",
    "epoch_ms": "epoch_ms",
    "unix_ms": "epoch_ms",
    "yyyymmdd": "%Y%m%d",
    "yyyymmddhhmmss": "%Y%m%d%H%M%S",
    "compact": "%Y%m%d",
    "ymd": "%Y-%m-%d",
    "dmy": "%d/%m/%Y",
    "mdy": "%m/%d/%Y",
}


def _epoch_to_dt(value: Any, *, millis: bool | None = None) -> datetime | None:
    try:
        ts = float(value)
    except (TypeError, ValueError):
        return None
    if millis is None:
        millis = abs(ts) > 1e11            # 毫秒/微秒/纳秒统一折算到秒
    if millis:
        ts = ts / 1000.0
    if ts > 1e11:                          # 微秒
        ts = ts / 1e6
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    except (ValueError, OSError, OverflowError):
        return None


def _parse_date(value: Any, fmt: str | None = None) -> datetime | None:
    """
    日期解析（`fmt` 来自 `date_format` 配置或字段映射）：

    `iso`（默认，fromisoformat + 常见 strptime 兜底）/ `epoch` / `epoch_ms` /
    `yyyymmdd` / `custom:<strptime 格式>` / 直接给 strptime 格式串。
    """
    if not _filled(value):
        return None
    mode = (DATE_FORMAT_ALIASES.get((fmt or "").strip().lower(), fmt) if fmt else None)
    if mode == "epoch" or mode == "epoch_ms":
        return _epoch_to_dt(value, millis=(mode == "epoch_ms"))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _epoch_to_dt(value)
    text = str(value).strip().replace("Z", "+00:00")
    if re.fullmatch(r"(?:19|20)\d{2}", text):
        # 世行/统计类 API 的 `date: "2025"`：只有年份，按 1 月 1 日 + YEAR 精度入库（不伪造月日）
        try:
            return datetime(int(text), 1, 1, tzinfo=timezone.utc)
        except ValueError:
            return None
    if re.fullmatch(r"(?:19|20)\d{2}-?(?:0[1-9]|1[0-2])", text):
        y, m = (text[:4], text[5:]) if "-" in text else (text[:4], text[4:])
        try:
            return datetime(int(y), int(m), 1, tzinfo=timezone.utc)
        except ValueError:
            return None
    if mode:                              # 显式 strptime 格式（custom:%d/%m/%Y → %d/%m/%Y）
        if mode.startswith("custom:"):
            mode = mode.split(":", 1)[1]
        try:
            return datetime.strptime(text[:32], mode).replace(tzinfo=timezone.utc)
        except ValueError:
            return None                    # 显式格式不匹配 → 不猜，交给上层记 issue
    for candidate in (text, text.replace(" ", "T", 1)):
        try:
            dt = datetime.fromisoformat(candidate)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    for pattern in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%d.%m.%Y", "%d/%m/%Y",
                    "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%Y%m%d",
                    "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S",
                    "%Y年%m月%d日", "%Y年%m月%d日 %H:%M"):
        try:
            return datetime.strptime(text[:32], pattern).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _trim_record(rec: dict) -> dict:
    """裁剪原始记录用于溯源（保留结构与值，超长字符串截断）。"""
    out: dict = {}
    for i, (k, v) in enumerate(rec.items()):
        if i >= RAW_RECORD_MAX_KEYS:
            out["__truncated_keys__"] = len(rec) - RAW_RECORD_MAX_KEYS
            break
        if isinstance(v, str) and len(v) > RAW_RECORD_MAX_STR:
            out[str(k)] = v[:RAW_RECORD_MAX_STR] + "…"
        elif isinstance(v, (dict, list)):
            text = json.dumps(v, ensure_ascii=False, default=str)
            out[str(k)] = v if len(text) <= RAW_RECORD_MAX_STR else text[:RAW_RECORD_MAX_STR] + "…"
        else:
            out[str(k)] = v
    return out


def _with_query(url: str, params: dict) -> str:
    """在 URL 上替换/追加查询参数（保留原有其它参数）。"""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if k not in params]
    for k, v in params.items():
        if v is not None:
            query.append((k, str(v)))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


class JsonAdapter(Adapter):
    """声明式 JSON 适配器。配置示例：
    {"record_path": "data.items", "title_field": "headline", "date_field": "published_at",
     "url_field": "link", "id_field": "id",
     "date_format": "iso", "unit_field": "unit", "period_field": "period",
     "pagination": {"kind": "offset", "param": "offset", "size_param": "rows",
                    "page_size": 20, "max_pages": 3}}
    """
    kind = "json"
    adapter_name = "json_generic"
    degradation_path = "json_to_html_list"
    default_config = {"record_path": None, "title_field": "title", "date_field": "date",
                      "url_field": "url", "id_field": "id",
                      "date_format": None, "unit_field": None, "period_field": None,
                      "pagination": None, "keep_raw_record": True}

    def validate_config(self, config: dict) -> list[str]:
        cfg = config or {}
        mapping = cfg.get("mapping") if isinstance(cfg.get("mapping"), dict) else cfg
        errs: list[str] = []
        if mapping.get("record_path") and not isinstance(mapping["record_path"], str):
            errs.append("record_path 必须是字符串路径（如 data.items 或 $.a[1].b）")
        pg = mapping.get("pagination")
        if pg is not None and not isinstance(pg, dict):
            errs.append("pagination 必须是对象（{kind, param, size_param, max_pages}）")
        elif isinstance(pg, dict) and str(pg.get("kind") or "offset").lower() not in (
                "offset", "cursor", "page"):
            errs.append("pagination.kind 只支持 offset|cursor|page")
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
            # 分页/时间格式这类"非字段"配置允许写在 mapping 外层
            for key in ("pagination", "date_format", "max_pages", "page_size"):
                if key in raw and key not in nested:
                    cfg[key] = raw[key]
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
        text = out.content.decode(det.encoding or "utf-8", "replace")
        mapping = self._mapping(ctx)

        # ---- 统计载荷分流：SDMX-JSON / SDMX-ML / JSON-stat 一律交给 sdmx 解析成数据点
        delegated = self._delegate_stats(ctx, out, det, text, mapping)
        if delegated is not None:
            return delegated

        res = AdapterResult(ok=False, items=[], http_status=out.status, etag=out.etag,
                            last_modified=out.last_modified, requests_used=ctx.budget.used,
                            elapsed_ms=out.total_ms, bytes_received=out.bytes_received,
                            observed_format=det.fmt, final_url=out.final_url,
                            content_type=out.content_type, encoding=det.encoding,
                            truncated=out.truncated,
                            levels={"sample_obtained": False, "sample_parsed": False},
                            raw={"detect": det.as_dict()})
        try:
            data = json.loads(text)
        except Exception as exc:  # noqa: BLE001
            res.error_type = ErrorType.PARSE.value
            res.reason_code = "JSON_PARSE_ERROR"
            res.error_message = "JSON 解析失败：%s: %s" % (type(exc).__name__, str(exc)[:200])
            res.add_issue("PARSE_ERROR", severity="error", field_="endpoint",
                          message=res.error_message)
            return res

        records, res2 = self._records_from(ctx, data, mapping, res, headers=headers)
        if res2 is not None:
            return res2
        if records is None:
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

        date_format = mapping.get("date_format")
        unit_field = mapping.get("unit_field")
        period_field = mapping.get("period_field")
        keep_raw = mapping.get("keep_raw_record")
        dates_failed = 0
        units, periods = {}, {}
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
            unit = _record_field(rec, unit_field) if unit_field else None
            period = _record_field(rec, period_field) if period_field else None
            if not _filled(title):
                missing["title"] += 1
            if not _filled(date_val):
                missing["date"] += 1
            if not _filled(url):
                missing["url"] += 1
            if not _filled(rid):
                missing["id"] += 1
            published = _parse_date(date_val, date_format)
            if _filled(date_val) and published is None:
                dates_failed += 1
                res.add_issue("DATE_PARSE_FAILED", severity="warning", field_=str(date_field)[:60],
                              message="日期 %r 无法按 date_format=%r 解析（未填采集时间）"
                                      % (str(date_val)[:40], date_format))
            if _filled(unit):
                units[str(unit)[:40]] = units.get(str(unit)[:40], 0) + 1
            if _filled(period):
                periods[str(period)[:40]] = periods.get(str(period)[:40], 0) + 1
            link = str(url).strip() if _filled(url) else ""
            if link and not link.startswith(("http://", "https://")):
                link = urljoin(base_url, link)
            if not link and not _filled(title):
                continue                       # 既无标题又无链接：无法入库，跳过（已计数）
            record_raw = {"record_keys": sorted(rec.keys())[:30]}
            if keep_raw:
                record_raw["record"] = _trim_record(rec)
            if _filled(unit):
                record_raw["unit"] = str(unit)[:120]
            if _filled(period):
                record_raw["period"] = str(period)[:60]
            summary = "；".join(
                x for x in (
                    ("period=%s" % str(period)[:60]) if _filled(period) else None,
                    ("unit=%s" % str(unit)[:120]) if _filled(unit) else None) if x)
            items.append(CollectedItem(
                url=link or base_url,
                title=clean_html_text(str(title))[:400] if _filled(title) else "",
                summary=summary[:500],
                published_at=published,
                guid=str(rid)[:300] if _filled(rid) else None,
                raw=record_raw,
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
        if unit_field or period_field:
            # 单位/周期透传的覆盖率（统计口径的"可用度"证据，也是漂移检测基线）
            res.raw["passthrough"] = {
                "unit_field": unit_field, "period_field": period_field,
                "units": sorted(units)[:12], "periods": sorted(periods)[:12],
                "unit_coverage": round(sum(units.values()) / max(1, len(records)), 3),
                "period_coverage": round(sum(periods.values()) / max(1, len(records)), 3)}
        if dates_failed:
            res.raw["date_parse_failed"] = dates_failed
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
        res.note = "%d 条记录（keys=%s）%s" % (
            len(records), ",".join(sample_keys) or "-",
            ("，分页 %s 页" % res.raw["pagination"]["pages_fetched"])
            if res.raw.get("pagination") else "")
        return res

    # ------------------------------------------------------------------ 子步骤
    def _delegate_stats(self, ctx: AdapterContext, out, det, text: str,
                        mapping: dict) -> AdapterResult | None:
        """
        统计载荷分流：`SDMX-JSON` / `SDMX-ML` / `JSON-stat` 交给 `sdmx` 解析成数据点。

        为什么必须在 json 适配器里做：`registry_sources.endpoint_kind` 的声明枚举里没有
        `sdmx`（13 个声明 kind 是既有契约，本期不改），而 Gemini 交付表里 7 个源就是
        `content_types=sdmx_api|time_series_api|statistical_database` + `REST_API`。
        不在这里分流，它们只会被判 `ADAPTER_REQUIRED` 或被硬渲染成"一条文章"。
        可用 `adapter_config.disable_sdmx_autodetect=true` 关掉。
        """
        if (ctx.config or {}).get("disable_sdmx_autodetect"):
            return None
        from .sdmx import looks_like_sdmx, now_iso, parse_sdmx_payload, result_for_parsed  # noqa: PLC0415

        fmt = looks_like_sdmx(text[:400000], content_type=out.content_type)
        if not fmt:
            return None
        parsed = parse_sdmx_payload(out.content, content_type=out.content_type, text=text,
                                   source_url=out.final_url or ctx.endpoint_url,
                                   retrieved_at=now_iso(ctx.now), config=mapping)
        res = result_for_parsed(parsed, ctx=ctx, out=out, det=det, cfg=mapping)
        res.raw["delegated_from"] = "json_generic"
        res.raw["stats_format"] = fmt
        res.add_issue("STATS_PAYLOAD", severity="info", field_="endpoint",
                      message="统计载荷（%s）已按数据点解析，未走文章记录映射" % fmt)
        return res

    def _records_from(self, ctx: AdapterContext, data: Any, mapping: dict,
                      res: AdapterResult, *, headers: dict | None) -> tuple[list | None, AdapterResult | None]:
        """定位记录数组（含数组套数组解包 + 分页取回）。返回 (records, early_result)。"""
        record_path = mapping.get("record_path")
        auto_path = None
        if record_path:
            records = pluck(data, record_path)
            if records is None:
                scan = structural_json_scan(data)
                cands = [p for p, _ in find_record_lists(data)][:6]
                res.raw["structural_scan"] = scan
                res.raw["candidate_paths"] = cands
                res.error_type = ErrorType.CONFIG.value
                res.reason_code = "RECORD_PATH_NOT_FOUND"
                res.error_message = "声明路径 %r 在响应中不存在" % record_path
                res.add_issue("RECORD_PATH_NOT_FOUND", severity="error",
                              field_="record_path",
                              message=("%s；结构扫描：path=%s count=%s；可选路径：%s"
                                       % (res.error_message, scan.get("path"),
                                          scan.get("count"), ",".join(cands[:4])))[:500])
                res.note = res.error_message
                return None, res
        elif isinstance(data, list):
            if all(isinstance(x, dict) for x in data[: min(5, len(data))]) or not data:
                records = data          # 根就是记录数组：唯一无歧义的形态，允许直接渲染
            else:
                # 数组套数组（World Bank `[meta, [rows]]`）：只在"唯一候选"时自动解包
                cands = [(p, lst) for p, lst in find_record_lists(data) if p != "$"]
                if len(cands) == 1:
                    auto_path, records = cands[0]
                    res.raw["auto_unwrapped_path"] = auto_path
                    res.add_issue("RECORD_ARRAY_UNWRAPPED", severity="info",
                                  field_="record_path",
                                  message="根是数组套数组，已按唯一候选路径 %s 取记录"
                                          "（建议显式声明 record_path）" % auto_path)
                else:
                    scan = structural_json_scan(data)
                    res.raw["structural_scan"] = scan
                    res.raw["candidate_paths"] = [p for p, _ in cands][:6]
                    res.error_type = ErrorType.ADAPTER.value
                    res.reason_code = "ADAPTER_REQUIRED"
                    res.error_message = ("根数组里没有唯一的记录数组（候选 %d 个），"
                                         "需要显式 record_path（如 $[1]）" % len(cands))
                    res.add_issue("ADAPTER_REQUIRED", severity="warning",
                                  field_="adapter_config", message=res.error_message[:500])
                    res.note = res.error_message
                    return None, res
        else:
            # 根是对象且没有声明 record_path：**不猜**（HAL/JSON:API 这类超媒体响应会把人带偏）
            scan = structural_json_scan(data)
            res.raw["structural_scan"] = scan
            res.raw["candidate_paths"] = [p for p, _ in find_record_lists(data)][:6]
            res.error_type = ErrorType.ADAPTER.value
            res.reason_code = "ADAPTER_REQUIRED"
            res.error_message = ("响应里没有声明映射（record_path），"
                                 "无法在不猜契约的前提下渲染记录")
            res.add_issue("ADAPTER_REQUIRED", severity="warning", field_="adapter_config",
                          message=("%s；结构扫描：path=%s count=%s coverage=%s"
                                   % (res.error_message, scan.get("path"),
                                      scan.get("count"), scan.get("coverage")))[:500])
            res.note = res.error_message
            return None, res

        if isinstance(records, dict):
            records = [records]
        if not isinstance(records, list):
            res.error_type = ErrorType.PARSE.value
            res.reason_code = "RECORDS_NOT_LIST"
            res.error_message = "record_path 指向的不是数组也不是对象"
            res.add_issue("PARSE_ERROR", severity="error", field_="record_path",
                          message=res.error_message)
            return None, res

        records = self._paginate(ctx, records, mapping, res, record_path=record_path,
                                 auto_path=auto_path, headers=headers)
        return records, None

    def _paginate(self, ctx: AdapterContext, records: list, mapping: dict,
                  res: AdapterResult, *, record_path: str | None, auto_path: str | None,
                  headers: dict | None) -> list:
        """
        按 `pagination` 声明继续取页（offset / cursor / page），受 `ctx.budget` 约束。

        预算耗尽不是错误：停在该页并记 `stop_reason=REQUEST_BUDGET`（宁可少取，不可超预算）。
        没声明 `pagination` 时不发第二个请求。
        """
        pg = mapping.get("pagination")
        if not isinstance(pg, dict) or not pg:
            return records
        kind = str(pg.get("kind") or "offset").lower()
        param = str(pg.get("param") or ("offset" if kind == "offset" else
                                       "cursor" if kind == "cursor" else "page"))
        size_param = pg.get("size_param")
        page_size = pg.get("page_size") or pg.get("size")
        max_pages = max(1, int(pg.get("max_pages") or 2))
        cursor_path = pg.get("cursor_path") or pg.get("next_path")
        has_more_path = pg.get("has_more_path")
        out = list(records)
        info = {"kind": kind, "param": param, "pages_fetched": 1, "max_pages": max_pages,
                "stop_reason": None, "per_page_counts": [len(records)]}
        cursor = pg.get("cursor") or None
        page = 1
        while info["pages_fetched"] < max_pages:
            if ctx.budget.remaining <= 0:
                info["stop_reason"] = "REQUEST_BUDGET"
                break
            page += 1
            if kind == "offset":
                params = {param: (page - 1) * (int(page_size) if page_size else len(records))}
            elif kind == "page":
                params = {param: page}
            else:                                    # cursor
                if not cursor:
                    info["stop_reason"] = "NO_CURSOR"
                    break
                params = {param: cursor}
            if size_param and page_size:
                params[str(size_param)] = int(page_size)
            url = _with_query(getattr(ctx, "endpoint_url"), params)
            page_ctx = replace(ctx, endpoint_url=url, etag=None, last_modified=None)
            # 预算只在这里记一次账：交给 fetch_once 统一 take(1)，避免"先 take 再 take"双扣
            out_p, early = fetch_once(page_ctx, accept="application/json;q=0.9, */*;q=0.5",
                                      extra_headers=headers)
            if early is not None or out_p is None or not out_p.ok:
                info["stop_reason"] = "PAGE_FETCH_FAILED"
                info["last_page_error"] = (early.error_message if early is not None
                                           else (out_p.error_message if out_p else "no response"))
                break
            det_p = detect_encoding_or_text(out_p.content, out_p.content_type)
            try:
                page_data = json.loads(out_p.content.decode(det_p.encoding or "utf-8", "replace"))
            except Exception:  # noqa: BLE001
                info["stop_reason"] = "PAGE_PARSE_ERROR"
                break
            path = record_path or auto_path
            page_records = pluck(page_data, path) if path else page_data
            if isinstance(page_records, dict):
                page_records = [page_records]
            if not isinstance(page_records, list) or not page_records:
                info["stop_reason"] = "EMPTY_PAGE"
                break
            out.extend(page_records)
            info["pages_fetched"] += 1
            info["per_page_counts"].append(len(page_records))
            info["page_urls"] = (info.get("page_urls") or []) + [url][-5:]
            if has_more_path and not _filled(pluck(page_data, has_more_path)):
                info["stop_reason"] = "NO_MORE"
                break
            if kind == "cursor":
                next_cursor = pluck(page_data, cursor_path) if cursor_path else None
                if not _filled(next_cursor) or str(next_cursor) == str(cursor):
                    info["stop_reason"] = "NO_MORE"
                    break
                cursor = next_cursor
        res.raw["pagination"] = info
        if info["stop_reason"] == "REQUEST_BUDGET":
            res.add_issue("PAGINATION_BUDGET_STOP", severity="info", field_="pagination",
                          message="分页到预算上限即停（已取 %d 页）" % info["pages_fetched"])
        return out


ADAPTER = JsonAdapter()
