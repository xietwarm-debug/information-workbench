"""common.py —— API 公共部件：分页、统一错误、序列化助手"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import HTTPException


class ApiError(HTTPException):
    """统一错误结构：{"error": {"code": ..., "message": ..., "detail": ...}}"""

    def __init__(self, status_code: int, code: str, message: str, detail: Any = None):
        super().__init__(status_code=status_code, detail={"code": code, "message": message,
                                                          "detail": detail})
        self.code = code


@dataclass
class Page:
    items: list
    total: int
    page: int
    size: int

    def as_dict(self) -> dict:
        return {"items": self.items, "total": self.total, "page": self.page, "size": self.size, "page_size": self.size,
                "pages": (self.total + self.size - 1) // self.size if self.size else 0}


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt).isoformat()


def material_fields(a, lookup=None):
    from ..events.source_identity import independence_of_article
    from ..material_evidence import ROLE_LABELS_ZH, classify_material
    identity = independence_of_article(a, lookup=lookup)
    material = classify_material(a)
    meta = a.source_metadata if isinstance(a.source_metadata, dict) else {}
    grade = getattr(a, "content_grade", None) or meta.get("content_grade")
    from ..processing.readability import is_template_only
    body = (a.clean_content or "").strip()
    if is_template_only(body):
        grade, body = "METADATA", ""
    if grade not in {"FULLTEXT", "PARTIAL", "SUMMARY", "STRUCTURED", "METADATA", "MISSING"}:
        grade = None
    return {"content_grade": grade, "content_completeness": grade,
            "content_source": meta.get("content_source"), "content_len": len(body),
            "publisher_role": identity.publisher_role, "is_primary_material": material['is_primary'],
            "material_role": material['role'], "material_role_label": ROLE_LABELS_ZH[material["role"]], "material_role_basis": material['basis'],
            "material_role_evidence": material['evidence'],
            "material_role_method": material.get('method'),
            "material_role_review_required": bool(material.get('review_required')),
            "material_role_candidate": material.get('candidate'),
            "publisher_independent": bool(identity.independent and not identity.uncertain),
            "original_publisher": identity.organization_id if not identity.uncertain else None,
            "original_source_url": a.original_url, "registry_source_id": meta.get("registry_source_id")}


def article_card(a, an=None, pub=None, state=None) -> dict:
    return {
        **material_fields(a),
        "article_id": a.article_id,
        "title": a.original_title,
        "title_zh": a.title_zh,
        "summary": (an.summary_one_line if an is not None else None) or a.summary_zh or "",
        "publisher": getattr(pub, "name", None) if pub is not None else None,
        "pub_id": a.pub_id,
        "ch_id": a.ch_id,
        "domain": a.primary_domain,
        "secondary_domains": (a.secondary_domains or "").split(",") if a.secondary_domains else [],
        "tier": a.source_tier,
        "content_type": a.content_type,
        "language": a.original_language,
        "score": (an.importance_score if an is not None else None),
        "score_reason": (an.score_reason if an is not None else None),
        "confidence": (an.confidence if an is not None else None),
        "needs_verification": bool(an.needs_verification) if an is not None else False,
        "published_at": iso(a.published_at),
        "collected_at": iso(a.collected_at),
        "extraction_status": a.extraction_status,
        "processing_status": a.processing_status,
        "url": a.original_url,
        "duplicate_of": a.duplicate_of,
        "relation_group": a.relation_group,
        # ---- v0.2.1：价值体系 / 时间模型 / 领域判定 / 语言
        "value_tier": getattr(a, "value_tier", None),
        "content_kind": getattr(a, "content_kind", None),
        "time_state": getattr(a, "time_state", None),
        "time_state_reason": getattr(a, "time_state_reason", None),
        "global_importance": getattr(a, "global_importance", None),
        "domain_importance": getattr(a, "domain_importance", None),
        "completeness": getattr(a, "completeness", None),
        "rule_confidence": getattr(a, "rule_confidence", None),
        "publisher_domain": getattr(a, "publisher_domain", None),
        "channel_domain": getattr(a, "channel_domain", None),
        "domain_method": getattr(a, "domain_method", None),
        "domain_confidence": getattr(a, "domain_confidence", None),
        "topic_tags": (a.topic_tags or "").split(",") if getattr(a, "topic_tags", None) else [],
        "lang_method": getattr(a, "lang_method", None),
        "lang_confidence": getattr(a, "lang_confidence", None),
        "read": bool(getattr(state, "read", False)),
        "starred": bool(getattr(state, "starred", False)),
        "read_later": bool(getattr(state, "read_later", False)),
        "not_interested": bool(getattr(state, "not_interested", False)),
        "tags": (getattr(state, "tags", None) or []),
    }
