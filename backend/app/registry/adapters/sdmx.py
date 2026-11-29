"""
adapters/sdmx.py —— 统计数据库适配器（SDMX-JSON / SDMX-ML 2.1·3.0 / JSON-stat 2.0）

为什么单独一个适配器（而不是塞进 `json_generic`）：
统计响应是**数据点**，不是文章。一条 SDMX 观测的语义是
`(indicator, geo, period) -> value + unit + status`，而正文提取器只能从中抽出一堆数字文本，
既丢维度也丢单位与修订标记。因此本模块的硬性立场是：

1. **绝不把 SDMX 响应当正文交给 HTML 提取器**（`uses_html_extractor = False`，
   且 `html.py` 一侧对 SDMX 载荷显式拒绝，见 `html.SDMX_GUARD_REASON`）；
2. 每个数据点必须同时保留：`value`（数值）、`unit`（单位）、`period`（统计周期）、
   `published_at`（发布时间，取自响应头 `Prepared`/`validFrom`/JSON-stat `updated`）、
   `status`（修订状态原始码，如 `A`/`O`/`P`/`F`/`E`）与 `source_url`（原始出处）；
3. 失败必须给 `reason_code`：`SDMX_NO_DATA` / `SDMX_PARSE_ERROR` / `SDMX_UNKNOWN_DIMENSION`，
   而不是笼统的 `PARSE`。

支持的响应形态（都用真实样本验证过，见 `research/v0.6.1/adapter_samples/`）：
  * **SDMX-JSON 2.0 / 1.0**（`dataSets[].series{key:{observations}}` + `structure.dimensions`）
    —— 样本：ECB `EXR/D.USD.EUR.SP00.A`（`ecb_sdmx_json.json`）；
  * **SDMX-ML 2.1 GenericData**（`<generic:Series>`/`<generic:Obs>`）
    —— 样本：ECB 同一数据流（`ecb_sdmx_ml.xml`）；
  * **SDMX-ML 2.1 StructureSpecific / 3.0**（`<Series FREQ=".."><Obs TIME_PERIOD=..>` 形态）；
  * **JSON-stat 2.0**（Eurostat `format=JSON`：`id/size/dimension/value/status`）
    —— 样本：Eurostat `nama_10_gdp`（`eurostat_jsonstat.json`）。

维度识别**不做"看起来像"的猜测**：只按 SDMX 的 `role="time"` 与标准维度/属性代码表识别，
识别不出时间维就报 `SDMX_UNKNOWN_DIMENSION`（因为 `period` 是数据点的主键之一，缺它就无法定身份）。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

from ...collectors.base import CollectedItem
from .base import (Adapter, AdapterContext, AdapterResult, ErrorType, detect_encoding_or_text,
                   fetch_once, not_modified_result)

# ---------------------------------------------------------------- 代码表（只放标准名）
# 时间维：SDMX 标准角色 role="time"，代码名兜底
PERIOD_DIM_IDS = {"TIME_PERIOD", "TIME", "PERIOD", "TIME_PERIOD_RANGE"}
# 地区维
GEO_DIM_IDS = {"GEO", "REF_AREA", "LOCATION", "COUNTRY", "REGION", "GEO_PICT", "REPORTER",
               "AREA", "TERRITORY"}
# 指标维（"这个数在说什么"）
INDICATOR_DIM_IDS = {"INDICATOR", "INDICATOR_ID", "NA_ITEM", "SUBJECT", "MEASURE", "ADP_ITEM",
                     "ACTIVITY", "ITEM", "SERIES", "SERIES_ID", "BOP_ITEM", "TRADE_FLOW",
                     "PRODUCT", "VARIABLE"}
# 单位类属性（按优先级取值，取到即停）
UNIT_ATTR_IDS = ("UNIT_MEASURE", "UNIT", "UNIT_INDEX_BASE", "CURRENCY", "UNIT_MULT")
# 修订/状态类属性
STATUS_ATTR_IDS = ("OBS_STATUS", "STATUS", "OBS_CONF", "CONF_STATUS")

# OBS_STATUS 代码 → 是否"非最终值"（修订/估计/预测/临时）。语义照 SDMX CL_OBS_STATUS；
# 这里只用于给 `revision_flag` 一个可审计含义，**不改写原始码**（`status` 永远是原值）。
NON_FINAL_STATUS = {
    "B": "break_in_series",       # 序列断裂
    "D": "definition_differs",    # 定义变化
    "E": "estimated",             # 估计值
    "F": "forecast",              # 预测值
    "I": "imputed",               # 插补值
    "M": "missing",               # 缺值
    "N": "not_significant",       # 无统计显著性
    "O": "out_of_scope",          # 该期不适用/超出范围（部分机构也用于 provisional）
    "P": "provisional",           # 临时值
    "R": "revised",               # 已修订
    "S": "seasonally_adjusted_partial",
}
# 明确表示"该观测无数值"的标记（SDMX 用 ":" / ".." / "NaN" / "c" 表示缺值）
MISSING_TOKENS = {":", "..", ".", "nan", "null", "", "c", "-"}

# 失败原因码（本适配器对外的唯一三种）
RC_NO_DATA = "SDMX_NO_DATA"
RC_PARSE = "SDMX_PARSE_ERROR"
RC_UNKNOWN_DIM = "SDMX_UNKNOWN_DIMENSION"

SDMX_ACCEPT = ("application/vnd.sdmx.data+json;version=1.0.0, "
               "application/vnd.sdmx.genericdata+xml;version=2.1, "
               "application/vnd.sdmx.structurespecificdata+xml;version=2.1, "
               "application/json;q=0.9, application/xml;q=0.7, text/xml;q=0.6, */*;q=0.5")

_SDMX_JSON_KEYS = ("dataSets", "structure")
_SDMX_ML_HINTS = ("genericdata", "structurespecificdata", "sdmx", "compactdata", "metadatasets")
_JSONSTAT_KEYS = ("class", "dimension", "value")


# ================================================================ 数据点
@dataclass
class DataPoint:
    """一条统计观测（语义记录的最小单元）。"""
    indicator: str | None = None
    geo: str | None = None
    period: str | None = None
    value: float | None = None
    unit: str | None = None
    status: str | None = None
    revision_flag: bool = False
    published_at: str | None = None
    source_url: str = ""
    retrieved_at: str | None = None
    series_key: dict = field(default_factory=dict)
    missing_reason: str | None = None
    extras: dict = field(default_factory=dict)

    def key(self) -> str:
        return "%s|%s|%s" % (self.indicator or "-", self.geo or "-", self.period or "-")

    def title(self) -> str:
        head = " · ".join(x for x in (self.indicator, self.geo, self.period) if x) or "数据点"
        if self.value is None:
            return "%s = （缺值%s）" % (head, ":%s" % self.missing_reason
                                       if self.missing_reason else "")
        unit = (" " + self.unit) if self.unit and self.unit not in ("", "0") else ""
        return "%s = %s%s" % (head, _fmt_num(self.value), unit)

    def summary(self) -> str:
        bits = []
        if self.status:
            bits.append("status=%s" % self.status)
        if self.revision_flag:
            bits.append("revision_flag=%s" % NON_FINAL_STATUS.get(self.status or "", "non_final"))
        if self.unit:
            bits.append("unit=%s" % self.unit)
        if self.published_at:
            bits.append("published_at=%s" % self.published_at)
        if self.source_url:
            bits.append("source=%s" % self.source_url)
        return "；".join(bits)

    def as_record(self) -> dict:
        """溯源壳：落 `CollectedItem.raw` 与 `AdapterResult.raw` 的同一份字段。"""
        return {"indicator": self.indicator, "geo": self.geo, "period": self.period,
                "value": self.value, "unit": self.unit, "status": self.status,
                "revision_flag": self.revision_flag, "published_at": self.published_at,
                "source_url": self.source_url, "retrieved_at": self.retrieved_at,
                "series_key": self.series_key, "missing_reason": self.missing_reason,
                "extras": self.extras}


@dataclass
class SdmxParseResult:
    """一次统计响应的解析结果（ok=False 时 reason_code 必填）。"""
    ok: bool
    fmt: str = "unknown"                    # sdmx_json | sdmx_ml | jsonstat
    points: list[DataPoint] = field(default_factory=list)
    reason_code: str | None = None
    error: str | None = None
    structure: dict = field(default_factory=dict)
    published_at: str | None = None
    notes: list[str] = field(default_factory=list)


def _fmt_num(value: float) -> str:
    """人读格式：大数用千分位（不用科学计数法，统计值必须原样可读）。"""
    if value is None:
        return ""
    if abs(value) >= 1e6:
        return format(value, ",.3f").rstrip("0").rstrip(".")
    if value and abs(value) < 1e-4:
        return "%.6g" % value
    return ("%f" % value).rstrip("0").rstrip(".")


def _to_float(raw: Any) -> tuple[float | None, str | None]:
    """数值转换：返回 (value, missing_reason)；不做四舍五入、不填 0。"""
    if raw is None:
        return None, "null"
    if isinstance(raw, bool):
        return None, "boolean"
    if isinstance(raw, (int, float)):
        return (float(raw), None) if raw == raw else (None, "nan")   # NaN 自查
    text = str(raw).strip().replace("\u2212", "-").replace("\u00a0", "")
    if text.lower() in MISSING_TOKENS:
        return None, text or "empty"
    text = text.replace(" ", "")
    # 有些机构用逗号做小数位或千分位：只在明确"单一逗号且无点"时按小数处理
    if text.count(",") == 1 and "." not in text:
        text = text.replace(",", ".")
    else:
        text = text.replace(",", "")
    try:
        return float(text), None
    except ValueError:
        return None, "not_numeric:%s" % text[:20]


def now_iso(ctx_now: datetime | None) -> str:
    """把 `AdapterContext.now`（可能是 naive）规范成带时区的 ISO 字符串。"""
    dt = ctx_now or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


_now_iso = now_iso          # 兼容内部旧名


# ================================================================ 形态识别
def looks_like_sdmx(text: str, *, content_type: str = "") -> str | None:
    """
    判定响应是否统计结构化载荷；返回 `sdmx_json` / `sdmx_ml` / `jsonstat` / None。

    只做**形态证据**判断（顶层键、根元素本地名、Content-Type），不做语义猜测。
    """
    ct = (content_type or "").lower()
    head = (text or "")[:4000].lstrip()
    if not head:
        return None
    if "sdmx" in ct and "json" in ct:
        return "sdmx_json"
    if head[0] in "{[":
        # 廉价前置判据：先看前 4KB 有没有 SDMX-JSON / JSON-stat 的招牌键，
        # 避免对每一个 JSON API 响应都整份 json.loads 一次（那等于把解析做两遍）。
        probe = head.replace(" ", "").replace("\n", "")
        if '"dataSets"' not in probe and '"class"' not in probe \
                and '"structure"' not in probe:
            return None
        try:
            obj = json.loads(text)
        except Exception:  # noqa: BLE001 — 截断样本可能 parse 不了，退回字符串证据
            if all('"%s"' % k in head for k in _SDMX_JSON_KEYS):
                return "sdmx_json"
            if all('"%s"' % k in head for k in _JSONSTAT_KEYS):
                return "jsonstat"
            return None
        if isinstance(obj, dict):
            if "dataSets" in obj and ("structure" in obj or "data" in obj):
                return "sdmx_json"
            if obj.get("class") == "dataset" and "dimension" in obj and "value" in obj:
                return "jsonstat"
            if "errors" in obj and isinstance(obj.get("errors"), list):
                return "sdmx_json"          # SDMX-JSON 错误响应
        return None
    if head[0] == "<":
        low = head.lower()
        # HTML 页面即使在讲 SDMX 也不是统计载荷（文档页里常见 "SDMX" 字样，必须排除）
        if "<!doctype html" in low or "<html" in low:
            return None
        if any(h in low for h in (":genericdata", ":structurespecificdata", ":compactdata",
                                  "generic:serieskey", "generic:obsvalue")):
            return "sdmx_ml"
        if "<series" in low and ("obs_value" in low or "time_period" in low):
            return "sdmx_ml"      # 无命名空间的 StructureSpecific
        if low.lstrip().startswith("<?xml") and ("generic:series" in low
                                                 or "generic:obs" in low):
            return "sdmx_ml"
        if "<error" in low and "sdmx" in low and "<message" in low:
            return "sdmx_ml"      # SDMX 错误响应也要按统计通道处理（拿得到错误码）
    return None


def _localname(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _attrs_local(el) -> dict:
    """去掉命名空间的属性字典（StructureSpecific 用属性承载维度）。"""
    return {_localname(k): v for k, v in el.attrib.items()}


# ================================================================ SDMX-JSON
def _pick(dims: Iterable[dict], wanted: set[str]) -> dict | None:
    for d in dims:
        if str(d.get("id") or "").upper() in wanted:
            return d
    return None


def _time_dim(dims: list[dict]) -> dict | None:
    for d in dims:
        if str(d.get("role") or "").lower() == "time":
            return d
    return _pick(dims, PERIOD_DIM_IDS)


def _attr_map(attr_defs: list[dict], idx_list: list) -> dict:
    """SDMX-JSON 属性数组 → {属性 id: 值 id}（None 表示该属性缺省）。"""
    out: dict[str, str] = {}
    for i, idx in enumerate(idx_list or []):
        if idx is None or i >= len(attr_defs):
            continue
        d = attr_defs[i]
        values = d.get("values") or []
        try:
            slot = values[int(idx)]
        except (IndexError, TypeError, ValueError):
            continue
        val = slot.get("id") or slot.get("name")
        if val not in (None, ""):
            out[str(d.get("id") or "")] = str(val)
    return out


def parse_sdmx_json(text: str, *, source_url: str = "",
                    retrieved_at: str | None = None) -> SdmxParseResult:
    """解析 SDMX-JSON 1.0/2.0（`structure.dimensions` + `dataSets[].series`）。"""
    try:
        doc = json.loads(text)
    except Exception as exc:  # noqa: BLE001
        return SdmxParseResult(False, "sdmx_json", reason_code=RC_PARSE,
                               error="JSON 解析失败：%s: %s" % (type(exc).__name__,
                                                               str(exc)[:200]))
    if not isinstance(doc, dict):
        return SdmxParseResult(False, "sdmx_json", reason_code=RC_PARSE,
                               error="SDMX-JSON 顶层不是对象")
    if doc.get("errors"):
        err = doc["errors"][0] if isinstance(doc["errors"], list) else doc["errors"]
        msg = str((err or {}).get("message") or err)[:300]
        code = RC_NO_DATA if re.search(r"(no\s*results|no\s*data|empty)", msg, re.I) else RC_PARSE
        return SdmxParseResult(False, "sdmx_json", reason_code=code,
                               error="SDMX 服务端返回错误：%s" % msg)

    structure = doc.get("structure") or doc.get("data", {}).get("structures", [{}])
    if isinstance(structure, list):
        structure = structure[0] if structure else {}
    if not isinstance(structure, dict):
        return SdmxParseResult(False, "sdmx_json", reason_code=RC_PARSE,
                               error="缺少 structure 对象")

    dims = structure.get("dimensions") or {}
    series_dims = list(dims.get("series") or [])
    obs_dims = list(dims.get("observation") or [])
    if not obs_dims and series_dims:
        # 3.0/部分网关把时间维放在 series 里（dimensionAtObservation=TIME_PERIOD 的翻转形态）
        cand = _time_dim(series_dims)
        if cand is not None:
            obs_dims = [cand]
            series_dims = [d for d in series_dims if d is not cand]
    tdim = _time_dim(obs_dims) or _time_dim(series_dims)
    if tdim is None:
        return SdmxParseResult(False, "sdmx_json", reason_code=RC_UNKNOWN_DIM,
                               error="无法识别时间维（既无 role=time，也无 TIME_PERIOD/TIME）",
                               structure={"series_dims": [d.get("id") for d in series_dims],
                                          "observation_dims": [d.get("id") for d in obs_dims]})
    time_in_series = tdim in series_dims
    geo_dim = _pick(series_dims, GEO_DIM_IDS)
    ind_dim = _pick([d for d in series_dims if d is not tdim], INDICATOR_DIM_IDS)

    attr_defs = (structure.get("attributes") or {})
    series_attrs = list(attr_defs.get("series") or [])
    obs_attrs = list(attr_defs.get("observation") or [])

    prepared = ((doc.get("header") or {}).get("prepared")
                or ((doc.get("data") or {}).get("prepared") if isinstance(doc.get("data"), dict)
                    else None))
    indicator_default = structure.get("name") or _dataflow_title(structure) or tdim.get("name")

    points: list[DataPoint] = []
    empty_series = 0
    datasets = doc.get("dataSets") or doc.get("data", {}).get("dataSets") or []
    if isinstance(datasets, dict):
        datasets = [datasets]
    for ds in datasets:
        if not isinstance(ds, dict):
            continue
        series_obj = ds.get("series") or {}
        if not series_obj and ds.get("observations"):
            # 无 series 层（单序列响应）
            series_obj = {"": {"observations": ds.get("observations") or {},
                               "attributes": ds.get("attributes") or []}}
        for skey, sval in series_obj.items():
            if not isinstance(sval, dict):
                continue
            s_attrs = _attr_map(series_attrs, sval.get("attributes") or [])
            coords = _split_key(skey)
            series_key: dict[str, str] = {}
            for i, code in enumerate(coords):
                if i < len(series_dims):
                    dim = series_dims[i]
                    # series_key 存**维度代码**（D/USD/…），不是下标：溯源与主键都要可读
                    series_key[str(dim.get("id"))] = _dim_code(dim, code)
            indicator = _dim_label(ind_dim, coords, series_dims) or indicator_default
            geo = _dim_label(geo_dim, coords, series_dims)
            unit = _unit_from_attrs(s_attrs)
            obs_obj = sval.get("observations") or {}
            if isinstance(obs_obj, list):       # 少数网关把 observations 写成数组
                obs_obj = {str(i): v for i, v in enumerate(obs_obj)}
            if not obs_obj:
                empty_series += 1
            for okey, oval in obs_obj.items():
                raw_value = oval[0] if isinstance(oval, list) else oval
                idx_attrs = oval[1:] if isinstance(oval, list) else []
                o_attrs = _attr_map(obs_attrs, idx_attrs)
                if time_in_series:
                    period = series_key.get(str(tdim.get("id")))
                else:
                    period = _obs_dim_label(obs_dims, okey)
                if period in (None, "", "None"):
                    period = None
                value, missing = _to_float(raw_value)
                status = _status_from_attrs({**o_attrs, **s_attrs})
                points.append(DataPoint(
                    indicator=indicator, geo=geo, period=period, value=value,
                    unit=unit, status=status,
                    revision_flag=bool(status and status.upper() in NON_FINAL_STATUS),
                    published_at=_iso_or_none(prepared), source_url=source_url,
                    retrieved_at=retrieved_at, series_key=series_key,
                    missing_reason=missing,
                    extras={"series_attributes": s_attrs, "observation_attributes": o_attrs}))

    return _finish(points, "sdmx_json", prepared, source_url, retrieved_at,
                   structure={"series_dims": [d.get("id") for d in series_dims],
                              "observation_dims": [d.get("id") for d in obs_dims],
                              "time_dim": tdim.get("id"), "indicator_dim":
                                  (ind_dim or {}).get("id"), "geo_dim": (geo_dim or {}).get("id"),
                              "name": structure.get("name"),
                              "dataflow": _dataflow_href(structure)},
                   empty_series=empty_series)


def _split_key(key: Any) -> list[str]:
    if key in (None, ""):
        return []
    return [p for p in str(key).split(":")]


def _dim_label(dim: dict | None, coords: list[str], dims: list[dict]) -> str | None:
    """维度取值 → **人类可读标签**（用于 indicator/geo 展示）。"""
    if dim is None:
        return None
    try:
        pos = dims.index(dim)
    except ValueError:
        return None
    if pos >= len(coords):
        return None
    code = coords[pos]
    values = dim.get("values") or []
    try:
        slot = values[int(code)]
    except (IndexError, TypeError, ValueError):
        return str(code)
    return str(slot.get("name") or slot.get("id") or code)


def _dim_code(dim: dict, code: Any) -> str:
    """维度取值 → **代码**（`D`/`USD`/…），用于 series_key 与数据点主键。"""
    values = dim.get("values") or []
    try:
        slot = values[int(code)]
    except (IndexError, TypeError, ValueError):
        return str(code)
    return str(slot.get("id") or slot.get("name") or code)


def _obs_dim_label(obs_dims: list[dict], okey: Any) -> str | None:
    """观测键 → 时间维取值（SDMX-JSON 的观测键通常是观测维的整数下标）。"""
    tdim = _time_dim(obs_dims)
    if tdim is None:
        return None
    try:
        pos = obs_dims.index(tdim)
    except ValueError:
        return None
    parts = _split_key(okey)
    if len(parts) <= pos:
        return None
    code = parts[pos]
    values = tdim.get("values") or []
    try:
        slot = values[int(code)]
    except (IndexError, TypeError, ValueError):
        return str(code)
    return str(slot.get("id") or slot.get("name") or code)


def _unit_from_attrs(attrs: dict) -> str | None:
    parts: list[str] = []
    for key in UNIT_ATTR_IDS:
        val = attrs.get(key)
        if not val:
            continue
        if key == "UNIT_MULT":
            if str(val) not in ("0", ""):
                parts.append("x10^%s" % val)
            continue
        parts.append(str(val))
    return " · ".join(parts) if parts else None


def _status_from_attrs(attrs: dict) -> str | None:
    for key in STATUS_ATTR_IDS:
        if attrs.get(key):
            return str(attrs[key])
    return None


def _dataflow_title(structure: dict) -> str | None:
    for link in (structure.get("links") or []):
        if isinstance(link, dict) and link.get("title"):
            return str(link["title"])
    return None


def _dataflow_href(structure: dict) -> str | None:
    for link in (structure.get("links") or []):
        if isinstance(link, dict) and link.get("href"):
            return str(link["href"])
    return None


def _iso_or_none(value: Any) -> str | None:
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return str(value)[:40]
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _finish(points: list[DataPoint], fmt: str, prepared: Any, source_url: str,
            retrieved_at: str | None, *, structure: dict,
            empty_series: int = 0) -> SdmxParseResult:
    """统一收尾：空数据判 SDMX_NO_DATA，其余按"有无数值"分级。"""
    res = SdmxParseResult(True, fmt, points=points, structure=structure,
                          published_at=_iso_or_none(prepared))
    if not points:
        res.ok = False
        res.reason_code = RC_NO_DATA
        res.error = ("响应结构可解析但没有观测（series 数=%d）" % empty_series
                     if empty_series else "响应结构可解析但没有观测")
        return res
    if not any(p.value is not None for p in points):
        res.ok = False
        res.reason_code = RC_NO_DATA
        res.error = "%d 个观测全部无数值（缺值标记：%s）" % (
            len(points), ",".join(sorted({p.missing_reason or "-" for p in points})[:5]))
        return res
    if not any(p.period for p in points):
        res.ok = False
        res.reason_code = RC_UNKNOWN_DIM
        res.error = "所有观测都取不到统计周期（时间维映射失败）"
        return res
    for p in points:
        p.source_url = p.source_url or source_url
        p.retrieved_at = p.retrieved_at or retrieved_at
    return res


# ================================================================ SDMX-ML
def parse_sdmx_ml(data: bytes, *, source_url: str = "",
                  retrieved_at: str | None = None) -> SdmxParseResult:
    """
    解析 SDMX-ML（2.1 GenericData / 2.1·3.0 StructureSpecific）。

    两种承载方式都在真实网关里出现，必须都支持：
      * Generic：维度在 `<generic:SeriesKey><generic:Value id=.. value=..>`，
        观测在 `<generic:ObsDimension value=..>` + `<generic:ObsValue value=..>`；
      * StructureSpecific（含 3.0）：维度/观测值直接是元素属性
        （`<Series FREQ="A"><Obs TIME_PERIOD="2019" OBS_VALUE="12.3">`）。
    """
    try:
        from lxml import etree
    except Exception as exc:  # noqa: BLE001
        return SdmxParseResult(False, "sdmx_ml", reason_code=RC_PARSE,
                               error="lxml 不可用：%s" % exc)
    try:
        root = etree.fromstring(data, parser=etree.XMLParser(recover=True, huge_tree=False))
    except Exception as exc:  # noqa: BLE001
        return SdmxParseResult(False, "sdmx_ml", reason_code=RC_PARSE,
                               error="XML 解析失败：%s: %s" % (type(exc).__name__,
                                                              str(exc)[:200]))
    if root is None:
        return SdmxParseResult(False, "sdmx_ml", reason_code=RC_PARSE, error="XML 根元素为空")

    root_name = _localname(root.tag).lower()
    if root_name in ("error", "message"):
        text = " ".join("".join(root.itertext()).split())[:300]
        code = RC_NO_DATA if re.search(r"(no\s*results|no\s*data|nothing|empty)", text, re.I) \
            else RC_PARSE
        return SdmxParseResult(False, "sdmx_ml", reason_code=code,
                               error="SDMX 服务端错误响应：%s" % (text or root_name))

    prepared = None
    structure_name = None
    for el in root.iter():
        name = _localname(el.tag)
        if name in ("Prepared", "Extracted") and prepared is None:
            prepared = (el.text or "").strip() or None
        if name == "Structure" and structure_name is None:
            structure_name = el.get("structureID") or el.get("id") or None
    if prepared is None:
        for el in root.iter():
            if _localname(el.tag) == "DataSet":
                prepared = el.get("validFromDate") or el.get("publicationYear")
                break

    points: list[DataPoint] = []
    dims_seen: set[str] = set()
    obs_attr_seen: set[str] = set()
    series_count = 0
    for series in [e for e in root.iter() if _localname(e.tag) == "Series"]:
        series_count += 1
        series_key: dict[str, str] = {}
        s_attrs: dict[str, str] = {}
        generic = False
        for child in series:
            cname = _localname(child.tag)
            if cname == "SeriesKey":
                generic = True
                for v in child:
                    if _localname(v.tag) == "Value" and v.get("id"):
                        series_key[str(v.get("id"))] = str(v.get("value") or "")
            elif cname == "Attributes":
                for v in child:
                    if _localname(v.tag) == "Value" and v.get("id"):
                        s_attrs[str(v.get("id"))] = str(v.get("value") or "")
        if not generic:
            # StructureSpecific：所有非子元素属性都当维度/属性
            for k, v in _attrs_local(series).items():
                if k.upper() in UNIT_ATTR_IDS or k.upper() in STATUS_ATTR_IDS:
                    s_attrs[k.upper()] = v
                else:
                    series_key[k.upper()] = v
        dims_seen |= set(series_key)
        unit = _unit_from_attrs(s_attrs)
        indicator = _ml_indicator(series_key, s_attrs) or structure_name
        geo = _ml_geo(series_key, s_attrs)

        for obs in [c for c in series if _localname(c.tag) == "Obs"]:
            period = None
            raw_value = None
            o_attrs: dict[str, str] = {}
            obs_unit: str | None = None
            for child in obs:
                cname = _localname(child.tag)
                if cname == "ObsDimension":
                    period = child.get("value")
                elif cname == "ObsValue":
                    raw_value = child.get("value")
                elif cname == "Attributes":
                    for v in child:
                        if _localname(v.tag) == "Value" and v.get("id"):
                            o_attrs[str(v.get("id"))] = str(v.get("value") or "")
            if not period or raw_value is None:
                attrs = _attrs_local(obs)
                if attrs:
                    obs_attr_seen |= set(attrs)
                    period = period or attrs.get("TIME_PERIOD") or attrs.get("TIME")
                    if raw_value is None:
                        raw_value = (attrs.get("OBS_VALUE") or attrs.get("VALUE")
                                     or attrs.get("OBSERVATION_VALUE"))
                    # StructureSpecific 会把单位/状态直接挂在观测上（不是 series 上）
                    if any(k.upper() in UNIT_ATTR_IDS for k in attrs):
                        obs_unit = _unit_from_attrs({k.upper(): v for k, v in attrs.items()})
                    for k, v in attrs.items():
                        if k.upper() in STATUS_ATTR_IDS or k.upper().startswith("OBS_"):
                            o_attrs.setdefault(k.upper(), v)
            value, missing = _to_float(raw_value)
            status = _status_from_attrs({**o_attrs, **s_attrs})
            points.append(DataPoint(
                indicator=indicator, geo=geo, period=period, value=value,
                unit=obs_unit or unit, status=status,
                revision_flag=bool(status and status.upper() in NON_FINAL_STATUS),
                published_at=_iso_or_none(prepared), source_url=source_url,
                retrieved_at=retrieved_at, series_key=series_key, missing_reason=missing,
                extras={"series_attributes": s_attrs, "observation_attributes": o_attrs}))

    return _finish(points, "sdmx_ml", prepared, source_url, retrieved_at,
                   structure={"series_dims": sorted(dims_seen),
                              "observation_attr_keys": sorted(obs_attr_seen)[:12],
                              "time_dim": "TIME_PERIOD",
                              "structure_id": structure_name,
                              "series_count": series_count},
                   empty_series=series_count)


def _ml_indicator(series_key: dict, s_attrs: dict) -> str | None:
    for key in INDICATOR_DIM_IDS:
        if series_key.get(key):
            return str(series_key[key])
    for key in ("TITLE", "TITLE_COMPL", "SERIES_NAME"):
        if s_attrs.get(key):
            return str(s_attrs[key])
    return None


def _ml_geo(series_key: dict, s_attrs: dict) -> str | None:
    for key in GEO_DIM_IDS:
        if series_key.get(key):
            return str(series_key[key])
    for key in ("GEO", "REF_AREA"):
        if s_attrs.get(key):
            return str(s_attrs[key])
    return None


# ================================================================ JSON-stat 2.0
def parse_jsonstat(text: str, *, source_url: str = "",
                   retrieved_at: str | None = None) -> SdmxParseResult:
    """
    解析 JSON-stat 2.0（Eurostat `format=JSON` 的返回形态）。

    这是"统计数据集"的另一种标准封装：`id/size` 定义维度顺序与基数，`value` 用扁平下标索引，
    `dimension.<id>.category.index` 给出代码→下标。单位/状态都以维度或 `status` 对象出现。
    """
    try:
        doc = json.loads(text)
    except Exception as exc:  # noqa: BLE001
        return SdmxParseResult(False, "jsonstat", reason_code=RC_PARSE,
                               error="JSON 解析失败：%s: %s" % (type(exc).__name__,
                                                               str(exc)[:200]))
    if not isinstance(doc, dict) or "dimension" not in doc:
        return SdmxParseResult(False, "jsonstat", reason_code=RC_PARSE,
                               error="不是 JSON-stat dataset（缺 dimension）")
    ids = [str(x) for x in (doc.get("id") or [])]
    size = [int(x) for x in (doc.get("size") or [])]
    dims = doc.get("dimension") or {}
    if not ids or not size:
        return SdmxParseResult(False, "jsonstat", reason_code=RC_UNKNOWN_DIM,
                               error="JSON-stat 缺 id/size，无法还原维度顺序")
    time_pos = next((i for i, d in enumerate(ids) if d.lower() in
                     {x.lower() for x in PERIOD_DIM_IDS} or d.lower() == "time"), None)
    if time_pos is None:
        return SdmxParseResult(False, "jsonstat", reason_code=RC_UNKNOWN_DIM,
                               error="JSON-stat 缺时间维（id=%s）" % ",".join(ids),
                               structure={"dims": ids})
    geo_pos = next((i for i, d in enumerate(ids)
                    if d.upper() in GEO_DIM_IDS), None)
    unit_pos = next((i for i, d in enumerate(ids) if d.lower() in
                     {"unit", "unit_measure", "currency"}), None)
    ind_pos = next((i for i, d in enumerate(ids)
                    if d.upper() in INDICATOR_DIM_IDS), None)
    codes = [_codes_for(dims.get(d) or {}) for d in ids]
    labels = [_labels_for(dims.get(d) or {}) for d in ids]
    values = doc.get("value") or {}
    if isinstance(values, list):
        values = {str(i): v for i, v in enumerate(values)}
    statuses = doc.get("status") or {}
    updated = doc.get("updated")
    dataset_label = doc.get("label") or doc.get("source")

    points: list[DataPoint] = []
    for flat_idx, raw_value in values.items():
        try:
            idx = int(flat_idx)
        except (TypeError, ValueError):
            continue
        coord = _unflatten(idx, size)
        if coord is None:
            continue
        series_key = {ids[i]: (codes[i].get(coord[i]) or str(coord[i]))
                      for i in range(len(ids)) if i < len(coord)}
        period = series_key.get(ids[time_pos]) if time_pos < len(ids) else None
        value, missing = _to_float(raw_value)
        status = statuses.get(flat_idx) if isinstance(statuses, dict) else None
        status = str(status) if status not in (None, "") else None
        unit = None
        if unit_pos is not None:
            unit = labels[unit_pos].get(coord[unit_pos]) or series_key.get(ids[unit_pos])
        indicator = dataset_label
        if ind_pos is not None and ind_pos < len(labels):
            ind_code = coord[ind_pos]
            indicator = labels[ind_pos].get(ind_code) or series_key.get(ids[ind_pos]) \
                or dataset_label
        geo = None
        if geo_pos is not None:
            geo = labels[geo_pos].get(coord[geo_pos]) or series_key.get(ids[geo_pos])
        points.append(DataPoint(
            indicator=indicator, geo=geo, period=period, value=value, unit=unit,
            status=status,
            revision_flag=bool(status and status.upper() in NON_FINAL_STATUS),
            published_at=_iso_or_none(updated), source_url=source_url,
            retrieved_at=retrieved_at, series_key=series_key, missing_reason=missing,
            extras={"flat_index": idx, "source": doc.get("source"),
                    "status_raw": status}))

    return _finish(points, "jsonstat", updated, source_url, retrieved_at,
                   structure={"dims": ids, "size": size, "time_dim": ids[time_pos],
                              "indicator_dim": ids[ind_pos] if ind_pos is not None else None,
                              "geo_dim": ids[geo_pos] if geo_pos is not None else None,
                              "unit_dim": ids[unit_pos] if unit_pos is not None else None,
                              "label": dataset_label, "source": doc.get("source")},
                   empty_series=0 if points else 1)


def _codes_for(dim: dict) -> dict[int, str]:
    cat = dim.get("category") or {}
    index = cat.get("index") or {}
    if isinstance(index, list):
        return {i: str(code) for i, code in enumerate(index)}
    out: dict[int, str] = {}
    for code, pos in index.items():
        try:
            out[int(pos)] = str(code)
        except (TypeError, ValueError):
            continue
    return out


def _labels_for(dim: dict) -> dict[int, str]:
    cat = dim.get("category") or {}
    label = cat.get("label") or {}
    codes = _codes_for(dim)
    out: dict[int, str] = {}
    for pos, code in codes.items():
        val = label.get(code) if isinstance(label, dict) else None
        out[pos] = str(val or code)
    return out


def _unflatten(flat: int, size: list[int]) -> list[int] | None:
    if not size:
        return None
    total = 1
    for s in size:
        total *= max(1, s)
    if flat < 0 or flat >= total:
        return None
    coord = [0] * len(size)
    rest = flat
    for i in range(len(size) - 1, -1, -1):
        dim = max(1, size[i])
        coord[i] = rest % dim
        rest //= dim
    return coord


# ================================================================ 统一入口
def parse_sdmx_payload(data: bytes, *, content_type: str = "", text: str | None = None,
                       source_url: str = "", retrieved_at: str | None = None,
                       config: dict | None = None) -> SdmxParseResult:
    """
    字节 → `SdmxParseResult`。识别不了统计形态时返回 `ok=False` + `SDMX_PARSE_ERROR`
    （调用方据此决定降级到 `json` / `html_detail`，绝不把这段字节喂给正文提取器）。
    """
    cfg = config or {}
    fmt = looks_like_sdmx(text or data.decode("utf-8", "replace")[:200000],
                          content_type=content_type)
    if fmt is None:
        return SdmxParseResult(False, "unknown", reason_code=RC_PARSE,
                               error="响应不是 SDMX-JSON / SDMX-ML / JSON-stat 形态")
    if fmt == "sdmx_ml":
        res = parse_sdmx_ml(data, source_url=source_url, retrieved_at=retrieved_at)
    elif fmt == "jsonstat":
        res = parse_jsonstat(text or data.decode("utf-8", "replace"),
                             source_url=source_url, retrieved_at=retrieved_at)
    else:
        res = parse_sdmx_json(text or data.decode("utf-8", "replace"),
                             source_url=source_url, retrieved_at=retrieved_at)
    declared = cfg.get("dims") or {}
    missing = [k for k, v in declared.items()
               if v and v not in (res.structure.get("series_dims") or [])
               and v not in (res.structure.get("dims") or [])]
    if missing and res.ok:
        return SdmxParseResult(False, fmt, points=res.points, structure=res.structure,
                               reason_code=RC_UNKNOWN_DIM,
                               error="声明映射里的维度在响应结构中不存在：%s" % ", ".join(missing),
                               published_at=res.published_at)
    return res


# ================================================================ 适配器
class SdmxAdapter(Adapter):
    """
    统计源适配器：SDMX/JSON-stat → 数据点记录。

    配置项（都可选，默认按标准代码表自动识别）：
      {"dims": {"indicator": "NA_ITEM", "geo": "GEO", "period": "TIME_PERIOD"},
       "max_points": 200, "require_unit": false}
    `require_unit=true` 时，单位缺失的数据点不判 `sample_parsed`（统计口径无单位等于不可用）。
    """
    kind = "sdmx"
    adapter_name = "sdmx_stats"
    degradation_path = "sdmx_to_json"
    uses_html_extractor = False        # 硬性声明：SDMX 响应绝不进正文提取瀑布
    default_config = {"dims": {}, "max_points": 200, "require_unit": False}

    def validate_config(self, config: dict) -> list[str]:
        cfg = config or {}
        dims = cfg.get("dims")
        if dims is not None and not isinstance(dims, dict):
            return ["dims 必须是 {role: 维度ID} 的对象"]
        return []

    def probe(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    def collect(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    # ------------------------------------------------------------------ 内部
    def _run(self, ctx: AdapterContext) -> AdapterResult:
        out, early = fetch_once(ctx, accept=SDMX_ACCEPT, etag=ctx.etag,
                                last_modified=ctx.last_modified)
        if early is not None:
            return early
        if out.not_modified:
            return not_modified_result(ctx, out)

        det = detect_encoding_or_text(out.content, out.content_type)
        text = out.content.decode(det.encoding or "utf-8", "replace")
        parsed = parse_sdmx_payload(out.content, content_type=out.content_type, text=text,
                                   source_url=out.final_url or ctx.endpoint_url,
                                   retrieved_at=_now_iso(ctx.now),
                                   config=self._cfg(ctx))
        return result_for_parsed(parsed, ctx=ctx, out=out, det=det, cfg=self._cfg(ctx))

    def _cfg(self, ctx: AdapterContext) -> dict:
        cfg = dict(self.default_config)
        cfg.update({k: v for k, v in (ctx.config or {}).items() if v is not None})
        return cfg


def result_for_parsed(parsed: "SdmxParseResult", *, ctx: AdapterContext, out,
                      det, cfg: dict) -> AdapterResult:
    """
    「已取回的字节 + 解析结果」→ `AdapterResult`。

    单独抽出来是为了让 `json_generic` 在**已经取到**一份 SDMX/JSON-stat 响应时直接复用，
    不重复发请求（也避免"同一个 URL 被两种适配器各打一次"的对外压力）。
    """
    res = AdapterResult(ok=False, items=[], http_status=out.status, etag=out.etag,
                        last_modified=out.last_modified, requests_used=ctx.budget.used,
                        elapsed_ms=out.total_ms, bytes_received=out.bytes_received,
                        observed_format=det.fmt, final_url=out.final_url,
                        content_type=out.content_type, encoding=det.encoding,
                        truncated=out.truncated,
                        levels={"sample_obtained": False, "sample_parsed": False},
                        raw={"detect": det.as_dict(), "extractor": "sdmx_native",
                             "html_extractor_used": False,
                             "sdmx": {"format": parsed.fmt, "structure": parsed.structure,
                                      "published_at": parsed.published_at,
                                      "points": len(parsed.points),
                                      "reason_code": parsed.reason_code,
                                      "error": parsed.error,
                                      "source_url": out.final_url or ctx.endpoint_url}})
    if parsed.notes:
        res.raw["sdmx"]["notes"] = parsed.notes

    if not parsed.ok:
        res.error_type = ErrorType.PARSE.value
        res.reason_code = parsed.reason_code or RC_PARSE
        res.error_message = parsed.error or "统计响应解析失败"
        res.note = res.error_message
        res.add_issue("SDMX_PARSE", severity="error", field_="endpoint",
                      message=(res.error_message or "")[:400])
        res.raw["degrade_to"] = "json"          # 声明降级方向（SDMX → JSON → HTML）
        return res

    max_points = max(1, int(cfg.get("max_points") or ctx.max_items or 200))
    points = parsed.points[:max_points]
    require_unit = bool(cfg.get("require_unit"))
    items: list[CollectedItem] = []
    for p in points:
        items.append(CollectedItem(
            url="%s#obs=%s" % (p.source_url or ctx.endpoint_url, p.key()),
            title=p.title()[:400],
            summary=p.summary()[:1500],
            content_html="",
            published_at=_parse_iso(p.published_at),
            guid=p.key()[:300],
            language=None,
            tags=[t for t in (p.indicator, p.geo, p.period) if t][:6],
            content_type_hint="数据统计",
            raw=p.as_record(),
        ))
    res.items = items
    res.sample_count = len(points)
    with_value = sum(1 for p in points if p.value is not None)
    with_period = sum(1 for p in points if p.period)
    with_unit = sum(1 for p in points if p.unit)
    with_status = sum(1 for p in points if p.status)
    res.levels["sample_obtained"] = len(points) >= 1
    res.levels["sample_parsed"] = bool(with_value >= 1 and with_period >= 1
                                       and (with_unit >= 1 or not require_unit))
    res.ok = res.levels["sample_parsed"]
    res.date_available = bool(parsed.published_at)
    res.date_source = "sdmx_header_prepared" if parsed.published_at else None
    res.text_chars = sum(len(i.title) + len(i.summary) for i in items)
    res.raw["coverage"] = {"points": len(points), "with_value": with_value,
                           "with_period": with_period, "with_unit": with_unit,
                           "with_status": with_status,
                           "revision_flagged": sum(1 for p in points if p.revision_flag)}
    res.raw["units"] = sorted({p.unit for p in points if p.unit})[:12]
    res.raw["statuses"] = sorted({p.status for p in points if p.status})[:12]
    res.note = ("%s · %d 个数据点（单位=%s，状态=%s）"
                % (parsed.fmt, len(points),
                   ",".join(res.raw["units"]) or "-",
                   ",".join(res.raw["statuses"]) or "-"))
    if not res.ok:
        res.error_type = ErrorType.PARSE.value
        res.reason_code = RC_NO_DATA
        res.error_message = "数据点全部缺值或缺单位（require_unit=%s）" % require_unit
        res.add_issue("SDMX_PARSE", severity="warning", field_="values",
                      message=res.error_message)
    return res


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


ADAPTER = SdmxAdapter()
