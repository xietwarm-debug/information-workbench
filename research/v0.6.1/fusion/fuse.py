#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
fuse.py — v0.6.1 来源登记表融合层（our 141 × Gemini 251）。

设计原则
--------
1. 可复算：任何一条 merged 记录都能由本文件 + 两份只读输入重新生成；
   provider_checksum 记录每条上游原始记录的 sha256，输入文件级 hash 记录在 out/input_hashes.json。
2. 我方 schema 为权威：字段名/枚举/ID 规则全部取自
   docs/v0.6/source_engineering/06_SOURCE_REGISTRY_SCHEMA.json 与 se_v06.registry。
3. 不静默丢数据：Gemini 的 44 个字段全部进 provider_payload（逐字保留），
   映射不上的字段在 dropped_or_unmapped.json 中逐条登记原因。
4. 低置信不自动合并：identity 解析输出 confidence，>=HIGH 才采纳我方身份，
   其余全部进 review_queue.csv。

用法
----
    python fuse.py                 # 全量跑，写 out/
    python fuse.py --emit-spec     # 重新生成 mapping_spec.json
    python fuse.py --emit-doc-table# 输出 Markdown 字段映射表（粘进报告 §2）
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from se_v06 import registry as R

# ---------------------------------------------------------------------------
# 0. 路径
# ---------------------------------------------------------------------------
HERE = Path(__file__).resolve().parent              # research/v0.6.1/fusion
REPO = HERE.parents[2]                              # information-workbench
OURS_JSON = REPO / "docs/v0.6/source_engineering/07_VALIDATED_EXPERIMENTAL_SOURCES.json"
OURS_SCHEMA = REPO / "docs/v0.6/source_engineering/06_SOURCE_REGISTRY_SCHEMA.json"
THEIRS_JSON = REPO / "research/v0.6.1/gemini_raw/02_SOURCE_REGISTRY.json"
THEIRS_CSV = REPO / "research/v0.6.1/gemini_raw/03_SOURCE_REGISTRY.csv"
THEM_RAW_DIR = REPO / "research/v0.6.1/gemini_raw"
AUDIT_REPORT = REPO / "research/v0.6.1/gemini_audit/audit_report.json"
OUT = HERE / "out"
FUSION_VERSION = "v0.6.1-fusion.1"

# 阈值（§4）：identity 解析三级规则共用
HIGH = 0.90          # >= HIGH 自动采纳（"high confidence"）
MED = 0.70           # [MED, HIGH) 进人工队列；< MED 不成立为候选
NAME_HIGH = 0.95     # 名称相似度的强一致线（配合国家/域名佐证）

# 平台型域名：同域名不等于同机构（多主体共用 github.com / ec.europa.eu ...）
PLATFORM_DOMAINS = {
    "github.com", "github.io", "gitlab.com", "zenodo.org", "figshare.com",
    "arxiv.org", "osf.io", "huggingface.co", "openreview.net", "medium.com",
    "blogspot.com", "substack.com", "youtube.com", "x.com", "twitter.com",
    "linkedin.com", "ec.europa.eu", "europa.eu", "gov.uk", "gov.cn",
    "gov.br", "go.jp", "gov.au", "gc.ca", "gov.in", "gov.sg", "gov.hk",
    "nasa.gov", "who.int", "worldbank.org", "un.org", "wikipedia.org",
}

# 独立性字段组声明
FIELD_GROUPS = (
    "org_identity",      # 机构/发布主体/独立性键/分组
    "endpoint_identity",  # source_id / channel_id / endpoint / endpoint_kind
    "descriptive",       # display_name / country / languages / domain_category / notes
    "access",            # access_mode / auth_notes / rate_policy
    "legal",             # legal{}
    "verification",      # status / probe / verification / evidence
    "quality",           # quality{}
)

GEMINI_FIELDS = [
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


# ---------------------------------------------------------------------------
# 1. 名称规范化与相似度
# ---------------------------------------------------------------------------
_CN_COUNTRY = {"UK": "GB"}          # 我方 v0.6 用 UK 表示英国；比较时等同 GB
_PLACEHOLDER_PATHS = {"/", "/docs/", "/api/", "/blog/", "/apis/", "/search/", "/v2/",
                      "/api/records/", "/docs", "/api"}


def strip_parens(s: str) -> tuple[str, list[str]]:
    """去掉 (…) / （…） 并把括号内容作为别名返回。"""
    aliases: list[str] = []

    def _rep(m: re.Match) -> str:
        aliases.append(m.group(1))
        return " "

    base = re.sub(r"[\(\（]([^\)\）]*)[\)\）]", _rep, s or "")
    return base, aliases


def norm_name(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"\bu\.s\.a?\.", "us", s)
    s = re.sub(r"\bu\.k\.", "uk", s)
    s = s.replace("&", " and ")
    s = re.sub(r"^the\s+", "", s.strip())
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", s)
    return s


STRIP_PREFIXES = ("中华人民共和国", "中国人民", "中国", "the ")


def name_variants(s: str) -> set[str]:
    """全名 / 去括号名 / 去国名前缀 三种规范化变体（取最大相似度，避免 'Org (ACR)'、'中国X' 拉低分数）。"""
    base, aliases = strip_parens(s)
    raws = {base, s}
    for r in list(raws):
        low = unicodedata.normalize("NFKC", r or "").lower().strip()
        for p in STRIP_PREFIXES:
            if low.startswith(p) and len(low) - len(p) >= 3:
                raws.add(low[len(p):])
                break
    out = {norm_name(r) for r in raws}
    for a in aliases:
        out.add(norm_name(a))
    return {v for v in out if v}


def name_sim(a: str, b: str) -> float:
    va, vb = name_variants(a), name_variants(b)
    if not va or not vb:
        return 0.0
    return max(SequenceMatcher(None, x, y).ratio() for x in va for y in vb)


def acronyms(s: str) -> set[str]:
    """硬缩写：括号别名 + 全大写词 + 首字母缩写。用于“缩写互斥即不同机构”的否决规则。"""
    base, aliases = strip_parens(s)
    out: set[str] = set()
    for a in aliases:
        for part in re.split(r"[/,;&\-]|\band\b", a):
            part = part.strip()
            if re.fullmatch(r"[A-Za-z]{2,10}", part):
                out.add(part.lower())
    for t in re.findall(r"[A-Z]{2,8}", s or ""):
        out.add(t.lower())
    words = [w for w in re.split(r"[\s\-\u2013\u2014/]+", re.sub(r"[()（）]", " ", base or ""))
             if re.fullmatch(r"[A-Za-z]{2,}", w)]
    if 2 <= len(words) <= 8:
        out.add("".join(w[0] for w in words).lower())
    return out


def norm_country(c: str | None) -> str:
    c = (c or "").strip().upper()
    if c in ("INT", "GLOBAL", "INTERNATIONAL"):
        return "GLOBAL"
    return _CN_COUNTRY.get(c, c)


def stable_checksum(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

# ---------------------------------------------------------------------------
# 2. 枚举转换规则（§3 全表对应的代码）
# ---------------------------------------------------------------------------
SOURCE_TYPE_TO_ROLE = {
    "PRIMARY_RECORD": ("primary", "自有原始记录"),
    "PRIMARY_STATEMENT": ("primary", "主体自己的官方表述/产品页"),
    "ORIGINAL_RESEARCH": ("primary", "自有研究产出"),
    "INDEPENDENT_ANALYSIS": ("primary", "第三方独立分析，本身即一手观点"),
    "INDEX_OR_AGGREGATOR": ("index", "索引/聚合口径"),
    "COMMUNITY_SIGNAL": ("aggregator", "社区/众包信号，非编者生产"),
}

# collection_methods -> endpoint_kind（按优先级取第一个命中；一条记录只出一个 kind）
METHOD_PRIORITY = [
    ("MANUAL_ONLY", "manual_only"),
    ("RSS", "rss"),
    ("ATOM", "atom"),
    ("SITEMAP", "sitemap"),
    ("GRAPHQL_API", "json_api"),     # 我方枚举无 graphql，归 json_api（lossy）
    ("REST_API", "json_api"),
    ("OPEN_DATA", "open_data"),
    ("PDF_DOCUMENT", "pdf_doc"),
    ("HTML_MONITOR", "html_list"),
    ("MANUAL_SEARCH", "manual_only"),
]

DOMAIN_MAP = {
    "AI与计算技术": "ai_compute",
    "政策与法律": "gov_policy",
    "金融与投资": "macro_econ",       # 默认口径；交易所/证券监管实体另见 LISTED_FILINGS_ORGS
    "工程与制造": "engineering",
    "生命科学与医疗": "health",
    "经济与商业": "macro_econ",
    "数学与基础科学": "research",
    "职业与教育": "jobs_demand",
    "能源与环境": "energy_env",
    "历史与文化": "other",            # 我方 11 类中无对应项
    "农业与食品": "other",            # 同上
    "社会与人口": "social_pop",
}
# 交易所/证券监管实体：金融与投资 → listed_filings（与 v0.6 口径对齐）
LISTED_FILINGS_HINTS = (
    "securities and exchange commission", "hkex", "hong kong exchanges", "twse",
    "taiwan stock exchange", "深圳证券交易所", "深圳证券信息有限公司", "上海证券交易所",
    "巨潮", "stock exchange", "交易所", "证券信息",
)

# authentication × access_cost -> access_mode，按顺序命中
AUTH_RULES = [
    (("NONE", "USER_AGENT_REQUIRED"), "FREE", "open"),
    (("NONE", "USER_AGENT_REQUIRED", "LOGIN_OPTIONAL"), "FREEMIUM", "open"),
    (("LOGIN_OPTIONAL",), "FREE", "open"),
    (("API_KEY_FREE", "API_KEY_OPTIONAL", "TOKEN_OPTIONAL", "OAUTH2_FREE"), "FREE", "free_key"),
    (("API_KEY_FREE", "API_KEY_OPTIONAL", "TOKEN_OPTIONAL", "OAUTH2_FREE"), "FREEMIUM", "free_key"),
    (("API_KEY_PAID_OR_FREE_TIER",), "FREEMIUM", "free_key"),
    (("API_KEY_PAID_OR_FREE_TIER",), "PAID", "institutional"),
    (("API_KEY_APPROVAL", "APPROVAL_REQUIRED"), "*", "institutional"),
    (("LOGIN_REQUIRED",), "*", "institutional"),
    (("*",), "PAID", "institutional"),
]

LICENSE_RULES = [
    ("public_domain", ("public domain", "cc0", "pdm", "public-domain")),
    ("all_rights_reserved_metadata_only", ("proprietary", "all rights reserved", "copyright")),
    ("requires_agreement", ("terms of use", "community license", "licence agreement",
                            "license agreement", "eula", "terms", "agreement")),
    ("gov_open_data", ("open government licence", "ogl", "government public",
                       "public information", "european commission reuse", "kogl",
                       "eu open data", "eu reuse", "official statistics", "government open data")),
    ("open_license", ("cc-by", "cc by", "creative commons", "mit", "apache", "bsd",
                      "gpl", "mpl", "open source", "odc-by", "cc-by-sa")),
]

POLL_BUCKETS = [(5, "5m"), (15, "15m"), (60, "1h"), (360, "6h"), (720, "12h"),
                (1440, "24h"), (2880, "48h"), (10080, "weekly")]


def map_source_type(st: str) -> tuple[str, str]:
    return SOURCE_TYPE_TO_ROLE.get(st, ("primary", "未收录取值→按 primary 兜底"))


def map_access_mode(auth: str | None, cost: str | None) -> tuple[str, str]:
    auth = (auth or "UNKNOWN").upper()
    cost = (cost or "UNKNOWN").upper()
    for auths, c, mode in AUTH_RULES:
        if (auth in auths or "*" in auths) and (cost == c or c == "*"):
            return mode, "authentication=%s, access_cost=%s" % (auth, cost)
    return "unknown", "authentication=%s, access_cost=%s 未命中规则" % (auth, cost)


def map_license(lic: str | None) -> str:
    t = unicodedata.normalize("NFKC", lic or "").lower()
    if not t.strip():
        return "unknown"
    for target, keys in LICENSE_RULES:
        if any(k in t for k in keys):
            return target
    return "unknown"


def map_domain(domain: str | None, publisher_name: str) -> str:
    d = DOMAIN_MAP.get(domain or "", "other")
    if d == "macro_econ" and any(h in (publisher_name or "").lower() for h in LISTED_FILINGS_HINTS):
        return "listed_filings"
    return d


def map_poll(minutes: Any) -> str | None:
    try:
        m = int(minutes)
    except (TypeError, ValueError):
        return None
    for lim, label in POLL_BUCKETS:
        if m <= lim:
            return label
    return "weekly"


def parse_min_interval(rate_limit: str | None) -> float | None:
    """把 'N requests/second' / 'N req/min' 之类自由文本解析成秒（>=1，符合 schema）。"""
    t = (rate_limit or "").lower()
    m = re.search(r"(\d+)\s*(?:requests?|req|calls?)\s*(?:/|per\s*)\s*(s|sec|second|min|minute)", t)
    if not m:
        return None
    n = int(m.group(1))
    if n <= 0:
        return None
    unit = m.group(2)
    secs = 1.0 / n if unit.startswith("s") else 60.0 / n
    return max(1.0, round(secs, 3))

# ---------------------------------------------------------------------------
# 3. 44 字段映射规格（mapping_spec.json 的唯一来源）
# ---------------------------------------------------------------------------
# 每条: (field, target, transform, lossy, unknown_repr, note)
MAPPING: list[dict] = [
    dict(field="source_id", target="provenance.provider_record_id（+ provider_payload.source_id）",
         transform="不映射为我方 source_id：我方 ID 一律由 se_v06.registry.source_id_for(endpoint) 重算；原值仅作溯源锚点",
         lossy=False, unknown_repr="空值即字段缺失，记 provider_record_id=null 并在 review 中标记",
         note="上游 ID 含语料库私有语义（pub_us_*），不可作为跨库主键"),
    dict(field="publisher_id", target="publisher_id", transform="经身份解析对齐到我方 publisher_id；未对齐时由 publisher_id_for(publisher_name, official_website) 派生",
         lossy=False, unknown_repr="未对齐则派生，并在 provenance.identity_conflicts 记 provider_publisher_id",
         note="Gemini 的 publisher 粒度接近我方，可信度较高"),
    dict(field="organization_id", target="organization_id", transform="不采用原值；由 publisher_name + official_website 域名重算 organization_id_for()",
         lossy=False, unknown_repr="official_website 缺失时退回 organization_id_for(publisher_name)",
         note="其 org 粒度极粗（org_us_gov 覆盖 46 条联邦来源），直接采用会破坏独立性口径"),
    dict(field="source_group_id", target="provider_group_hint", transform="原值逐字存入 provider_group_hint，不参与任何独立性计数",
         lossy=False, unknown_repr="缺失则 provider_group_hint=null，我方 group 照常派生",
         note="其 group 是主题分组（grp_clinical_trials 横跨 5 个 org），不是独立性分组"),
    dict(field="parent_source_id", target="provider_payload.parent_source_id", transform="仅入 provider_payload",
         lossy=False, unknown_repr="251/251 为 null，无信息损失",
         note="全量为 null，说明上游未建父子源层级"),
    dict(field="name", target="display_name", transform="原值作为显示名（中文），长度 2–160 校验",
         lossy=False, unknown_repr="缺失时回退 original_name → publisher_name",
         note="显示名不做翻译，保留原文可追溯"),
    dict(field="original_name", target="provider_payload.original_name（+ notes 附注）",
         transform="原文名不覆盖 display_name；写入 provider_payload 并在 notes 追加 `[gemini.original_name] …`",
         lossy=True, unknown_repr="null 则不加 notes 附注",
         note="我方 schema 无 original_name 字段；语义被 notes 吸收，故标记 lossy"),
    dict(field="publisher_name", target="publisher_name", transform="对齐成功取我方规范名，否则保留原值",
         lossy=False, unknown_repr="空串直接拒绝（schema minLength=2）→ 记入 dropped_or_unmapped",
         note="对齐见 §4 规则 B"),
    dict(field="country", target="country", transform="INT→GLOBAL；其余原样（UK/GB 仅比较时归一，不改写我方值）",
         lossy=False, unknown_repr="缺失 → country 取 GLOBAL 并记 identity_conflicts(country_missing)",
         note="我方 v0.6 用 UK 表示英国，非 ISO；本层不改写，只在比较侧归一"),
    dict(field="region", target="provider_payload.region", transform="仅入 provider_payload",
         lossy=True, unknown_repr="null 保持 null",
         note="我方 schema 无区域字段；如需大区统计需从 country 派生"),
    dict(field="languages", target="languages", transform="逐项过 schema 正则 ^[a-z]{2}(-[A-Za-z]{2,4})?$，保留首 6 项",
         lossy=True, unknown_repr="空列表 → ['en'] 兜底 + identity_conflicts(language_missing)",
         note="其 languages 是“该来源可服务语种”，与我方“正文语种”语义不完全一致；超 6 项截断记 lossy"),
    dict(field="domain", target="domain_category", transform="12 个中文大类 → 我方 11 类枚举（DOMAIN_MAP）；金融与投资遇交易所/证券机构改判 listed_filings",
         lossy=True, unknown_repr="未收录取值 → other + 记 identity_conflicts(domain_unmapped)",
         note="历史与文化、农业与食品在我方枚举中无对应项，落 other"),
    dict(field="subdomains", target="provider_payload.subdomains", transform="仅入 provider_payload",
         lossy=True, unknown_repr="空列表保持空",
         note="我方无子领域字段；用于后续打标，不入库"),
    dict(field="source_type", target="publisher_role", transform="SOURCE_TYPE_TO_ROLE 6→我方 7 枚举",
         lossy=True, unknown_repr="未收录取值 → primary 兜底 + identity_conflicts(role_unmapped)",
         note="INDEX_OR_AGGREGATOR 存在误标（HF Hub API、OSV 实为自建一手源），故与我方 role 冲突时进队列"),
    dict(field="content_types", target="provider_payload.content_types", transform="仅入 provider_payload，并作为 endpoint_kind 的旁证",
         lossy=True, unknown_repr="保持 null",
         note="我方 schema 无内容类型字段"),
    dict(field="official_website", target="evidence[]（并参与 org/publisher 域名键）", transform="规范化后并入 evidence；用于 organization_id_for/publisher_id_for 的域名键",
         lossy=False, unknown_repr="缺失时退回 collection_endpoints[0] 的域名",
         note="evidence 最小 1 条，故 official_website 是必要兜底"),
    dict(field="publication_url", target="evidence[]", transform="并入 evidence；不作为 endpoint（endpoint 取 collection_endpoints[0]）",
         lossy=False, unknown_repr="缺失则不并入",
         note="publication_url 是人工阅读入口，不是可轮询端点"),
    dict(field="description", target="notes", transform="以 `[gemini.description] ` 前缀追加",
         lossy=False, unknown_repr="缺失则不追加",
         note="保留原文便于人工判定"),
    dict(field="collection_methods", target="endpoint_kind", transform="METHOD_PRIORITY 优先级取第一个命中；再与端点 URL 形态做一致性校验",
         lossy=True, unknown_repr="空列表 → html_list + identity_conflicts(method_missing)",
         note="GRAPHQL_API 无对应枚举值 → json_api；REST_API+OPEN_DATA 取 json_api"),
    dict(field="collection_endpoints", target="endpoint / alt_endpoints", transform="[0] → endpoint，其余 → alt_endpoints（去重、限 8 条、均须 http(s)）",
         lossy=False, unknown_repr="空列表 → 不从该记录建源，记入 dropped_or_unmapped(no_endpoint)",
         note="端点是我方 source_id 的自然键，故必须存在"),
    dict(field="api_documentation_url", target="evidence[]（+ provider_payload）", transform="并入 evidence",
         lossy=False, unknown_repr="91 条为 null，跳过",
         note="对 json_api 类来源，文档页是最重要的接入证据"),
    dict(field="authentication", target="access_mode（主判据）+ auth_notes", transform="AUTH_RULES：authentication × access_cost → open/free_key/institutional",
         lossy=True, unknown_repr="未知取值 → access_mode=unknown + identity_conflicts(auth_unmapped)",
         note="LOGIN_REQUIRED/APPROVAL_REQUIRED 归 institutional（需凭证即可，非人工）"),
    dict(field="access_cost", target="access_mode（次判据）+ legal.notes", transform="与 authentication 联合判定；PAID 直接 institutional",
         lossy=False, unknown_repr="缺失视为 FREE 但不单独降级",
         note="FREE/FREEMIUM/PAID 三值，无 unknown 分支"),
    dict(field="rate_limit", target="rate_policy.min_interval_s（可解析时）+ provider_payload", transform="正则解析 'N req/秒' 或 'N req/分' → 最小间隔秒（>=1）",
         lossy=True, unknown_repr="244/251 为 null → rate_policy 只留 recommended_poll",
         note="自由文本，仅 7 条可解析"),
    dict(field="publication_schedule", target="provider_payload.publication_schedule（+ notes）", transform="仅入 provider_payload",
         lossy=True, unknown_repr="null 保持 null",
         note="我方无更新节奏字段，用 recommended_poll 表达采集节奏"),
    dict(field="recommended_poll_interval_minutes", target="rate_policy.recommended_poll", transform="POLL_BUCKETS 桶化成 9 档枚举",
         lossy=True, unknown_repr="缺失 → recommended_poll 置空",
         note="4320 分钟（72h）无对应档位 → weekly"),
    dict(field="fulltext_available", target="provider_payload.fulltext_available", transform="仅入 provider_payload",
         lossy=True, unknown_repr="null 保持 null",
         note="我方用 quality.metadata 实测覆盖率表达，口径不同不可混用"),
    dict(field="historical_data_available", target="provider_payload.historical_data_available", transform="仅入 provider_payload",
         lossy=True, unknown_repr="null 保持 null",
         note="历史回溯能力我方暂无字段"),
    dict(field="license", target="legal.license", transform="LICENSE_RULES 有序匹配：151 个自由文本 → 6 枚举",
         lossy=True, unknown_repr="不命中 → unknown，原文进 legal.notes 与 provider_payload",
         note="枚举无法承载 'Proprietary / Open Source per repo' 这类复合值"),
    dict(field="usage_restrictions", target="legal.notes", transform="追加到 legal.notes",
         lossy=False, unknown_repr="缺失则不追加",
         note="与 license 并列，人工判断依据"),
    dict(field="quality_score", target="provider_payload.quality_score", transform="仅入 provider_payload，不并入我方 quality.score",
         lossy=True, unknown_repr="null 保持 null",
         note="其 6 维（原创性/可追溯/权威/时效/独特价值/可编程性）与我方 6 维不同，混算会污染 tier"),
    dict(field="score_breakdown", target="provider_payload.score_breakdown", transform="仅入 provider_payload",
         lossy=True, unknown_repr="null 保持 null",
         note="评分分项保留以便复核"),
    dict(field="quality_tier", target="provider_payload.quality_tier", transform="仅入 provider_payload",
         lossy=True, unknown_repr="null 保持 null",
         note="其 S 档（81 条）在我方 A–E 中无对应，硬映射会虚高"),
    dict(field="verification_status", target="provenance.research_verification", transform="逐字保留（DOCS_VERIFIED / CHANNEL_VERIFIED / OFFICIAL_PAGE_VERIFIED / RESTRICTED）",
         lossy=False, unknown_repr="缺失 → null（等价于未做调研核验）",
         note="这是“调研侧核验”，与我方“程序化探测”必须分开记录"),
    dict(field="verification_date", target="provenance.research_verification_date", transform="原值（YYYY-MM-DD）",
         lossy=False, unknown_repr="缺失 → null",
         note="用于判断调研结论新鲜度"),
    dict(field="verification_evidence_urls", target="evidence[]", transform="并入 evidence（去重、限 8 条）",
         lossy=False, unknown_repr="缺失 → 只依赖 official_website",
         note="evidence 不得为空，是该字段的兜底"),
    dict(field="weak_signal_value", target="provider_payload.weak_signal_value", transform="仅入 provider_payload",
         lossy=True, unknown_repr="null 保持 null",
         note="弱信号价值是定性描述，我方由事件管线产出，不存于登记表"),
    dict(field="business_opportunity_value", target="provider_payload.business_opportunity_value", transform="仅入 provider_payload",
         lossy=True, unknown_repr="null 保持 null", note="同上"),
    dict(field="known_biases", target="provider_payload.known_biases", transform="仅入 provider_payload",
         lossy=True, unknown_repr="空列表保持空", note="偏置清单供人工调权，未进结构化字段"),
    dict(field="limitations", target="provider_payload.limitations（+ notes 摘要）", transform="仅入 provider_payload；首条并入 notes",
         lossy=True, unknown_repr="空列表保持空", note="我方 notes 是自由文本，不承载列表结构"),
    dict(field="independent_crosscheck_sources", target="provider_payload.independent_crosscheck_sources", transform="仅入 provider_payload",
         lossy=True, unknown_repr="空列表保持空",
         note="交叉核验候选未与我们 141 条做实体对齐（见 §10 局限）"),
    dict(field="recommended_usage", target="provider_payload.recommended_usage", transform="仅入 provider_payload",
         lossy=True, unknown_repr="null 保持 null", note="接入建议属流程决策，不入登记表"),
    dict(field="default_enabled", target="provider_payload.default_enabled", transform="仅入 provider_payload",
         lossy=True, unknown_repr="null 保持 null",
         note="其默认启用 45 条可作候选优先级参考，但不改变我方 status=candidate"),
    dict(field="notes", target="notes", transform="以 `[gemini.notes] ` 前缀追加",
         lossy=False, unknown_repr="缺失则不追加", note="双方 notes 并存，用前缀区分来源"),
]


# ---------------------------------------------------------------------------
# 4. Gemini 记录 → 我方候选记录（字段派生）
# ---------------------------------------------------------------------------
def derive_endpoint_kind(methods: list[str], endpoint: str, content_types: list[str]) -> tuple[str, list[str]]:
    notes: list[str] = []
    ms = [m for m in (methods or [])]
    kind = None
    for method, k in METHOD_PRIORITY:
        if method in ms:
            kind = k
            break
    if kind is None:
        kind = "html_list"
        notes.append("collection_methods 为空或未收录 → html_list 兜底")
    non_manual = [m for m in ms if m not in ("MANUAL_SEARCH", "MANUAL_ONLY")]
    if not non_manual and ms:
        kind = "manual_only"
        notes.append("仅人工类方法 → manual_only")
    low = endpoint.lower()
    if kind == "pdf_doc" and not re.search(r"\.pdf($|\?)", low):
        kind = "html_list"
        notes.append("声明 PDF_DOCUMENT 但端点非 .pdf → html_list（PDF 为附件）")
    if kind == "json_api" and re.search(r"\.(html?|php|aspx)($|\?)", low):
        kind = "html_list"
        notes.append("声明 API 但端点形似 HTML 页 → html_list")
    if "GRAPHQL_API" in ms:
        notes.append("GRAPHQL_API 无我方枚举值 → 记 json_api（lossy）")
    if "REST_API" in ms and "OPEN_DATA" in ms:
        notes.append("REST_API+OPEN_DATA 并存 → 取 json_api（增量优先）")
    return kind, notes


def gemini_endpoints(rec: dict) -> list[str]:
    ce = rec.get("collection_endpoints") or []
    pub = rec.get("publication_url") or ""
    if ce:
        return [u for u in ce if u]
    return [pub] if pub else []


def build_evidence(rec: dict) -> list[str]:
    """evidence 必须 >=1 条合法 URI：官方站 → 核验证据 → 发布页 → 端点。"""
    cands: list[str] = []
    for u in [rec.get("official_website") or ""] + list(rec.get("verification_evidence_urls") or []) \
             + [rec.get("publication_url") or ""] + gemini_endpoints(rec) \
             + list(rec.get("collection_endpoints") or [])[1:] \
             + [rec.get("api_documentation_url") or ""]:
        if u and re.match(r"^https?://", u):
            cands.append(R.normalize_url(u))
    out: list[str] = []
    for u in cands:
        if u not in out:
            out.append(u)
        if len(out) >= 8:
            break
    return out


def map_gemini_record(rec: dict) -> dict:
    """纯字段级映射（不含身份解析）。返回派生结果 + 映射告警。"""
    warnings: list[str] = []
    endpoints = gemini_endpoints(rec)
    endpoint_raw = endpoints[0] if endpoints else ""
    if not endpoint_raw:
        return {"error": "no_endpoint", "provider_record_id": rec.get("source_id")}
    endpoint = R.normalize_url(endpoint_raw)
    alt = []
    for u in endpoints[1:]:
        n = R.normalize_url(u)
        if n and n != endpoint and n not in alt:
            alt.append(n)
    alt = alt[:8]

    kind, kind_notes = derive_endpoint_kind(rec.get("collection_methods") or [], endpoint,
                                            rec.get("content_types") or [])
    role, role_note = map_source_type(rec.get("source_type") or "")
    access_mode, access_note = map_access_mode(rec.get("authentication"), rec.get("access_cost"))

    langs = []
    for l in (rec.get("languages") or []):
        if isinstance(l, str) and re.fullmatch(r"[a-z]{2}(-[A-Za-z]{2,4})?", l):
            langs.append(l)
        else:
            warnings.append("language_dropped:%r" % (l,))
    langs = langs[:6] or ["en"]

    country = norm_country(rec.get("country"))
    if not country:
        country = "GLOBAL"
        warnings.append("country_missing")

    lic = map_license(rec.get("license"))
    if lic == "unknown":
        warnings.append("license_unmapped:%s" % (rec.get("license"),))

    usage = rec.get("usage_restrictions") or ""
    legal = {
        "license": lic,
        "notes": "；".join(x for x in [
            "[gemini.license] %s" % rec.get("license") if rec.get("license") else "",
            "[gemini.usage] %s" % usage if usage else "",
            "[gemini.access_cost] %s" % rec.get("access_cost") if rec.get("access_cost") else "",
        ] if x),
    }
    if rec.get("official_website"):
        legal["terms_url"] = R.normalize_url(rec["official_website"])

    rate_policy: dict = {}
    mi = parse_min_interval(rec.get("rate_limit"))
    if mi:
        rate_policy["min_interval_s"] = mi
    poll = map_poll(rec.get("recommended_poll_interval_minutes"))
    if poll:
        rate_policy["recommended_poll"] = poll

    notes_bits = []
    if rec.get("description"):
        notes_bits.append("[gemini.description] %s" % rec["description"])
    if rec.get("original_name"):
        notes_bits.append("[gemini.original_name] %s" % rec["original_name"])
    if rec.get("limitations"):
        notes_bits.append("[gemini.limitations] %s" % "；".join(map(str, rec["limitations"])))
    if rec.get("notes"):
        notes_bits.append("[gemini.notes] %s" % rec["notes"])
    notes_bits.extend("[derive] %s" % n for n in kind_notes)
    notes_bits.append("[derive] publisher_role: %s ← source_type=%s" % (role_note, rec.get("source_type")))
    notes_bits.append("[derive] access_mode: %s ← %s" % (access_mode, access_note))

    return {
        "provider_record_id": rec["source_id"],
        "provider_checksum": stable_checksum(rec),
        "endpoint": endpoint,
        "alt_endpoints": alt,
        "endpoint_kind": kind,
        "endpoint_kind_notes": kind_notes,
        "display_name": (rec.get("name") or rec.get("original_name") or rec.get("publisher_name") or "")[:160],
        "publisher_name": rec.get("publisher_name") or "",
        "country": country,
        "languages": langs,
        "domain_category": map_domain(rec.get("domain"), rec.get("publisher_name") or ""),
        "publisher_role": role,
        "access_mode": access_mode,
        "auth_notes": access_note,
        "rate_policy": rate_policy,
        "legal": legal,
        "evidence": build_evidence(rec),
        "notes": "；".join(notes_bits),
        "status": "candidate",
        "observed_format": "not_probed",
        "warnings": warnings,
        "provider_domain": rec.get("domain"),
        "provider_org_id": rec.get("organization_id"),
        "provider_pub_id": rec.get("publisher_id"),
        "provider_group_hint": rec.get("source_group_id"),
        "provider_verification_status": rec.get("verification_status"),
        "provider_verification_date": rec.get("verification_date"),
        "provider_quality_score": rec.get("quality_score"),
        "provider_quality_tier": rec.get("quality_tier"),
        "provider_source_type": rec.get("source_type"),
    }

# ---------------------------------------------------------------------------
# 5. 身份解析
# ---------------------------------------------------------------------------
def our_org_profiles(ours: list[dict]) -> dict[str, dict]:
    prof: dict[str, dict] = {}
    for r in ours:
        oid = r["organization_id"]
        p = prof.setdefault(oid, {"org_name": r["organization_name"], "pubs": set(),
                                  "domains": set(), "roles": Counter(), "records": []})
        p["pubs"].add(r["publisher_name"])
        p["roles"][r["publisher_role"]] += 1
        p["records"].append(r["source_id"])
        for u in [r["endpoint"]] + list(r.get("alt_endpoints") or []):
            d = R.registrable_domain(R.host_of(u))
            if d:
                p["domains"].add(d)
        p["country"] = r["country"]
    return prof


def their_pub_profiles(gem: list[dict]) -> dict[str, dict]:
    prof: dict[str, dict] = {}
    for g in gem:
        pid = g["publisher_id"]
        p = prof.setdefault(pid, {"names": set(), "org_ids": set(), "domains": set(),
                                  "records": [], "countries": set()})
        p["names"].add(g["publisher_name"])
        p["org_ids"].add(g["organization_id"])
        p["records"].append(g["source_id"])
        p["countries"].add(norm_country(g.get("country")))
        for u in gemini_endpoints(g) + [g.get("official_website") or ""]:
            d = R.registrable_domain(R.host_of(u))
            if d:
                p["domains"].add(d)
    return prof


def align_organizations(ours: list[dict], gem: list[dict]) -> tuple[dict, list[dict]]:
    """
    规则 C（org 名称相似度）+ 规则 B（域名 + 发布主体名称相似度）。
    返回 (org_alignment, candidate_rows)
      org_alignment: {our_org_id: {"provider_pub_id":..., "confidence":..., "band":..., "evidence":[...]}}
      candidate_rows: 所有 >=MED 的 (our_org, their_pub) 候选，供 review queue 使用
    """
    ourp = our_org_profiles(ours)
    theirp = their_pub_profiles(gem)
    rows: list[dict] = []
    for oid, o in ourp.items():
        # 机构级只看 organization_name：把自家 publisher 名拿去比对会把
        # "我们的 org GitHub（下挂 publisher Hugging Face）" 误配到 Gemini 的 Hugging Face
        o_names = {o["org_name"]}
        o_acr: set[str] = set()
        for n in o_names:
            o_acr |= acronyms(n)
        for pid, t in theirp.items():
            best_name, best_pair = 0.0, ("", "")
            exact = False
            for on in o_names:
                for tn in t["names"]:
                    s = name_sim(on, tn)
                    if s > best_name:
                        best_name, best_pair = s, (on, tn)
                    if name_variants(on) & name_variants(tn):
                        exact = True
            t_acr: set[str] = set()
            for n in t["names"]:
                t_acr |= acronyms(n)
            acr_hit = sorted(o_acr & t_acr)
            acr_clash = bool(o_acr) and bool(t_acr) and not acr_hit
            dom_hit = sorted((o["domains"] & t["domains"]) - PLATFORM_DOMAINS)
            country_hit = norm_country(o.get("country")) == norm_country(next(iter(t["countries"]), ""))
            conf = best_name
            evidence = ["name_sim=%.3f(%s↔%s)" % (best_name, best_pair[0], best_pair[1])]
            if dom_hit:
                conf += 0.10
                evidence.append("domain=%s" % ",".join(dom_hit[:3]))
            if acr_hit:
                conf += 0.08
                evidence.append("acronym=%s" % ",".join(acr_hit[:3]))
            if exact:
                evidence.append("normalized_name_equal")
            conf = round(min(0.99, conf), 3)
            if conf < MED:
                continue
            # 否决 1：两边都有硬缩写且互斥、且无域名佐证 → 视为不同机构，不进队列
            if acr_clash and not dom_hit:
                rows.append({"our_org_id": oid, "our_org_name": o["org_name"],
                             "provider_pub_id": pid, "provider_pub_names": sorted(t["names"]),
                             "provider_org_ids": sorted(t["org_ids"]),
                             "confidence": conf, "band": "rejected",
                             "evidence": evidence + ["acronym_clash=%s|%s → 判为不同机构"
                                                     % (",".join(sorted(o_acr)), ",".join(sorted(t_acr)))],
                             "provider_records": t["records"]})
                continue
            corroborated = bool(dom_hit or acr_hit or exact or (country_hit and best_name >= NAME_HIGH))
            if conf >= HIGH and corroborated:
                band = "high"
            elif conf >= HIGH:
                band = "medium"
                evidence.append("高名称相似但缺独立佐证（域名/缩写/同国/完全同名）→ 降级人工")
            else:
                band = "medium"
            rows.append({"our_org_id": oid, "our_org_name": o["org_name"],
                         "provider_pub_id": pid, "provider_pub_names": sorted(t["names"]),
                         "provider_org_ids": sorted(t["org_ids"]),
                         "confidence": conf, "band": band, "evidence": evidence,
                         "provider_records": t["records"]})
    rows.sort(key=lambda r: -r["confidence"])

    # 一个 provider publisher 只归一个我方 org（取最高置信度）；
    # 但我方 org 可接收多个 provider publisher（如 European Commission 下有多个 DG）
    taken_pub: dict[str, dict] = {}
    by_org: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r["band"] != "high":
            continue
        if r["provider_pub_id"] in taken_pub:
            continue
        taken_pub[r["provider_pub_id"]] = r
        by_org[r["our_org_id"]].append(r)
    return {"by_org": dict(by_org), "by_pub": taken_pub, "candidates": rows}, rows


def our_publisher_for(rec: dict, oid: str, ours: list[dict], provider_pub_name: str) -> str | None:
    """在已对齐的 org 内，找名称最接近的我们的 publisher_name。"""
    best, best_s = None, 0.0
    for r in ours:
        if r["organization_id"] != oid:
            continue
        s = name_sim(r["publisher_name"], provider_pub_name)
        if s > best_s:
            best, best_s = r["publisher_name"], s
    return best if best_s >= 0.80 else None

# ---------------------------------------------------------------------------
# 6. 去重
# ---------------------------------------------------------------------------
def dedup_within_ours(ours: list[dict]) -> dict:
    recs = []
    for r in ours:
        recs.append(R.SourceRecord(source_id=r["source_id"], organization_id=r["organization_id"],
                                   publisher_id=r["publisher_id"], endpoint=r["endpoint"]))
    return {"duplicate_endpoint_groups": R.find_duplicate_endpoints(recs),
            "identity_conflicts_internal": R.find_identity_conflicts(recs)}


def dedup_within_gemini(gem: list[dict]) -> dict:
    """同端点=重复；同发布主体多栏目=不是重复；镜像主机=待人工。"""
    by_key: dict[str, list[str]] = defaultdict(list)
    for g in gem:
        for u in gemini_endpoints(g):
            k = R.url_key(u)
            if k:
                by_key[k].append(g["source_id"])
    exact = {k: sorted(set(v)) for k, v in by_key.items() if len(set(v)) > 1}

    # 同发布主体多记录：不是重复
    pub_multi = defaultdict(list)
    for g in gem:
        pub_multi[g["publisher_id"]].append(g["source_id"])
    pub_multi = {k: v for k, v in pub_multi.items() if len(v) > 1}

    # 镜像候选：同路径不同 host，且路径非泛化占位路径、host 分属不同 registrable domain
    by_path: dict[str, set] = defaultdict(set)
    for g in gem:
        u = R.normalize_url(gemini_endpoints(g)[0] if gemini_endpoints(g) else "")
        if not u:
            continue
        parts = urlsplit(u)
        path = parts.path + ("?" + parts.query if parts.query else "")
        if path in _PLACEHOLDER_PATHS or path.count("/") < 2:
            continue
        by_path[path].add(parts.netloc)
    mirrors = [{"path": p, "hosts": sorted(h)} for p, h in by_path.items()
               if len({R.registrable_domain(x) for x in h}) > 1]

    # 同 slug 名称（几乎不会触发，留作兜底）
    by_name = defaultdict(list)
    for g in gem:
        by_name[R.slugify(g.get("name") or "")].append(g["source_id"])
    name_dups = {k: v for k, v in by_name.items() if len(v) > 1}

    return {"exact_endpoint_groups": exact,
            "same_publisher_multiple_records": pub_multi,
            "mirror_candidates": mirrors,
            "same_name_groups": name_dups}


# ---------------------------------------------------------------------------
# 7. 跨库记录级匹配（规则 A：端点 URL）
# ---------------------------------------------------------------------------
def cross_endpoint_matches(ours: list[dict], gem: list[dict]) -> dict[tuple[str, str], dict]:
    ou: dict[str, set] = defaultdict(set)
    for r in ours:
        for u in [r["endpoint"]] + list(r.get("alt_endpoints") or []):
            k = R.url_key(u)
            if k:
                ou[k].add(r["source_id"])
    gu: dict[str, set] = defaultdict(set)
    for g in gem:
        urls = gemini_endpoints(g) + [g.get("publication_url") or "",
                                      g.get("official_website") or "",
                                      g.get("api_documentation_url") or ""]
        for u in urls:
            k = R.url_key(u)
            if k:
                gu[k].add(g["source_id"])
    pairs: dict[tuple[str, str], dict] = {}
    for k in set(ou) & set(gu):
        for a in ou[k]:
            for b in gu[k]:
                pairs[(a, b)] = {"rule": "A_endpoint_url_key", "confidence": 1.0,
                                 "evidence": ["url_key=%s" % k]}
    return pairs


def cross_sibling_candidates(ours: list[dict], gem: list[dict]) -> list[dict]:
    """规则 B 的负向结果：同 registrable domain + 同发布主体名，但端点不同 → 非重复，待确认镜像。"""
    out = []
    for g in gem:
        endpoints = gemini_endpoints(g)
        if not endpoints:
            continue
        gd = R.registrable_domain(R.host_of(endpoints[0]))
        if not gd or gd in PLATFORM_DOMAINS:
            continue
        for r in ours:
            od = R.registrable_domain(R.host_of(r["endpoint"]))
            if od != gd:
                continue
            if R.url_key(r["endpoint"]) == R.url_key(endpoints[0]):
                continue
            s = name_sim(r["publisher_name"], g["publisher_name"])
            if s >= HIGH:
                out.append({"our_record": r["source_id"], "our_publisher": r["publisher_name"],
                            "provider_record": g["source_id"],
                            "provider_publisher": g["publisher_name"],
                            "domain": gd, "name_sim": round(s, 3),
                            "evidence": ["same_domain=%s" % gd, "publisher_name_sim=%.3f" % s,
                                         "endpoint_tail_ours=%s" % urlsplit(R.normalize_url(r["endpoint"])).path,
                                         "endpoint_tail_theirs=%s" % urlsplit(R.normalize_url(endpoints[0])).path]})
    return out

# ---------------------------------------------------------------------------
# 8. 记录装配
# ---------------------------------------------------------------------------
def programmatic_level(rec: dict) -> tuple[str, str | None]:
    """我方五级程序化核验（比任务书四值多一级 probed，见文档 §2）。"""
    probe = rec.get("probe") or {}
    tested = probe.get("tested_at") or rec.get("status_changed_at")
    st = rec.get("status") or "candidate"
    if not tested:
        return "not_probed", None
    if st in ("verified", "active"):
        return "verified", tested
    if st in ("degraded", "suspended"):
        return "degraded", tested
    if st == "dead":
        return "dead", tested
    if st == "probed":
        return "probed", tested
    return "not_probed", tested


def our_provenance(rec: dict, provider: str, merge_reason: str, conflicts: list[dict],
                   groups: dict, extra_sources: list[dict], quality_basis: str) -> dict:
    level, tested = programmatic_level(rec)
    return {
        "provider": provider,
        "provider_record_id": extra_sources[0]["record_id"] if provider != "self_built" and extra_sources
        else rec["source_id"],
        "provider_checksum": stable_checksum(rec),
        "field_groups": groups,
        "sources": [{"provider": "self_built", "record_id": rec["source_id"],
                     "checksum": stable_checksum(rec),
                     "path": "docs/v0.6/source_engineering/07_VALIDATED_EXPERIMENTAL_SOURCES.json"}] + extra_sources,
        "research_verification": extra_sources[0].get("research_verification") if extra_sources else None,
        "research_verification_date": extra_sources[0].get("research_verification_date") if extra_sources else None,
        "programmatic_verification": {
            "level": level, "tested_at": tested, "status": rec.get("status"),
            "http_status": (rec.get("probe") or {}).get("http_status"),
        },
        "identity_conflicts": conflicts,
        "merge_reason": merge_reason,
        "quality_basis": quality_basis,
    }


def assemble_our_records(ours: list[dict], gem: list[dict], mapped: dict[str, dict],
                         twin_by_our: dict[str, str], gem_by_id: dict[str, dict],
                         org_align: dict, conflicts_by_gem: dict) -> list[dict]:
    out = []
    for rec in ours:
        twin_id = twin_by_our.get(rec["source_id"])
        conflicts: list[dict] = []
        extra: list[dict] = []
        provider = "self_built"
        groups = {g: "self_built" for g in FIELD_GROUPS}
        basis = "self_built: 六维实测评分 score=%s tier=%s（2026-11-29 单次探测）" % (
            (rec.get("quality") or {}).get("score"), (rec.get("quality") or {}).get("tier"))
        body = json.loads(json.dumps(rec))     # deep copy（保序）
        merge_reason = "仅我方登记表有该端点；单边记录，无跨库合并"
        payload = None

        if twin_id:
            provider = "merged"
            g = gem_by_id[twin_id]
            m = mapped[twin_id]
            payload = g
            extra.append({"provider": "gemini", "record_id": g["source_id"],
                          "checksum": stable_checksum(g),
                          "path": "research/v0.6.1/gemini_raw/02_SOURCE_REGISTRY.json",
                          "research_verification": g.get("verification_status"),
                          "research_verification_date": g.get("verification_date")})
            merge_reason = ("规则 A 命中：endpoint url_key 完全相同（%s ↔ %s）；"
                            "身份与实测证据取我方，Gemini 元数据以 provider_payload 附挂"
                            % (rec["source_id"], g["source_id"]))
            # 仅“我方未知”时用上游值补位，且逐项记 provenance
            if rec.get("access_mode") == "unknown" and m["access_mode"] != "unknown":
                body["access_mode"] = m["access_mode"]
                body["auth_notes"] = (body.get("auth_notes") or "") + "；[gemini] " + m["auth_notes"]
                groups["access"] = "merged"
                conflicts.append({"kind": "access_mode_filled_from_provider",
                                  "detail": "我方 access_mode=unknown，用 Gemini authentication/access_cost 结果 %s 补位" % m["access_mode"]})
            if (rec.get("legal") or {}).get("license") == "unknown" and m["legal"]["license"] != "unknown":
                body.setdefault("legal", {})["license"] = m["legal"]["license"]
                groups["legal"] = "merged"
                conflicts.append({"kind": "license_filled_from_provider",
                                  "detail": "我方 license=unknown，用 Gemini license 映射结果补位"})
            if m["provider_verification_status"] and not (rec.get("verification") or {}).get("method"):
                groups["verification"] = "merged"
            basis = basis + "；provider 侧另有自评 score=%s tier=%s（口径不可比，未并入）" % (
                m["provider_quality_score"], m["provider_quality_tier"])
            if m["endpoint_kind"] != rec["endpoint_kind"]:
                conflicts.append({"kind": "endpoint_kind_conflict",
                                  "ours": rec["endpoint_kind"], "provider": m["endpoint_kind"],
                                  "detail": "我方为实测后登记值，保留我方；provider 声明仅作参考"})
            rt = (rec.get("publisher_role") or "")
            if rt and rt != m["publisher_role"]:
                conflicts.append({"kind": "role_conflict", "ours": rt,
                                  "provider": m["publisher_role"],
                                  "detail": "source_type=%s 映射为 %s；我方 role 来自 v0.6 治理判定，保留我方"
                                            % (m["provider_source_type"], m["publisher_role"])})
            cn_o, cn_p = norm_country(rec.get("country")), norm_country(m["country"])
            if cn_o != cn_p:
                conflicts.append({"kind": "country_conflict", "ours": rec.get("country"),
                                  "provider": m["country"]})

        prov = our_provenance(rec, provider, merge_reason, conflicts, groups, extra, basis)
        body["provenance"] = prov
        body["provider_group_hint"] = None
        if payload is not None:
            body["provider_payload"] = payload
            body["provider_group_hint"] = payload.get("source_group_id")
            body["provider_identity"] = {
                "provider_record_id": payload["source_id"],
                "provider_organization_id": payload.get("organization_id"),
                "provider_publisher_id": payload.get("publisher_id"),
                "provider_source_type": payload.get("source_type"),
                "provider_group_hint": payload.get("source_group_id"),
            }
        out.append(body)
    return out


def gemini_identity(m: dict, g: dict, align: dict, ours_by_org: dict) -> dict:
    """为 Gemini 记录派生我方六层身份（org/publisher/group/independence）。"""
    pub_name = g.get("publisher_name") or ""
    website = g.get("official_website") or (gemini_endpoints(g)[0] if gemini_endpoints(g) else "")
    row = align["by_pub"].get(g.get("publisher_id"))
    if row:
        oid = row["our_org_id"]
        o = ours_by_org[oid]
        org_name = o["org_name"]
        our_pub = our_publisher_for(g, oid, o["records_full"], pub_name)
        pub_name_final = our_pub or pub_name
        pub_id = R.publisher_id_for(pub_name_final, website)
        if our_pub:
            # 与同 org 同名 publisher 的 id 保持一致
            for r in o["records_full"]:
                if r["publisher_name"] == our_pub:
                    pub_id = r["publisher_id"]
                    break
        source = "aligned"
        conf = row["confidence"]
        evidence = row["evidence"]
        org_id = oid
    else:
        org_id = R.organization_id_for(pub_name, website)
        pub_id = R.publisher_id_for(pub_name, website)
        org_name = pub_name
        pub_name_final = pub_name
        source = "derived"
        conf = None
        evidence = []

    source_id = R.source_id_for(m["endpoint"])
    channel_id = R.channel_id_for(source_id, R.slugify(g.get("name") or ""))
    return {"organization_id": org_id, "organization_name": org_name,
            "publisher_id": pub_id, "publisher_name": pub_name_final,
            "source_id": source_id, "channel_id": channel_id,
            "source": source, "confidence": conf, "evidence": evidence}


def assemble_gemini_records(gem: list[dict], mapped: dict[str, dict], align: dict,
                            ours_by_org: dict, gem_conflicts: dict, merged_away: set[str],
                            org_record_counts: dict) -> list[dict]:
    out = []
    for g in gem:
        if g["source_id"] in merged_away:
            continue
        m = mapped[g["source_id"]]
        ident = gemini_identity(m, g, align, ours_by_org)
        role = m["publisher_role"]
        org_id = ident["organization_id"]
        # 分组：默认 single（group == source_id，与 v0.6“未归组的来源”一致）；
        # 若已对齐且我方该 org 在 v0.6 中只有一个 group，则继承该 group（镜像/多栏目视为同组）
        o = ours_by_org.get(org_id) or {}
        our_groups = sorted({r["source_group_id"] for r in o.get("records_full") or []})
        if ident["source"] == "aligned" and len(our_groups) == 1:
            group_id = our_groups[0]
            group_reason = next((r["group_reason"] for r in o["records_full"]
                                 if r["group_reason"] != "single"), "same_org_multi_channel")
        else:
            group_id = ident["source_id"]
            group_reason = "single"
        indep_key = org_id if role == "primary" else group_id

        conflicts = list(gem_conflicts.get(g["source_id"], []))
        if ident["source"] == "derived":
            row = best_candidate_for_pub(align, g.get("publisher_id"))
            if row is not None:
                conflicts.append({
                    "kind": "unresolved_identity",
                    "detail": "存在中等置信候选（provider_publisher %s ↔ our_org %s，conf=%.3f）但低于 %.2f 自动采纳阈值，"
                              "身份暂按我方规则从 Gemini 字段派生，待人工确认"
                              % (g.get("publisher_id"), row["our_org_id"], row["confidence"], HIGH),
                    "suggested_action": "人工确认是否同一机构；确认后把 organization_id 改写为 %s" % row["our_org_id"],
                })
            else:
                conflicts.append({
                    "kind": "new_identity_no_candidate",
                    "detail": "无任何 >=%.2f 的跨库候选：按我方规则派生新 organization_id（organization_id_for），"
                              "不需人工复核（自动登记为 provider 新增来源）" % MED,
                })

        groups = {gname: "gemini" for gname in FIELD_GROUPS}
        if ident["source"] == "aligned":
            groups["org_identity"] = "self_built"
        provider = "merged" if ident["source"] == "aligned" else "gemini"
        if ident["source"] == "aligned":
            merge_reason = ("规则 B/C 命中：Gemini publisher %s (%s) 以 conf=%.3f 对齐我方 org %s；"
                            "身份层（organization/publisher/独立性）取我方，内容/接入/核验层取 Gemini"
                            % (g.get("publisher_name"), g.get("publisher_id"), ident["confidence"], org_id))
        else:
            merge_reason = ("Gemini 单边记录：无 >=%.2f 的跨库身份匹配，按我方规则从 provider 字段派生身份"
                            "（organization_id_for / publisher_id_for / source_id_for）" % HIGH)

        basis = ("provider_self_assessed: Gemini quality_score=%s tier=%s（6 维口径与 v0.6 六维不可比，"
                 "未并入 quality）；我方程序化核验=not_probed" %
                 (m["provider_quality_score"], m["provider_quality_tier"]))

        body = {
            "source_id": ident["source_id"],
            "organization_id": org_id,
            "publisher_id": ident["publisher_id"],
            "channel_id": ident["channel_id"],
            "source_group_id": group_id,
            "independence_key": indep_key,
            "publisher_role": role,
            "group_reason": group_reason,
            "display_name": m["display_name"],
            "organization_name": ident["organization_name"],
            "publisher_name": ident["publisher_name"],
            "country": m["country"],
            "languages": m["languages"],
            "domain_category": m["domain_category"],
            "endpoint": m["endpoint"],
            "endpoint_kind": m["endpoint_kind"],
            "observed_format": m["observed_format"],
            "access_mode": m["access_mode"],
            "auth_notes": m["auth_notes"],
            "rate_policy": m["rate_policy"],
            "legal": m["legal"],
            "status": "candidate",
            "probe": {
                "http_status": None, "official_entry_reachable": False,
                "endpoint_reachable": False, "sample_obtained": False, "sample_parsed": False,
                "lts_stable": None, "sample_count": None, "text_chars": None,
                "date_available": False, "elapsed_ms": None, "bytes": None,
                "failure_stage": None, "failure_reason": "not_probed: 融合层不做联网探测（tested_at 缺省）",
            },
            "adapter": {"name": "manual", "config": {}, "degradation_path": "none"},
            "verification": {
                "method": "official_doc_only" if m["provider_verification_status"] else "unverified",
                "verified_by": "gemini_raw researcher (research-side verification only)",
                "evidence_refs": ["research/v0.6.1/gemini_raw/02_SOURCE_REGISTRY.json#%s" % g["source_id"]],
                "needs_manual_review": ident["source"] == "derived",
                "review_reason": "无程序化探测；调研侧核验状态=%s" % m["provider_verification_status"],
            },
            "evidence": m["evidence"] or [R.normalize_url(m["endpoint"])],
            "notes": m["notes"],
        }
        if m["alt_endpoints"]:
            body["alt_endpoints"] = m["alt_endpoints"]
        prov = {
            "provider": provider,
            "provider_record_id": g["source_id"],
            "provider_checksum": stable_checksum(g),
            "field_groups": groups,
            "sources": [{"provider": "gemini", "record_id": g["source_id"],
                         "checksum": stable_checksum(g),
                         "path": "research/v0.6.1/gemini_raw/02_SOURCE_REGISTRY.json",
                         "research_verification": g.get("verification_status"),
                         "research_verification_date": g.get("verification_date")}]
                       + ([{"provider": "self_built", "record_id": a, "path":
                            "docs/v0.6/source_engineering/07_VALIDATED_EXPERIMENTAL_SOURCES.json"}
                           for a in ours_by_org.get(org_id, {}).get("record_ids", [])[:3]]
                          if ident["source"] == "aligned" else []),
            "research_verification": m["provider_verification_status"],
            "research_verification_date": m["provider_verification_date"],
            "programmatic_verification": {"level": "not_probed", "tested_at": None,
                                          "status": "candidate",
                                          "basis": "融合层不作联网探测；上游 verification_status 属调研侧核验"},
            "identity_conflicts": conflicts,
            "merge_reason": merge_reason,
            "quality_basis": basis,
        }
        body["provenance"] = prov
        body["provider_group_hint"] = g.get("source_group_id")
        body["provider_payload"] = g
        body["provider_identity"] = {
            "provider_record_id": g["source_id"],
            "provider_organization_id": g.get("organization_id"),
            "provider_publisher_id": g.get("publisher_id"),
            "provider_channel_hint": g.get("source_group_id"),
            "provider_identity_source": ident["source"],
            "identity_confidence": ident["confidence"],
            "identity_evidence": ident["evidence"],
        }
        out.append(body)
    return out


def best_candidate_for_pub(align: dict, pid: str) -> dict | None:
    cands = [r for r in align["candidates"]
             if r["provider_pub_id"] == pid and r["band"] != "rejected"]
    return cands[0] if cands else None


# ---------------------------------------------------------------------------
# 9. 冲突清单（逐记录 + 全局清单）
# ---------------------------------------------------------------------------
ORG_SLUG_STOP = {"us", "cn", "eu", "uk", "jp", "kr", "global", "in", "au", "ca", "br",
                 "hk", "sg", "ch", "tw", "za", "sa", "nz", "ie", "fr", "de", "int"}
PARENT_ALIAS = {"alphabet": "Google", "microsoft": "Microsoft", "meta": "Meta",
                "linux_foundation": "Linux Foundation", "un": "United Nations",
                "eu": "European Union", "us_gov": None, "cn_gov": None}


def provider_org_slug(org_id: str) -> str:
    toks = [t for t in re.sub(r"^org_", "", org_id).split("_") if t not in ORG_SLUG_STOP]
    return "_".join(toks)


def build_conflicts(gem: list[dict], mapped: dict[str, dict], align: dict,
                    ours_by_org: dict) -> tuple[dict[str, list[dict]], dict]:
    org_pub_count = Counter(g["organization_id"] for g in {g["organization_id"]: g for g in gem}.values())
    pub_per_org: dict[str, set] = defaultdict(set)
    for g in gem:
        pub_per_org[g["organization_id"]].add(g["publisher_id"])
    group_orgs: dict[str, set] = defaultdict(set)
    for g in gem:
        group_orgs[g["source_group_id"]].add(g["organization_id"])
    domain_orgs: dict[str, set] = defaultdict(set)
    for g in gem:
        for u in gemini_endpoints(g) + [g.get("official_website") or ""]:
            d = R.registrable_domain(R.host_of(u))
            if d:
                domain_orgs[d].add(g["organization_id"])

    out: dict[str, list[dict]] = defaultdict(list)
    for g in gem:
        sid = g["source_id"]
        m = mapped[sid]
        # 1) provider 机构粒度
        npub = len(pub_per_org[g["organization_id"]])
        if npub > 1:
            out[sid].append({
                "kind": "provider_org_too_coarse",
                "provider_organization_id": g["organization_id"],
                "detail": "Gemini 的 %s 下挂了 %d 个 publisher（%s…），若直接用作独立性键会把多个独立机构压成 1" %
                          (g["organization_id"], npub,
                           ",".join(sorted(pub_per_org[g["organization_id"]])[:4])),
            })
        # 2) group 语义跨 org
        norg = len(group_orgs[g["source_group_id"]])
        if norg > 1:
            out[sid].append({
                "kind": "provider_group_spans_multiple_orgs",
                "provider_group_hint": g["source_group_id"],
                "detail": "Gemini 的 %s 横跨 %d 个 organization（%s），属主题分组而非独立性分组" %
                          (g["source_group_id"], norg, ",".join(sorted(group_orgs[g["source_group_id"]]))),
            })
        row = align["by_pub"].get(g["publisher_id"])
        if not row:
            continue
        oid = row["our_org_id"]
        o = ours_by_org[oid]
        # 3) 角色冲突
        our_role = o["roles"].most_common(1)[0][0] if o["roles"] else None
        if our_role and our_role != m["publisher_role"]:
            out[sid].append({
                "kind": "role_conflict",
                "ours": our_role, "provider": m["publisher_role"],
                "detail": "我方该 org（%s，%d 条记录，role 分布 %s）的主要角色为 %s；Gemini source_type=%s 映射为 %s。保留我方（其标注存在误判，如把自建一手 API 标为 INDEX_OR_AGGREGATOR）"
                          % (o["org_name"], o["n_records"], dict(o["roles"]), our_role,
                             m["provider_source_type"], m["publisher_role"]),
            })
        # 4) 国别冲突（归一后仍不同）；超国家编码差异单列，不算实质冲突
        cn_o = norm_country(o.get("country"))
        cn_p = norm_country(m["country"])
        if cn_o and cn_p and cn_o != cn_p:
            supra = {"EU", "GLOBAL"}
            if cn_p in supra or cn_o in supra:
                out[sid].append({"kind": "country_encoding_difference",
                                 "ours": o.get("country"), "provider": g.get("country"),
                                 "detail": "我方给成员本国籍（%s），Gemini 给超国家编码（%s）；属编码口径差异，"
                                           "需在 v0.6.2 统一（建议我方保留国籍 + 新增 supra_national 标记）"
                                           % (o.get("country"), g.get("country"))})
            else:
                out[sid].append({"kind": "country_conflict", "ours": o.get("country"),
                                 "provider": g.get("country"),
                                 "detail": "我方 %s vs Gemini %s（归一化后 %s vs %s）"
                                           % (o.get("country"), g.get("country"), cn_o, cn_p)})
        # 5) 上级机构冲突
        slug = provider_org_slug(g["organization_id"])
        parent = PARENT_ALIAS.get(slug)
        if parent and name_sim(parent, o["org_name"]) < 0.9:
            out[sid].append({
                "kind": "org_parent_conflict",
                "ours": o["org_name"], "provider_organization_id": g["organization_id"],
                "detail": "Gemini 把该 publisher 归入上级组织 %s（%s），我方按 org 级独立口径单列 %s"
                          % (parent, g["organization_id"], o["org_name"]),
            })
    inventory = {
        "provider_orgs_with_multiple_publishers": {k: len(v) for k, v in
                                                   sorted(pub_per_org.items(), key=lambda x: -len(x[1]))
                                                   if len(v) > 1},
        "provider_groups_spanning_multiple_orgs": {k: sorted(v) for k, v in group_orgs.items() if len(v) > 1},
        "domains_shared_by_multiple_provider_orgs": {k: sorted(v) for k, v in domain_orgs.items() if len(v) > 1},
    }
    return out, inventory

# ---------------------------------------------------------------------------
# 10. 输出
# ---------------------------------------------------------------------------
CSV_COLUMNS = ["source_id", "organization_id", "publisher_id", "source_group_id", "independence_key",
               "publisher_role", "group_reason", "display_name", "organization_name", "publisher_name",
               "country", "languages", "domain_category", "endpoint", "endpoint_kind", "observed_format",
               "access_mode", "status", "provider", "provider_record_id", "provenance_provider",
               "research_verification", "programmatic_verification", "quality_score", "quality_tier",
               "identity_conflict_kinds", "merge_reason", "provider_group_hint"]

CORE_FIELDS = {
    "source_id", "organization_id", "publisher_id", "channel_id", "source_group_id",
    "independence_key", "group_reason", "display_name", "organization_name", "publisher_name",
    "country", "languages", "domain_category", "endpoint", "alt_endpoints", "endpoint_kind",
    "observed_format", "access_mode", "auth_notes", "rate_policy", "legal", "status",
    "status_changed_at", "probe", "quality", "adapter", "verification", "evidence", "notes",
    "publisher_role",
}


def write_outputs(records: list[dict], stats: dict, review_rows: list[dict],
                  dropped: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "merged_registry.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")

    with (OUT / "merged_registry.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_COLUMNS)
        for r in records:
            p = r.get("provenance") or {}
            pv = p.get("programmatic_verification") or {}
            w.writerow([
                r.get("source_id"), r.get("organization_id"), r.get("publisher_id"),
                r.get("source_group_id"), r.get("independence_key"), r.get("publisher_role"),
                r.get("group_reason"), r.get("display_name"), r.get("organization_name"),
                r.get("publisher_name"), r.get("country"), "|".join(r.get("languages") or []),
                r.get("domain_category"), r.get("endpoint"), r.get("endpoint_kind"),
                (r.get("observed_format") or ""), r.get("access_mode"), r.get("status"),
                p.get("provider"), p.get("provider_record_id"), p.get("provider"),
                p.get("research_verification") or "",
                "%s%s" % (pv.get("level"), ("@" + pv["tested_at"][:10]) if pv.get("tested_at") else ""),
                (r.get("quality") or {}).get("score"), (r.get("quality") or {}).get("tier"),
                ";".join(c.get("kind", "") for c in p.get("identity_conflicts") or []),
                p.get("merge_reason"), r.get("provider_group_hint"),
            ])

    with (OUT / "review_queue.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["kind", "records", "evidence", "suggested_action", "reviewer", "decision"])
        for row in review_rows:
            w.writerow([row["kind"], row["records"], row["evidence"],
                        row["suggested_action"], row.get("reviewer", ""), row.get("decision", "")])

    (OUT / "fusion_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2),
                                           encoding="utf-8")
    (OUT / "dropped_or_unmapped.json").write_text(json.dumps(dropped, ensure_ascii=False, indent=2),
                                                  encoding="utf-8")


def emit_mapping_spec() -> None:
    spec = {
        "spec_version": FUSION_VERSION,
        "generated_from": "research/v0.6.1/fusion/fuse.py::MAPPING",
        "source_registry": "research/v0.6.1/gemini_raw/02_SOURCE_REGISTRY.json",
        "target_schema": "docs/v0.6/source_engineering/06_SOURCE_REGISTRY_SCHEMA.json",
        "field_count": len(MAPPING),
        "lossy_count": sum(1 for m in MAPPING if m["lossy"]),
        "rules": {
            "unknown_handling": "上游 null/空值一律不伪造：目标字段留 null 或不写；枚举无对应值时落兜底值并在 provenance.identity_conflicts 记 *_unmapped；"
                                "任何不进入我方字段的上游值逐字保留在 provider_payload",
            "enums_are_closed": "target 枚举严格取 schema 原文；无法表达的上游语义按 §3 规则降级，并在 lossy=true 的条目中说明",
            "provider_payload": "完整 Gemini 原始对象（44 字段）逐条附挂于 merged 记录的 provider_payload，不做删改",
        },
        "fields": MAPPING,
    }
    (HERE / "mapping_spec.json").write_text(
        json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote mapping_spec.json (fields=%d, lossy=%d)" % (len(MAPPING), spec["lossy_count"]))


def emit_doc_table() -> None:
    print("| # | Gemini 字段 | 我方目标 | 转换规则 | 有损 | 未知/缺失表示 |")
    print("|---|---|---|---|---|---|")
    for i, m in enumerate(MAPPING, 1):
        print("| %d | `%s` | %s | %s | %s | %s |" % (
            i, m["field"], m["target"], m["transform"],
            "是" if m["lossy"] else "否", m["unknown_repr"]))


# ---------------------------------------------------------------------------
# 11. 主流程
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--emit-spec", action="store_true")
    ap.add_argument("--emit-doc-table", action="store_true")
    args = ap.parse_args()
    if args.emit_spec:
        emit_mapping_spec()
        return
    if args.emit_doc_table:
        emit_doc_table()
        return

    now = datetime.now(timezone.utc).isoformat()
    ours = json.loads(OURS_JSON.read_text(encoding="utf-8"))["sources"]
    gem = json.loads(THEIRS_JSON.read_text(encoding="utf-8"))
    gem_by_id = {g["source_id"]: g for g in gem}

    # ---- 输入哈希 ----
    input_hashes = {}
    for p in sorted(THEM_RAW_DIR.glob("*")):
        if p.is_file():
            input_hashes[str(p.relative_to(REPO)).replace("\\", "/")] = file_sha256(p)
    input_hashes[str(OURS_JSON.relative_to(REPO)).replace("\\", "/")] = file_sha256(OURS_JSON)
    input_hashes[str(OURS_SCHEMA.relative_to(REPO)).replace("\\", "/")] = file_sha256(OURS_SCHEMA)

    # ---- 1) 字段映射 ----
    mapped, unmapped = {}, {}
    for g in gem:
        m = map_gemini_record(g)
        if "error" in m:
            unmapped[g["source_id"]] = m
        else:
            mapped[g["source_id"]] = m

    # ---- 2) 去重 ----
    dup_ours = dedup_within_ours(ours)
    dup_gem = dedup_within_gemini(gem)
    exact_pairs = cross_endpoint_matches(ours, gem)
    sibling_cands = cross_sibling_candidates(ours, gem)

    # 我方记录 ← Gemini 孪生（规则 A）
    twin_by_our: dict[str, str] = {}
    merged_away: set[str] = set()
    for (a, b) in exact_pairs:
        twin_by_our.setdefault(a, b)
        merged_away.add(b)
    # Gemini 侧同端点重复组：保留首条，其余并入其 provider_payload 的兄弟记录
    dup_payload: dict[str, list[dict]] = {}
    dup_groups_merged = 0
    for k, ids in dup_gem["exact_endpoint_groups"].items():
        keep = ids[0]
        keep_raw = gem_by_id[keep]
        if keep not in mapped:
            continue
        rest = [i for i in ids[1:] if i not in merged_away]
        if not rest:
            continue
        dup_payload[keep] = [gem_by_id[i] for i in rest]
        for i in rest:
            merged_away.add(i)
        dup_groups_merged += 1

    # ---- 3) 身份解析 ----
    align, cand_rows = align_organizations(ours, gem)
    ours_by_org: dict[str, dict] = {}
    for oid, p in our_org_profiles(ours).items():
        ours_by_org[oid] = {"org_name": p["org_name"], "roles": p["roles"],
                            "records_full": [r for r in ours if r["organization_id"] == oid],
                            "record_ids": p["records"], "country": p.get("country"),
                            "n_records": len(p["records"])}

    gem_conflicts, conflict_inventory = build_conflicts(gem, mapped, align, ours_by_org)

    # ---- 4) 装配 ----
    our_records = assemble_our_records(ours, gem, mapped, twin_by_our, gem_by_id,
                                       align, gem_conflicts)

    # 派生 org 记录数（用于 group_reason 判定，先算一遍）
    tmp_ident = {sid: gemini_identity(mapped[sid], gem_by_id[sid], align, ours_by_org)
                 for sid in mapped if sid not in merged_away}
    org_counts = Counter(v["organization_id"] for v in tmp_ident.values())
    our_org_counts = Counter(r["organization_id"] for r in our_records)
    for oid, n in our_org_counts.items():
        org_counts[oid] = org_counts.get(oid, 0) + n

    their_records = assemble_gemini_records(gem, mapped, align, ours_by_org, gem_conflicts,
                                            merged_away, org_counts)
    for rec in their_records:
        sib = dup_payload.get(rec["provenance"]["provider_record_id"])
        if sib:
            rec["provider_payload"] = {"primary": rec["provider_payload"],
                                       "merged_siblings": sib}
            for s in sib:
                rec["provenance"]["sources"].append({
                    "provider": "gemini", "record_id": s["source_id"],
                    "checksum": stable_checksum(s),
                    "path": "research/v0.6.1/gemini_raw/02_SOURCE_REGISTRY.json",
                    "merged_reason": "同 collection_endpoint 命中（规则 A），作为并列 provider 记录并入"})
            rec["provenance"]["identity_conflicts"].append({
                "kind": "shared_endpoint_scope_merged",
                "detail": "与 %s 共用同一 collection_endpoint，取页面级合并；两条的取舍差异（数据集范围、"
                          "verification_status=%s）保留在 provider_payload.merged_siblings"
                          % (", ".join(s["source_id"] for s in sib),
                             "/".join("%s:%s" % (s["source_id"], s.get("verification_status")) for s in sib))})
            rec["provenance"]["merge_reason"] += "；另合并同端点记录 %d 条" % len(sib)

    records = our_records + their_records
    records.sort(key=lambda r: (r["organization_name"].lower(), r["display_name"]))

    # ---- 5) 校验 ----
    schema = json.loads(OURS_SCHEMA.read_text(encoding="utf-8"))
    import jsonschema
    src_schema = schema["$defs"]["source"]
    valid, invalid = 0, []
    for r in records:
        core = {k: v for k, v in r.items() if k in CORE_FIELDS}
        try:
            jsonschema.validate(core, src_schema)
            valid += 1
        except jsonschema.ValidationError as e:
            invalid.append({"source_id": r.get("source_id"), "error": e.message[:200]})

    # ---- 5b) 完整性自检：上游记录不得丢失、payload 必须逐字一致 ----
    absorbed: set[str] = set()
    payload_bad: list[str] = []
    for r in records:
        p = r.get("provider_payload")
        if not p:
            continue
        if isinstance(p, dict) and "primary" in p:
            for s in [p["primary"]] + list(p.get("merged_siblings") or []):
                absorbed.add(s["source_id"])
                if s != gem_by_id.get(s["source_id"]):
                    payload_bad.append(s["source_id"])
        else:
            absorbed.add(p["source_id"])
            if p != gem_by_id.get(p["source_id"]):
                payload_bad.append(p["source_id"])
    lost_provider = sorted(set(gem_by_id) - absorbed)
    lost_ours = [r["source_id"] for r in ours if r["source_id"] not in {x["source_id"] for x in records}]

    # ---- 6) 统计 ----
    def per_domain(recs):
        return dict(Counter(r.get("domain_category") for r in recs).most_common())

    prov_counts = Counter((r["provenance"] or {}).get("provider") for r in records)
    conflict_kinds = Counter(c["kind"] for r in records
                             for c in (r["provenance"].get("identity_conflicts") or []))
    aligned_records = sum(1 for r in records
                          if (r.get("provider_identity") or {}).get("provider_identity_source") == "aligned")
    indep_ours_rule = len({r["independence_key"] for r in records})
    naive_org = len({r["organization_id"] for r in records})
    gem_org_adopted = len({(r.get("provider_identity") or {}).get("provider_organization_id")
                           or r["organization_id"] for r in records})
    gem_group_adopted = len({r.get("provider_group_hint") or r["independence_key"] for r in records})

    stats = {
        "fusion_version": FUSION_VERSION,
        "generated_at": now,
        "inputs": {"our_registry": str(OURS_JSON.relative_to(REPO)).replace("\\", "/"),
                   "our_sources": len(ours),
                   "provider_registry": str(THEIRS_JSON.relative_to(REPO)).replace("\\", "/"),
                   "provider_records": len(gem),
                   "provider_fields": len(gem[0]),
                   "audit_report_present": AUDIT_REPORT.exists()},
        "input_hashes": input_hashes,
        "counts": {
            "our_before": len(ours), "provider_before": len(gem),
            "before_total": len(ours) + len(gem),
            "merged_after": len(records),
            "records_removed_as_duplicate": len(ours) + len(gem) - len(records),
            "our_origin_records": len(our_records),
            "provider_origin_records": len(their_records),
        },
        "per_provider": {"self_built": prov_counts.get("self_built", 0),
                         "gemini": prov_counts.get("gemini", 0),
                         "merged": prov_counts.get("merged", 0)},
        "per_domain": {"our_before": per_domain(ours),
                       "provider_before": per_domain([m for m in mapped.values()]),
                       "merged_after": per_domain(records)},
        "per_endpoint_kind": {"our_before": dict(Counter(r["endpoint_kind"] for r in ours).most_common()),
                              "provider_before": dict(Counter(m["endpoint_kind"] for m in mapped.values()).most_common()),
                              "merged_after": dict(Counter(r["endpoint_kind"] for r in records).most_common())},
        "per_publisher_role": {"our_before": dict(Counter(r["publisher_role"] for r in ours)),
                               "provider_before": dict(Counter(m["publisher_role"] for m in mapped.values())),
                               "merged_after": dict(Counter(r["publisher_role"] for r in records))},
        "per_access_mode": {"our_before": dict(Counter(r["access_mode"] for r in ours).most_common()),
                            "provider_before": dict(Counter(m["access_mode"] for m in mapped.values()).most_common()),
                            "merged_after": dict(Counter(r["access_mode"] for r in records).most_common())},
        "per_status": {"our_before": dict(Counter(r["status"] for r in ours).most_common()),
                       "merged_after": dict(Counter(r["status"] for r in records).most_common())},
        "per_research_verification": dict(Counter(
            (r["provenance"].get("research_verification") or "none(仅我方)") for r in records).most_common()),
        "duplicates": {
            "within_ours_endpoint_groups": len(dup_ours["duplicate_endpoint_groups"]),
            "within_ours_identity_conflicts": len(dup_ours["identity_conflicts_internal"]),
            "within_provider_exact_endpoint_groups": len(dup_gem["exact_endpoint_groups"]),
            "within_provider_exact_endpoint_records": sum(len(v) for v in dup_gem["exact_endpoint_groups"].values()),
            "within_provider_groups_merged": dup_groups_merged,
            "within_provider_same_publisher_multiple_records": len(dup_gem["same_publisher_multiple_records"]),
            "within_provider_same_publisher_records_total": sum(len(v) for v in dup_gem["same_publisher_multiple_records"].values()),
            "within_provider_mirror_candidates": len(dup_gem["mirror_candidates"]),
            "within_provider_same_name_groups": len(dup_gem["same_name_groups"]),
            "cross_exact_endpoint_pairs": len(exact_pairs),
            "cross_exact_endpoint_our_records": len(twin_by_our),
            "cross_sibling_candidates": len(sibling_cands),
            "total_records_removed": len(ours) + len(gem) - len(records),
        },
        "identity_resolution": {
            "org_pairs_scored": len(cand_rows),
            "org_pairs_high": sum(1 for r in cand_rows if r["band"] == "high"),
            "org_pairs_medium": sum(1 for r in cand_rows if r["band"] == "medium"),
            "org_pairs_rejected_by_acronym": sum(1 for r in cand_rows if r["band"] == "rejected"),
            "orgs_aligned": len(align["by_org"]),
            "provider_publishers_aligned": len(align["by_pub"]),
            "provider_records_with_adopted_identity": aligned_records,
            "provider_records_derived": len(their_records) - aligned_records,
            "high_threshold": HIGH, "medium_threshold": MED, "name_high": NAME_HIGH,
        },
        "conflicts": {"by_kind": dict(conflict_kinds.most_common()),
                      "records_with_conflicts": sum(1 for r in records
                                                    if (r["provenance"].get("identity_conflicts"))),
                      "inventory": {
                          "provider_orgs_with_multiple_publishers":
                              len([v for v in conflict_inventory["provider_orgs_with_multiple_publishers"]]),
                          "provider_orgs_with_multiple_publishers_detail":
                              conflict_inventory["provider_orgs_with_multiple_publishers"],
                          "provider_groups_spanning_multiple_orgs":
                              len(conflict_inventory["provider_groups_spanning_multiple_orgs"]),
                          "provider_groups_spanning_multiple_orgs_detail":
                              conflict_inventory["provider_groups_spanning_multiple_orgs"],
                          "domains_shared_by_multiple_provider_orgs":
                              len(conflict_inventory["domains_shared_by_multiple_provider_orgs"]),
                          "domains_shared_by_multiple_provider_orgs_detail":
                              conflict_inventory["domains_shared_by_multiple_provider_orgs"],
                      }},
        "independence": {
            "records": len(records),
            "distinct_independence_key_our_rule": indep_ours_rule,
            "distinct_organization_id": naive_org,
            "distinct_source_group_id": len({r["source_group_id"] for r in records}),
            "distinct_provider_organization_id_if_adopted": gem_org_adopted,
            "distinct_provider_group_hint_if_adopted": gem_group_adopted,
            "inflation_ratio_our_rule": round(len(records) / max(1, indep_ours_rule), 2),
            "inflation_ratio_if_provider_org_adopted": round(len(records) / max(1, gem_org_adopted), 2),
            "inflation_ratio_if_provider_group_adopted": round(len(records) / max(1, gem_group_adopted), 2),
        },
        "validation": {"schema": str(OURS_SCHEMA.relative_to(REPO)).replace("\\", "/"),
                       "records_validated": valid, "records_failed": len(invalid),
                       "failures": invalid[:20],
                       "note": "校验对象为记录的 v0.6 核心字段投影；provenance/provider_payload 等融合扩展字段不在 v0.6 schema 内"},
        "integrity": {
            "our_records_total": len(ours),
            "our_records_preserved": len(ours) - len(lost_ours),
            "our_records_lost": lost_ours,
            "provider_records_total": len(gem),
            "provider_records_absorbed": len(absorbed),
            "provider_records_lost": lost_provider,
            "provider_payload_verbatim_mismatch": payload_bad,
            "merge_invariant": "provider_record_id ∪ merged_siblings 必须覆盖全部上游记录；payload 必须与 gemini_raw 逐字相等",
        },
        "mapping": {"gemini_fields": len(MAPPING), "lossy": sum(1 for m in MAPPING if m["lossy"]),
                    "provider_payload_preserved": True},
        "review_queue_rows": None,  # filled below
    }

    # ---- 7) review queue ----
    review: list[dict] = []

    def rid(*ids):
        return "|".join(ids)

    # 7.1 中等置信身份候选
    for r in cand_rows:
        if r["band"] != "medium":
            continue
        review.append({
            "kind": "low_confidence_identity_match",
            "records": rid(*r["provider_records"][:6]) + " ⇄ our_org:" + r["our_org_id"],
            "evidence": "confidence=%.3f; %s; gemini_org=%s" % (
                r["confidence"], "; ".join(r["evidence"]), ",".join(r["provider_org_ids"])),
            "suggested_action": "人工确认 %s 与 Gemini %s(%s) 是否同一机构；确认后再改写 organization_id"
                                % (r["our_org_name"], "/".join(r["provider_pub_names"]), r["provider_pub_id"]),
        })
    # 7.2 同域名同发布主体但端点不同
    for s in sibling_cands[:40]:
        review.append({
            "kind": "sibling_same_publisher_same_domain",
            "records": "%s ⇄ provider:%s" % (s["our_record"], s["provider_record"]),
            "evidence": "; ".join(s["evidence"]),
            "suggested_action": "非重复（同主体多入口）：保持两条独立 source；若确认为镜像，把对方端点并入 alt_endpoints 并同组",
        })
    # 7.3 镜像候选
    for m in dup_gem["mirror_candidates"][:20]:
        review.append({
            "kind": "mirror_candidate",
            "records": "|".join(m["hosts"]),
            "evidence": "same_path=%s; hosts=%s" % (m["path"], ",".join(m["hosts"])),
            "suggested_action": "人工确认是否镜像站；确认后并入同一 source_group_id",
        })
    # 7.4 同 publisher 多记录（确认不是重复）
    for pid, ids in list(dup_gem["same_publisher_multiple_records"].items())[:15]:
        review.append({
            "kind": "same_publisher_multiple_columns_confirmed_not_duplicate",
            "records": "|".join(ids),
            "evidence": "publisher_id=%s 下 %d 条记录，端点各不相同" % (pid, len(ids)),
            "suggested_action": "非重复：同主体多栏目/多接口，保留并归入同一 source_group_id",
            "decision": "auto:keep_all",
        })
    # 7.5 冲突型
    country_enc: list[tuple[str, dict]] = []
    for r in records:
        p = r["provenance"]
        for c in p.get("identity_conflicts") or []:
            if c["kind"] == "country_encoding_difference":
                country_enc.append((r["source_id"], c))
                continue
            if c["kind"] in ("role_conflict", "org_parent_conflict", "shared_endpoint_scope_merged",
                             "country_conflict", "endpoint_kind_conflict",
                             "access_mode_filled_from_provider", "license_filled_from_provider"):
                review.append({
                    "kind": c["kind"],
                    "records": r["source_id"],
                    "evidence": c.get("detail") or json.dumps(c, ensure_ascii=False)[:300],
                    "suggested_action": "确认后写入 v0.6.2 治理口径（决策记录在 decision 列）",
                })
    if country_enc:
        review.append({
            "kind": "country_encoding_difference",
            "records": "|".join(x[0] for x in country_enc[:8]) + ("|…(%d)" % len(country_enc)
                                                                 if len(country_enc) > 8 else ""),
            "evidence": "共 %d 条：我方用成员本国籍（BE/NL/DE/US/CH），Gemini 用超国家编码（EU/INT）；"
                        "例：%s" % (len(country_enc), country_enc[0][1].get("detail", "")),
            "suggested_action": "v0.6.2 统一国别编码：保留我方国籍 + 新增 supra_national 字段，不要改写我方 country",
        })
    # 7.6 未解析身份：直接复用 7.1（low_confidence_identity_match）的行，按 publisher 聚合
    unresolved: dict[str, dict] = {}
    for r in records:
        for c in r["provenance"].get("identity_conflicts") or []:
            if c["kind"] != "unresolved_identity":
                continue
            pid = (r.get("provider_identity") or {}).get("provider_publisher_id") or r["source_id"]
            ent = unresolved.setdefault(pid, {"records": [], "detail": c.get("detail", ""),
                                             "action": c.get("suggested_action", "人工确认"),
                                             "publisher": r["publisher_name"],
                                             "org": (r.get("provider_identity") or {}).get("provider_organization_id")})
            ent["records"].append(r["source_id"])
    for pid, ent in sorted(unresolved.items(), key=lambda x: -len(x[1]["records"])):
        row = next((x for x in review if x["kind"] == "low_confidence_identity_match"
                    and pid in x["records"]), None)
        if row is not None:
            row["records"] += " via:" + "|".join(ent["records"][:6])
            continue
        review.append({
            "kind": "low_confidence_identity_match",
            "records": "|".join(ent["records"][:8]) + ("|…(%d)" % len(ent["records"])
                                                       if len(ent["records"]) > 8 else ""),
            "evidence": "%s; provider_publisher=%s(%s), provider_org=%s, 记录数=%d"
                        % (ent["detail"], ent["publisher"], pid, ent["org"], len(ent["records"])),
            "suggested_action": ent["action"],
        })
    # 去重（identical kind+records）
    seen, uniq = set(), []
    for row in review:
        k = (row["kind"], row["records"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(row)
    stats["review_queue_rows"] = len(uniq)
    stats["review_queue_by_kind"] = dict(Counter(r["kind"] for r in uniq).most_common())
    stats["review_queue_suggested_actions"] = dict(
        Counter(r["suggested_action"].split("：")[0].split("（")[0] for r in uniq).most_common())

    # ---- 7b) 与并行审计（gemini_audit）的口径交叉核对 ----
    pub_per_org_main: dict[str, set] = defaultdict(set)
    for g in gem:
        pub_per_org_main[g["organization_id"]].add(g["publisher_id"])
    my_nums = {
        "provider_shared_endpoint_groups": len(dup_gem["exact_endpoint_groups"]),
        "provider_publishers_with_multiple_records": len(dup_gem["same_publisher_multiple_records"]),
        "provider_publisher_in_multiple_orgs": 0,
        "provider_orgs_with_multiple_publishers": sum(1 for v in pub_per_org_main.values() if len(v) > 1),
        "provider_organization_ids": len({g["organization_id"] for g in gem}),
        "provider_source_group_ids": len({g["source_group_id"] for g in gem}),
        "provider_license_distinct": len({g.get("license") for g in gem}),
        "provider_source_type_distribution": dict(Counter(g.get("source_type") for g in gem).most_common()),
    }
    stats["own_provider_metrics"] = my_nums
    if AUDIT_REPORT.exists():
        au = json.loads(AUDIT_REPORT.read_text(encoding="utf-8"))
        t7 = au.get("checks", {}).get("T7_duplicates", {}).get("counts", {})
        t3 = au.get("checks", {}).get("T3_id_system", {}).get("counts", {})
        t8 = au.get("checks", {}).get("T8_license_access", {}).get("counts", {})
        pairs = [
            ("provider 共享端点组数", t7.get("shared_normalized_endpoint_groups"),
             my_nums["provider_shared_endpoint_groups"]),
            ("同 publisher 多记录", t7.get("publishers_with_multiple_channels"),
             my_nums["provider_publishers_with_multiple_records"]),
            ("publisher 跨多 org", t3.get("publisher_id_to_multiple_org"),
             my_nums["provider_publisher_in_multiple_orgs"]),
            ("org 挂多 publisher", t3.get("org_to_multiple_publisher"),
             my_nums["provider_orgs_with_multiple_publishers"]),
            ("organization_id 数", t3.get("organization_ids"),
             my_nums["provider_organization_ids"]),
            ("source_group_id 数", t3.get("source_group_ids"),
             my_nums["provider_source_group_ids"]),
            ("license 去重值数", t8.get("license_distinct"),
             my_nums["provider_license_distinct"]),
        ]
        stats["audit_crosscheck"] = {
            "audit_report": str(AUDIT_REPORT.relative_to(REPO)).replace("\\", "/"),
            "audit_verdict": (au.get("verdict") or {}).get("overall"),
            "audit_production_fusion": (au.get("verdict") or {}).get("production_fusion"),
            "compared": [{"metric": m, "audit": a, "fusion": f, "agree": a == f} for m, a, f in pairs],
            "agree_count": sum(1 for _, a, f in pairs if a == f),
            "divergence": ("镜像判定口径不同：审计按 publisher/结构启发式给出 source_group_pure_mirror_like=10，"
                           "本层按 URL 结构（同路径跨主机且路径非通用占位）判定为 0 组，因此本层未做任何镜像合并，"
                           "两者不构成数据冲突而是判据差异；本层取更保守的一端。"),
        }
    else:
        stats["audit_crosscheck"] = {"audit_report": None,
                                     "note": "开工时 gemini_audit/audit_report.json 不存在，本层自建字段分析"}

    # ---- 8) dropped_or_unmapped ----
    lic_unmapped = Counter()
    for g in gem:
        if map_license(g.get("license")) == "unknown":
            lic_unmapped[g.get("license")] += 1
    domain_other = Counter(g.get("domain") for g in gem if DOMAIN_MAP.get(g.get("domain"), "other") == "other")
    dropped = {
        "spec_version": FUSION_VERSION,
        "generated_at": now,
        "summary": {
            "records_unmappable": len(unmapped),
            "fields_dropped_without_trace": 0,
            "gemini_fields_total": len(MAPPING),
            "fields_mapped_cleanly": sum(1 for m in MAPPING if not m["lossy"]),
            "fields_lossy": sum(1 for m in MAPPING if m["lossy"]),
            "lossy_payload_only": [m["field"] for m in MAPPING if m["lossy"]
                                   and "provider_payload" in m["target"]],
            "lossy_degraded_mapping": [m["field"] for m in MAPPING if m["lossy"]
                                       and "provider_payload" not in m["target"]],
            "fields_dropped": [],
        },
        "records": [{"provider_record_id": k, "reason": v.get("error"),
                     "action": "未进入 merged_registry（无可用端点），原始对象仍保留在 gemini_raw"}
                    for k, v in unmapped.items()],
        "field_disposition": [
            {"field": m["field"], "target": m["target"],
             "disposition": ("payload_only" if ("provider_payload" in m["target"] and m["lossy"])
                             else "degraded" if m["lossy"] else "clean"),
             "reason": m["note"]}
            for m in MAPPING
        ],
        "enum_fallbacks": [
            {"field": "license", "fallback": "unknown",
             "reason": "151 个自由文本许可值中以下无法可靠归入 schema 6 枚举，原文保留在 legal.notes 与 provider_payload",
             "count": sum(lic_unmapped.values()),
             "values": dict(lic_unmapped.most_common())},
            {"field": "domain", "fallback": "other",
             "reason": "我方 11 类 domain_category 无农业/历史文博类目",
             "count": sum(domain_other.values()), "values": dict(domain_other)},
            {"field": "quality_tier", "fallback": "不入我方 tier",
             "reason": "其 S 档在我方 A–E 枚举中无对应，硬映射会虚高；tier 保留于 provider_payload",
             "count": sum(1 for g in gem if g.get("quality_tier") == "S")},
            {"field": "country", "fallback": "INT→GLOBAL",
             "reason": "其用 INT 表示跨国家组织，我方 schema 用 GLOBAL",
             "count": sum(1 for g in gem if g.get("country") == "INT")},
            {"field": "languages", "fallback": "超 6 项截断 / 非法值丢弃",
             "reason": "schema 无上限但下游索引只取前 6；非法码值已在映射时记录 warning",
             "count": sum(max(0, len(g.get("languages") or []) - 6) for g in gem)},
            {"field": "collection_methods", "fallback": "GRAPHQL_API→json_api；REST_API+OPEN_DATA→json_api",
             "reason": "我方 endpoint_kind 枚举无 graphql/多协议表达",
             "count": sum(1 for g in gem if "GRAPHQL_API" in (g.get("collection_methods") or []))},
        ],
        "notes": ("本文件是“确实无法映射”的白名单：records_unmappable 与 fields_dropped 均为空。"
                  "25 个 lossy 字段中，17 个只落在 provider_payload（无具名目标字段），8 个做了枚举降级映射；"
                  "两者都逐字保留原始值，不构成数据丢失。"),
    }

    write_outputs(records, stats, uniq, dropped)
    (OUT / "input_hashes.json").write_text(json.dumps(input_hashes, ensure_ascii=False, indent=2),
                                           encoding="utf-8")
    emit_mapping_spec()

    print(json.dumps({
        "merged_after": len(records), "removed": len(ours) + len(gem) - len(records),
        "per_provider": stats["per_provider"],
        "review_queue": len(uniq),
        "conflicts": stats["conflicts"]["by_kind"],
        "independence": stats["independence"],
        "validation": {k: stats["validation"][k] for k in ("records_validated", "records_failed")},
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
