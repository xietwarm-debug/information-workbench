"""
r2_schema.py —— 第二轮 107 条记录的**统一 schema**与 discovery_method 契约（R2-02 的核心）。

为什么需要这一层，而不是直接用 `docs/v0.6/.../06_SOURCE_REGISTRY_SCHEMA.json`：

* 那份 schema 描述的是**我方注册中心**记录（`src_<b32[16]>`、`organization_name`、
  `endpoint_kind` 等 34 个治理字段），而第二轮交付物是**上游 provider 记录**
  （51 个原始键，含 `score_breakdown`、`domain` 中文大类、`publisher_id` 等）。
  v0.6.1 第一轮已经踩过这个坑：当时是"我方 schema 为唯一目标枚举、上游 18 个字段
  无损落 provider_payload"。第二轮沿用同一口径，但**新增了一份 provider 侧 schema**，
  让 107 条记录第一次可以"逐条通过机器校验"，而不是靠脚本人肉 eyeball。

* `09_IMPLEMENTATION_HANDOFF.md` §2 声明 `discovery_method` 只允许 7 个值
  （A_CITATION_CHAIN / B_SUPPLY_CHAIN / C_INSTITUTIONAL_NETWORK / D_EVENT_BACKTRACK /
  E_MULTILINGUAL / F_INTERFACE_DISCOVERY / G_REVERSE_VERIFICATION），但交付数据里
  52 条用了另外 3 个自造值。这里的别名表是**唯一**的规范化入口，且三条硬规则：
    1. 只映射"拼写/命名不一致"，不做语义改写；
    2. 原值必须同时留在 `discovery_method_raw`，可逐字回滚；
    3. 未收录的值 → 抛 `DiscoveryMethodError`，**绝不**静默丢弃或兜底成某个默认值
       （静默兜底会让"发现路径"这一统计维度整体失真，而这正是审计要查的东西）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
R2 = HERE.parent
SCHEMA_PATH = R2 / "data" / "06_SOURCE_REGISTRY_SCHEMA_V062.json"

# ---------------------------------------------------------------- 字段集合
#: 第一轮 44 字段（契约基线，顺序即 02_SOURCE_REGISTRY.json 的键序）
ROUND1_FIELDS = [
    "source_id", "publisher_id", "organization_id", "source_group_id", "parent_source_id",
    "name", "original_name", "publisher_name", "country", "region", "languages", "domain",
    "subdomains", "source_type", "content_types", "official_website", "publication_url",
    "description", "collection_methods", "collection_endpoints", "api_documentation_url",
    "authentication", "access_cost", "rate_limit", "publication_schedule",
    "recommended_poll_interval_minutes", "fulltext_available", "historical_data_available",
    "license", "usage_restrictions", "quality_score", "score_breakdown", "quality_tier",
    "verification_status", "verification_date", "verification_evidence_urls",
    "weak_signal_value", "business_opportunity_value", "known_biases", "limitations",
    "independent_crosscheck_sources", "recommended_usage", "default_enabled", "notes",
]
#: 第二轮新增 7 字段（09_IMPLEMENTATION_HANDOFF §2）
ROUND2_EXT_FIELDS = [
    "discovery_batch", "discovery_method", "original_reference_url", "knowledge_value",
    "identity_confidence", "grouping_evidence_urls", "previous_source_id",
]
#: R2-02 追加的保真字段：provider 原值（规范化前的 discovery_method）
R2_RAW_FIELD = "discovery_method_raw"

R2_FIELDS = ROUND1_FIELDS + ROUND2_EXT_FIELDS + [R2_RAW_FIELD]

# ---------------------------------------------------------------- 枚举契约
CANONICAL_DISCOVERY = (
    "A_CITATION_CHAIN",
    "B_SUPPLY_CHAIN",
    "C_INSTITUTIONAL_NETWORK",
    "D_EVENT_BACKTRACK",
    "E_MULTILINGUAL",
    "F_INTERFACE_DISCOVERY",
    "G_REVERSE_VERIFICATION",
)

#: 别名表：键 = provider 实际写出的值，值 = 契约值。只允许这三条（审计认定 52 条全部命中所列三值）。
DISCOVERY_ALIASES = {
    "B_VALUE_CHAIN": "B_SUPPLY_CHAIN",
    "C_INSTITUTION_NETWORK": "C_INSTITUTIONAL_NETWORK",
    "D_EVENT_BACKTRACE": "D_EVENT_BACKTRACK",
}

#: 别名的判定依据（写进 mapping 表，供人工复核为什么这条能对）
DISCOVERY_ALIAS_RATIONALE = {
    "B_VALUE_CHAIN": "命名不一致：上游按'价值链(value chain)'自造 B 类名，契约同一条链路的正式名为 SUPPLY_CHAIN；语义等价，保留原值于 discovery_method_raw。",
    "C_INSTITUTION_NETWORK": "形态不一致：上游写 NETWORK（网络），契约写 INSTITUTIONAL_NETWORK（机构网络），词序被截断；指向同一发现路径。",
    "D_EVENT_BACKTRACE": "拼写不一致：上游 BACKTRACE（回溯）少一个 T，契约 BACKTRACK；不改变语义。",
}


class DiscoveryMethodError(ValueError):
    """未知 discovery_method：规范化的唯一失败方式（绝不静默兜底）。"""

    def __init__(self, value, source_id: str | None = None):
        self.value = value
        self.source_id = source_id
        super().__init__("未知 discovery_method %r（source_id=%s）：既不在 7 个契约值内，"
                         "也不在别名表 %s 内。请补别名或退回上游修正，禁止静默丢弃。"
                         % (value, source_id, sorted(DISCOVERY_ALIASES)))


class Region2SchemaError(ValueError):
    """记录未通过统一 schema。"""

    def __init__(self, source_id: str | None, errors: list[tuple[str, str]]):
        self.source_id = source_id
        self.errors = errors
        super().__init__("记录 %s 未通过 v0.6.2 统一 schema：%s"
                         % (source_id, "; ".join("%s: %s" % e for e in errors[:6])))


def normalize_discovery_method(value, source_id: str | None = None) -> tuple[str, str, bool]:
    """
    返回 (规范化值, 原值, 是否发生映射)。

    * 契约值原样通过（映射标记 False）；
    * 别名表命中 → 契约值（映射标记 True）；
    * 其它 → `DiscoveryMethodError`（**不做默认值兜底**）。
    """
    raw = value
    if isinstance(value, str):
        v = value.strip()
    else:
        v = value
    if v in CANONICAL_DISCOVERY:
        return v, raw, False
    if isinstance(v, str) and v in DISCOVERY_ALIASES:
        return DISCOVERY_ALIASES[v], raw, True
    raise DiscoveryMethodError(raw, source_id)


# ---------------------------------------------------------------- JSON Schema 子集校验
def _type_ok(value, t: str) -> bool:
    if t == "object":
        return isinstance(value, dict)
    if t == "array":
        return isinstance(value, list)
    if t == "string":
        return isinstance(value, str)
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if t == "boolean":
        return isinstance(value, bool)
    if t == "null":
        return value is None
    return True


def _walk(value, schema: dict, path: str = "") -> list[tuple[str, str]]:
    if not isinstance(schema, dict):
        return []
    errs: list[tuple[str, str]] = []
    t = schema.get("type")
    if t is not None:
        types = t if isinstance(t, list) else [t]
        if not any(_type_ok(value, x) for x in types):
            return [(path or "<root>", "类型应为 %s，实为 %s" % (t, type(value).__name__))]
    if "const" in schema and value != schema["const"]:
        errs.append((path or "<root>", "应恒等于 %r，实为 %r" % (schema["const"], value)))
    if "enum" in schema and value not in schema["enum"]:
        errs.append((path or "<root>", "取值不在枚举内：%r" % (value,)))
    if isinstance(value, str):
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            errs.append((path or "<root>", "不匹配模式 %s" % schema["pattern"]))
        if "minLength" in schema and len(value) < schema["minLength"]:
            errs.append((path or "<root>", "长度小于 %d" % schema["minLength"]))
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errs.append((path or "<root>", "长度大于 %d" % schema["maxLength"]))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errs.append((path or "<root>", "小于最小值 %s" % schema["minimum"]))
        if "maximum" in schema and value > schema["maximum"]:
            errs.append((path or "<root>", "大于最大值 %s" % schema["maximum"]))
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errs.append((path or "<root>", "元素数小于 %d" % schema["minItems"]))
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errs.append((path or "<root>", "元素数大于 %d" % schema["maxItems"]))
        items = schema.get("items")
        if items:
            for i, v in enumerate(value):
                errs.extend(_walk(v, items, "%s[%d]" % (path, i)))
    if isinstance(value, dict):
        props = schema.get("properties") or {}
        for req in schema.get("required") or []:
            if req not in value:
                errs.append((path or "<root>", "缺少必填字段 %s" % req))
        if schema.get("additionalProperties") is False:
            for k in value:
                if k not in props:
                    errs.append((path or "<root>", "出现未声明字段 %s" % k))
        for k, sub in props.items():
            if k in value:
                errs.extend(_walk(value[k], sub, "%s.%s" % (path, k) if path else k))
    return errs


def validate_record(rec: dict) -> list[tuple[str, str]]:
    """按 v0.6.2 统一 schema 校验单条记录，返回 [(路径, 说明)]，空列表即通过。"""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return _walk(rec, schema["$defs"]["source"])


def validate_record_strict(rec: dict) -> None:
    errs = validate_record(rec)
    if errs:
        raise Region2SchemaError(rec.get("source_id"), errs)


def field_coverage(rec: dict) -> dict:
    """用于"规范化前后对比"：缺字段 / 多字段 / 类型漂移。"""
    keys = set(rec)
    return {
        "missing_round1": sorted(set(ROUND1_FIELDS) - keys),
        "missing_round2_ext": sorted(set(ROUND2_EXT_FIELDS) - keys),
        "extra": sorted(keys - set(R2_FIELDS)),
        "n_keys": len(keys),
    }
