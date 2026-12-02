"""Authoritative article-level evidence role contract (v0.6.4).

Separates:
  1. Publisher identity / independence (who owns the publication channel)
  2. Article evidence role (what kind of material this specific article is)
  3. Claim-level direct support (whether a specific quote/claim is directly
     established by this article rather than cited from an external source)

Hard rules:
  - Only explicit, traceable, auditable evidence can assert a non-UNKNOWN role.
  - Model-generated labels/judgements are candidate suggestions ONLY and can
    NEVER unilaterally elevate an article or claim to PRIMARY.
  - Manual review records always take precedence over automated channel rules.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

TAXONOMY_VERSION = "v0.6.4"

PRIMARY_ROLES = frozenset({"PRIMARY_RECORD", "PRIMARY_STATEMENT", "ORIGINAL_RESEARCH"})
PRIMARY = PRIMARY_ROLES  # Backward-compatible alias

ANALYSIS_ROLES = frozenset({"INDEPENDENT_ANALYSIS", "NEWS_REPORT"})
NON_PRIMARY_ROLES = frozenset({
    "INDEPENDENT_ANALYSIS",
    "NEWS_REPORT",
    "COMMUNITY_SIGNAL",
    "INDEX_OR_AGGREGATOR",
    "REPRINT_OR_MIRROR",
    "UNKNOWN",
})
ROLES = PRIMARY_ROLES | NON_PRIMARY_ROLES

ROLE_LABELS_ZH: dict[str, str] = {
    "PRIMARY_RECORD": "原始记录",
    "PRIMARY_STATEMENT": "主体声明",
    "ORIGINAL_RESEARCH": "原创研究",
    "INDEPENDENT_ANALYSIS": "专业分析",
    "NEWS_REPORT": "新闻报道",
    "COMMUNITY_SIGNAL": "社区信号",
    "INDEX_OR_AGGREGATOR": "索引或聚合",
    "REPRINT_OR_MIRROR": "转载或镜像",
    "UNKNOWN": "角色待核验",
}


# Controlled manual reviews (highest precedence, URL-verified)
MANUAL_REVIEWS: dict[int, dict[str, str]] = {
    200: {
        "url": "https://www.bankofcanada.ca/2026/09/bank-canada-unveils-new-vertical-20-bank-note/",
        "role": "PRIMARY_STATEMENT",
        "basis": "加拿大央行在自身站点发布新版钞票揭幕声明，仅支持央行作出该宣布。",
        "method": "snapshot-review-v064",
        "rule_id": "REVIEW_200",
    },
    235: {
        "url": "https://www.gov.uk/government/consultations/extending-rtfo-eligibility-to-new-development-fuels-and-seeking-evidence-on-low-carbon-fuels-policy",
        "role": "PRIMARY_RECORD",
        "basis": "英国政府的 RTFO 公开征询原件，正文写明正在征求意见；提案仍在征询。",
        "method": "snapshot-review-v064",
        "rule_id": "REVIEW_235",
    },
    247: {
        "url": "https://www.gov.uk/government/publications/road-investment-strategy-3-ris3-2026-to-2031",
        "role": "PRIMARY_STATEMENT",
        "basis": "英国政府发布自身公路投资战略和文件链接。网页可证明发布行为，详细承诺须查阅所链接的战略文件。",
        "method": "snapshot-review-v064",
        "rule_id": "REVIEW_247",
    },
    253: {
        "url": "https://www.gov.uk/government/publications/government-response-to-the-cmas-civil-engineering-market-study",
        "role": "PRIMARY_STATEMENT",
        "basis": "英国政府发布自身对 CMA 市场研究的回应；CMA 研究结果仍需追溯研究原件。",
        "method": "snapshot-review-v064",
        "rule_id": "REVIEW_253",
    },
    1295: {
        "url": "https://arxiv.org/abs/2611.33160",
        "role": "ORIGINAL_RESEARCH",
        "basis": "仓储条目 oai:arXiv.org:2611.33160v1 与摘要一致，作者在该文中提出 context scaling 模型。",
        "method": "manual-review-v064",
        "rule_id": "MANUAL_1295",
    },
    2759: {
        "url": "https://www.microsoft.com/en-us/research/blog/forgotten-or-just-hidden-stress-testing-how-ai-models-unlearn/",
        "role": "ORIGINAL_RESEARCH",
        "basis": "Authors describe their own model-unlearning experiments; applies to their research, not all cited claims.",
        "method": "manual-review-v064",
        "rule_id": "MANUAL_2759",
    },
    2760: {
        "url": "https://ourworldindata.org/egg-production-kills-more-animals-than-beef-pork-and-lamb-combined",
        "role": "INDEPENDENT_ANALYSIS",
        "basis": "Analysis estimates animal deaths using cited external data; not automatically the underlying statistical record.",
        "method": "manual-review-v064",
        "rule_id": "MANUAL_2760",
    },
    2762: {
        "url": "https://www.carbonbrief.org/qa-what-does-right-wing-victory-in-spain-mean-for-climate-and-energy",
        "role": "INDEPENDENT_ANALYSIS",
        "basis": "Policy reporting and analysis, including future projections; not a government regulation.",
        "method": "manual-review-v064",
        "rule_id": "MANUAL_2762",
    },
}

# A host alone does not describe an article. Each pattern names a document
# collection or a publication format; mixed blogs and academic portals abstain.
_URL_COLLECTIONS = (
    (r"(?:www\.)?legislation\.gov\.uk/(?:ukpga|uksi|ukdsi|asp|asc)/\d{4}/\d+", "PRIMARY_RECORD", "UK_STATUTE", "英国立法原件"),
    (r"(?:www\.)?federalregister\.gov/documents/\d{4}/\d{2}/\d{2}/", "PRIMARY_RECORD", "US_FEDREG", "美国联邦公报逐件文书"),
    (r"(?:www\.)?gov\.uk/(?:cma-cases|drug-safety-update)/[^/]+", "PRIMARY_RECORD", "UK_REGULATOR", "英国监管案件或药品安全公告"),
    (r"caselaw\.nationalarchives\.gov\.uk/[a-z]+/(?:[a-z]+/)?\d{4}/\d+", "PRIMARY_RECORD", "UK_JUDGMENT", "英国司法判决原件"),
    (r"(?:www\.)?ons\.gov\.uk/[a-z0-9/]+/bulletins/[^/]+/[^/]+", "PRIMARY_RECORD", "ONS_BULLETIN", "ONS 官方统计公报"),
    (r"(?:apps\.)?bea\.gov/newsreleases/", "PRIMARY_RECORD", "BEA_SERIES", "BEA 官方统计发布系列"),
    (r"(?:www\.)?bea\.gov/news/\d{4}/(?:gdp-|gross-domestic|personal-income|international-trade|us-international|activities-of|gross-domestic)", "PRIMARY_RECORD", "BEA_RELEASE", "BEA 官方统计序列发布"),
    (r"(?:www\.)?bankofengland\.co\.uk/financial-policy-committee-record/", "PRIMARY_RECORD", "BOE_MINUTES", "英格兰银行金融政策委员会记录"),
    (r"peps\.python\.org/pep-\d+/", "PRIMARY_RECORD", "PYTHON_PEP", "Python 标准提案原件"),
    (r"(?:www\.)?postgresql\.org/docs/[^/]+/release-[0-9-]+\.html", "PRIMARY_STATEMENT", "PG_RELEASE", "PostgreSQL 官方版本说明"),
    (r"(?:www\.)?federalreserve\.gov/newsevents/pressreleases/", "PRIMARY_STATEMENT", "FED_RELEASE", "美联储官方新闻稿"),
    (r"(?:www\.)?centralbank\.ae/en/news-and-publications/news-and-insights/press-release/", "PRIMARY_STATEMENT", "UAE_RELEASE", "阿联酋央行官方新闻稿"),
    (r"(?:www\.)?env\.go\.jp/press/press_", "PRIMARY_STATEMENT", "JP_RELEASE", "日本环境省官方新闻稿"),
    (r"(?:www\.)?worldsteel\.org/media/press-releases/", "PRIMARY_STATEMENT", "STEEL_RELEASE", "世界钢铁协会自身声明"),
    (r"(?:www\.)?carbonbrief\.org/(?:analysis-|qa-|factcheck-|explainer-)", "INDEPENDENT_ANALYSIS", "CB_ANALYSIS", "Carbon Brief 专题分析栏目"),
    (r"(?:www\.)?nature\.com/articles/d\d+", "NEWS_REPORT", "NATURE_NEWS", "Nature 编辑新闻栏目"),
    (r"(?:news\.mit\.edu/\d{4}/|news\.harvard\.edu/gazette/story/|(?:www\.)?jetro\.go\.jp/biznews/)", "NEWS_REPORT", "NEWS_DESK", "机构新闻栏目报道"),
    (r"discuss\.python\.org/t/", "COMMUNITY_SIGNAL", "PYTHON_FORUM", "Python 社区讨论串"),
)


def evaluate_article_role(*, article_id, original_url, pub_id, source_metadata,
                          discovery_method=None, content_kind=None, content_type=None,
                          publisher_role=None, registry_source_id=None):
    """Classify this publication from its review or document provenance."""
    meta = source_metadata if isinstance(source_metadata, dict) else {}
    url = original_url or ""
    def decision(role, rule, basis, method="verified-url-provenance-v064"):
        return {"role": role, "basis": basis, "evidence": url or f"article:{article_id}",
                "method": method, "rule_id": rule, "taxonomy_version": TAXONOMY_VERSION,
                "review_required": role == "UNKNOWN"}

    manual = MANUAL_REVIEWS.get(article_id)
    if manual and manual["url"] == url:
        return decision(manual["role"], manual["rule_id"], manual["basis"], manual["method"])
    record = meta.get("material_evidence_role")
    if (isinstance(record, dict) and record.get("method") == "manual-review-v064"
            and record.get("role") in ROLES and record.get("evidence") == url and url
            and isinstance(record.get("basis"), str) and record["basis"].strip()
            and not record.get("review_required")):
        return decision(record["role"], "MANUAL", record["basis"], record["method"])

    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("https", "http") or parsed.username or parsed.password or parsed.port not in (None, 80, 443):
            host = ""
    except ValueError:
        host = ""
    path = parsed.path if host else ""
    if host and not any(part in (".", "..") for part in path.split("/")):
        for pattern, role, rule, basis in _URL_COLLECTIONS:
            if re.match(pattern, host + path, re.IGNORECASE):
                return decision(role, rule, basis)
        doi = str(meta.get("doi") or "").strip().lower()
        if (host in ("www.biorxiv.org", "www.medrxiv.org") and doi.startswith("10.")
                and path.lower() == "/content/" + doi and meta.get("type") == "new results"
                and pub_id in ("P352daec983", "P28e3293678") and discovery_method != "EVENT_SEARCH"):
            return decision("ORIGINAL_RESEARCH", "RXIV_RESULTS", f"预印本元数据 new results 与原件 DOI {doi} 一致", "official-metadata-v064")
        if (host == "zenodo.org" and doi.startswith("10.5281/zenodo.")
                and path.rstrip("/") in ("/doi/" + doi, "/records/" + doi.split(".")[-1])
                and str(meta.get("resource_type")).lower() == "dataset"
                and pub_id in ("P053fcf3eae", "P1b3cc23a31") and discovery_method != "EVENT_SEARCH"):
            return decision("PRIMARY_RECORD", "ZENODO_DATASET", f"存缴数据集类型与仓储原件 DOI {doi} 一致", "official-metadata-v064")
    return decision("UNKNOWN", "DEFAULT_UNKNOWN", "缺少经复核的文章分类或与该原件匹配的受控文档类型。", "unverified-default-v064")


def classify_material(article):
    meta = getattr(article, "source_metadata", None)
    meta = meta if isinstance(meta, dict) else {}
    record = evaluate_article_role(article_id=getattr(article, "article_id", None),
                                   original_url=getattr(article, "original_url", None),
                                   pub_id=getattr(article, "pub_id", None), source_metadata=meta,
                                   discovery_method=getattr(article, "discovery_method", None))
    role = record["role"]
    return {**record, "is_primary": role in PRIMARY_ROLES, "is_analysis": role in ANALYSIS_ROLES,
            "is_unknown": role == "UNKNOWN", "candidate": meta.get("material_role_candidate")}


def reviewed_direct_claim(article, claim, quote):
    """A verbatim quote establishes text presence. A reviewed pair records entailment."""
    if not claim or not quote or not classify_material(article)["is_primary"]:
        return False
    metadata = getattr(article, "source_metadata", None) or {}
    body = getattr(article, "clean_content", None) or ""
    return quote in body and any(
        isinstance(record, dict) and record.get("method") == "manual-review-v064"
        and record.get("claim") == claim and record.get("quote") == quote
        and record.get("url") == article.original_url and bool(record.get("basis"))
        for record in metadata.get("reviewed_direct_claims") or []
    )


def has_reviewed_direct_claim(article, claim):
    records = (getattr(article, "source_metadata", None) or {}).get("reviewed_direct_claims") or []
    return any(isinstance(rec, dict) and reviewed_direct_claim(article, claim, rec.get("quote")) for rec in records)


def evaluate_research_primary_gate(article, judgement=None, *, quote_verified=False, quotes=None):
    j = judgement or {}
    mat = classify_material(article)
    confirmed = bool(quote_verified) and any(
        f.get("quote_verified") and reviewed_direct_claim(article, f.get("text"), f.get("quote"))
        for f in j.get("new_facts") or [] if isinstance(f, dict)
    )
    return {"article_material_role": mat["role"], "article_is_primary": mat["is_primary"],
            "claim_direct_primary": confirmed, "effective_is_primary_source": confirmed,
            "model_primary_candidate": bool(j.get("model_primary_candidate", j.get("is_primary_source"))),
            "model_source_type_candidate": j.get("source_type"), "review_required": not confirmed,
            "gate_reason": "主张与原文引文已有人工复核" if confirmed else "具体主张缺少经复核的直接支持依据"}


def record_model_role_candidate(
    existing_metadata: dict[str, Any] | None,
    *,
    suggested_primary: bool | None = None,
    suggested_source_type: str | None = None,
    suggested_role: str | None = None,
    source: str = "research_pipeline",
    reason: str | None = None,
) -> dict[str, Any]:
    """Persist a model's role/source_type output strictly as a pending review candidate.

    NEVER modifies `material_evidence_role`.
    """
    meta = dict(existing_metadata) if isinstance(existing_metadata, dict) else {}
    meta["material_role_candidate"] = {
        "suggested_primary": suggested_primary,
        "suggested_source_type": suggested_source_type,
        "suggested_role": suggested_role,
        "source": source,
        "reason": (reason or "")[:300] or None,
        "status": "PENDING_REVIEW",
    }
    return meta
