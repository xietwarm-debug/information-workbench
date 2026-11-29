"""v0.6.1 扩展：给 06 schema 增加"来源溯源"字段（Stage B 要求保留原始记录/提供方/原始ID）。"""
import json
from pathlib import Path

P = Path(r"E:\Work\search\information-workbench\docs\v0.6\source_engineering\06_SOURCE_REGISTRY_SCHEMA.json")
s = json.loads(P.read_text(encoding="utf-8"))
props = s["$defs"]["source"]["properties"]

props.setdefault("provenance", {
    "type": "object",
    "description": "数据溯源（v0.6.1 新增）：记录本条来自哪一方、原始记录 ID、字段级来源与核验状态。",
    "additionalProperties": True,
    "properties": {
        "provider": {"type": "string", "enum": ["self_built", "gemini", "merged"]},
        "provider_record_id": {"type": ["string", "null"]},
        "provider_checksum": {"type": ["string", "null"]},
        "field_groups": {"type": "object", "additionalProperties": True},
        "sources": {"type": "array", "items": {"type": "object", "additionalProperties": True}},
        "research_verification": {"type": ["string", "null"]},
        "research_verification_date": {"type": ["string", "null"]},
        "programmatic_verification": {"type": "object", "additionalProperties": True},
        "identity_conflicts": {"type": "array", "items": {"type": "object",
                                                         "additionalProperties": True}},
        "merge_reason": {"type": ["string", "null"]},
        "quality_basis": {"type": ["string", "null"]},
    },
})

props.setdefault("provider_group_hint", {
    "type": ["string", "null"],
    "description": "外部提供方给出的分组 ID。**仅作提示**，不得作为独立性合并依据（Gemini 的 source_group_id 语义是主题关联）。",
})
props.setdefault("provider_payload", {
    "type": ["object", "null"],
    "description": "外部提供方原始记录（逐字保留），用于可追溯与回溯重建。",
    "additionalProperties": True,
})
props.setdefault("provider_identity", {
    "type": ["object", "null"],
    "description": "外部提供方原始身份字段（publisher/organization/group），与本系统身份并列保存。",
    "additionalProperties": True,
})

s["$comment"] = ("v0.6.1 扩展：新增 provenance / provider_group_hint / provider_payload / "
                 "provider_identity 四个溯源字段；其余字段与 v0.6 完全一致，向后兼容。")
P.write_text(json.dumps(s, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("schema updated; props=", len(props))
