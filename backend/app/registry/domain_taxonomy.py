"""
domain_taxonomy.py —— 研究领域受控词表（UI-01 的唯一判定口径）

## 为什么要有这个模块

v0.6.1 的 `ingest_bridge` 把 `registrable_domain(url)` 直接写进 `articles.primary_domain`，
于是 UI 的领域菜单里出现 `carbonbrief.org` / `www.gov.uk` / `microsoft.com` 这类**主机名**
（审计副本实测 57 条：www.gov.uk×43、microsoft.com×5、ourworldindata.org×5、carbonbrief.org×4）。
领域筛选因此失效：点"www.gov.uk"筛到的是"某个站点"，不是"某个研究领域"。

本模块把三件事定成**一份**定义，任何写入/过滤/校验都必须走它，不许再各写一套：

1. `RESEARCH_DOMAINS`：受控研究领域 = `app.quality.value.DOMAINS_ALL`（12 个中文领域名）。
   **不复制常量**，直接引用，避免两处词表漂移。
2. `REGISTRY_CATEGORIES` / `CATEGORY_TO_DOMAIN`：注册中心 `registry_sources.domain_category`
   的 11 个受控分类码 → 研究领域的**确定性**映射。分类码是"来源侧的分类轴"，
   和"研究领域"不是同一个轴，写进 `primary_domain` 之前必须翻译成研究领域（或 `UNKNOWN`）。
3. `UNKNOWN`：无法判定时的唯一保留值。**绝不**回落成主机名，也绝不静默留空。

## 主机字段与领域字段的分工（数据侧）

* `articles.source_host`（v0.6.2 新增列，alembic `0014_v062_article_source_host`）：
  站点主机 = `registrable_domain(host_of(url))`，例如 `www.gov.uk` → `gov.uk`。
  这是**事实字段**，用于"同一站点"聚合与来源追溯；它永远不出现在领域菜单里。
* `articles.primary_domain`：**只**允许 `LEGAL_DOMAINS` 里的值（12 个研究领域 + `UNKNOWN`）。

## 用法

    from app.registry.domain_taxonomy import (
        LEGAL_DOMAINS, UNKNOWN, domain_for_category, normalize_article_domain,
        is_legal_article_domain, looks_like_hostname, assert_legal_domain)

    normalize_article_domain("www.gov.uk")              # → "UNKNOWN"（主机名不是领域）
    normalize_article_domain("ai_compute")              # → "信息技术与人工智能"（分类码翻译）
    normalize_article_domain("microsoft.com", "research",
                             inferred="信息技术与人工智能")  # → "信息技术与人工智能"
    domain_for_category("gov_policy")                   # → "政治、政策与法律"
    assert_legal_domain("carbonbrief.org")              # → 抛 IllegalDomain（写库前拦截）
"""
from __future__ import annotations

import re
from typing import Iterable

from ..quality.value import DOMAINS_ALL

# ============================================================ 1. 受控词表
#: 唯一保留值：无法判定。写库/过滤/统计都用这一个字符串（大小写一致）。
UNKNOWN = "UNKNOWN"

#: 受控研究领域（12 个中文领域名，来源 `app.quality.value.DOMAINS_ALL`，不另抄一份）。
RESEARCH_DOMAINS: frozenset[str] = frozenset(DOMAINS_ALL)

#: 写进 `articles.primary_domain` 的合法集合 = 研究领域 + UNKNOWN。
LEGAL_DOMAINS: frozenset[str] = RESEARCH_DOMAINS | {UNKNOWN}

#: `registry_sources.domain_category` 的合法取值（导入侧受控词表，与 06 schema 一致）。
REGISTRY_CATEGORIES: frozenset[str] = frozenset({
    "ai_compute", "macro_econ", "gov_policy", "research", "engineering", "health",
    "energy_env", "other", "jobs_demand", "listed_filings", "social_pop",
})

#: 分类码 → 研究领域。**每个分类码都必须有确定去处**（`other` 与无法判定的 `research`
#: 归 UNKNOWN —— 宁可未知，也不猜一个看起来合理的领域）。
CATEGORY_TO_DOMAIN: dict[str, str] = {
    "ai_compute": "信息技术与人工智能",
    "macro_econ": "经济、金融与资本市场",
    "gov_policy": "政治、政策与法律",
    "engineering": "工程、制造与基础设施",
    "health": "生命科学与医疗健康",
    "energy_env": "能源、资源与生态环境",
    "jobs_demand": "经济、金融与资本市场",   # 劳动力需求 = 宏观/就业市场口径
    "listed_filings": "商业、产业与企业动态",  # 上市公司披露 = 企业动态
    "social_pop": "人口与社会趋势",
    # 「研究」是**手段**不是领域：research 覆盖数学/生命/工程全部学科，按名字猜领域等于造假，
    # 因此只有在内容推断给出受控领域时才落领域，否则 UNKNOWN。
    "research": UNKNOWN,
    "other": UNKNOWN,
}

# ============================================================ 2. 主机名识别
# 常见顶级域（含国家二级域）。判定规则与前端 `frontend/src/lib/domains.ts` 的
# `looksLikeHostname()` 保持同一套语义（此处是后端口径，前端只做菜单兜底）。
_TLD_ALT = (
    r"com|org|net|gov|edu|mil|int|info|biz|name|pro|io|ai|co|cn|uk|jp|de|fr|ru|in|"
    r"hk|tw|sg|kr|eu|us|ca|au|ch|nl|se|no|fi|dk|pl|es|it|br|mx|za|tr|ae|me|tv|cc|"
    r"dev|app|xyz|top|site|news|tech|online|club|live|world|press|museum|travel|"
    r"gov\.uk|co\.uk|org\.uk|ac\.uk|gov\.cn|com\.cn|edu\.cn|org\.cn|net\.cn|"
    r"gov\.hk|com\.hk|gov\.tw|com\.tw|gov\.au|com\.au|co\.jp|go\.jp|ac\.jp|or\.jp|"
    r"co\.nz|gov\.sg|com\.sg|com\.br|gov\.br|gc\.ca|gov\.in|co\.in"
)
_HOSTNAME_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+(?:%s)$" % _TLD_ALT, re.I)


def host_candidate(value: str | None) -> str:
    """把 `https://www.gov.uk/x?y#z` / `www.gov.uk:443` 归一成 `www.gov.uk`。"""
    v = (value or "").strip().lower()
    if not v:
        return ""
    v = re.sub(r"^[a-z][a-z0-9+.-]*://", "", v)
    v = v.split("/")[0].split("?")[0].split("#")[0]
    v = v.split("@")[-1]
    v = re.sub(r":\d+$", "", v)
    return v.rstrip(".")


def looks_like_hostname(value: str | None) -> bool:
    """该值是否是主机名形态（`carbonbrief.org` / `www.gov.uk` / `microsoft.com:443`）。

    注意：只认**主机名**，不认中文领域名——中文领域名没有点号，天然不会命中。
    """
    raw = (value or "").strip()
    if not raw:
        return False
    if re.match(r"^[a-z][a-z0-9+.-]*://", raw, re.I):
        return True
    host = host_candidate(raw)
    if not host:
        return False
    if host.startswith("www."):
        return True
    return bool(_HOSTNAME_RE.match(host))


# ============================================================ 3. 归一与校验
class IllegalDomain(ValueError):
    """非法领域值（主机名、未知分类码、任意自由文本）。写库前必须被拦住。"""

    def __init__(self, value: object, *, where: str = "primary_domain", hint: str = ""):
        self.value = value
        self.where = where
        msg = ("非法领域值 %r（%s）：只允许受控研究领域或 %r；主机名请写 "
               "articles.source_host。%s" % (value, where, UNKNOWN, hint or ""))
        super().__init__(msg.strip())


def is_legal_article_domain(value: str | None) -> bool:
    """`articles.primary_domain` 的合法判定（严格：只认 12 领域 + UNKNOWN）。"""
    return value in LEGAL_DOMAINS


def domain_for_category(category: str | None) -> str:
    """注册中心分类码 → 研究领域（未知分类码 → UNKNOWN，不抛异常）。"""
    return CATEGORY_TO_DOMAIN.get((category or "").strip().lower(), UNKNOWN)


def normalize_article_domain(value: str | None, domain_category: str | None = None,
                             *, inferred: str | None = None) -> str:
    """把任意历史值归一成合法领域。

    优先级（与 `ingest_bridge.controlled_primary_domain` 同一口径）：
      1. `inferred`（内容推断出的受控研究领域）—— 最可信；
      2. `value` 本身是研究领域 → 原样返回；
      3. `value` 是分类码 → 翻译；`domain_category` 是合法分类码 → 翻译；
      4. 其余（主机名 / NULL / 自由文本）→ `UNKNOWN`。
    """
    if inferred and inferred in RESEARCH_DOMAINS:
        return inferred
    v = (value or "").strip()
    if v in RESEARCH_DOMAINS:
        return v
    if v == UNKNOWN:
        return UNKNOWN
    low = v.lower()
    if low in CATEGORY_TO_DOMAIN:
        return CATEGORY_TO_DOMAIN[low]
    cat = (domain_category or "").strip().lower()
    if cat in CATEGORY_TO_DOMAIN:
        return CATEGORY_TO_DOMAIN[cat]
    return UNKNOWN


def resolve_migrated_domain(domain_category: str | None, inferred: str | None = None,
                            *, confidence: float = 0.0,
                            min_confidence: float = 0.5) -> tuple[str, str]:
    """**历史数据迁移**的口径：来源受控分类优先，内容推断只作兜底。返回 (领域, 依据)。

    为什么迁移与新增采集不一样（这里是分类优先，`normalize_article_domain` 是推断优先）：
    迁移处理的是**已经采进来的存量文章**，它们挂在一条注册中心来源上，而那条来源的
    `domain_category` 是导入时人工/调研审定的受控分类——比"事后拿标题正文重新猜"更可信，
    也更容易解释（审计要求"用现有受控词表 + 来源的 domain_category"）。
    只有当来源分类本身不承载领域语义（`research` / `other`，映射为 UNKNOWN）或缺失时，
    才退到内容推断；推断不出来就 `UNKNOWN`，绝不回落成主机名。

    依据（第二个返回值）会写进 `source_metadata.domain_migration.basis`，可逐行复核：
    `source_category` / `content_inference` / `unknown`。
    """
    dom = domain_for_category(domain_category)
    if dom != UNKNOWN:
        return dom, "source_category"
    if inferred and inferred in RESEARCH_DOMAINS and confidence >= min_confidence:
        return inferred, "content_inference"
    return UNKNOWN, "unknown"


def assert_legal_domain(value: str | None, *, where: str = "primary_domain") -> str:
    """写库/过滤前的断言：非法即抛 `IllegalDomain`（不允许"先写进去再说"）。"""
    if not is_legal_article_domain(value):
        hint = ("该值看起来是主机名。" if looks_like_hostname(value) else "")
        raise IllegalDomain(value, where=where, hint=hint)
    return value  # type: ignore[return-value]


def assert_legal_domains(values: Iterable[str | None], *, where: str = "primary_domain") -> int:
    """批量断言；返回检查条数（测试与迁移校验都能用）。"""
    n = 0
    bad: list[object] = []
    for v in values:
        n += 1
        if not is_legal_article_domain(v):
            bad.append(v)
    if bad:
        raise IllegalDomain(bad[:5], where=where, hint="共 %d 个非法值" % len(bad))
    return n


__all__ = [
    "UNKNOWN", "RESEARCH_DOMAINS", "LEGAL_DOMAINS", "REGISTRY_CATEGORIES",
    "CATEGORY_TO_DOMAIN", "IllegalDomain", "host_candidate", "looks_like_hostname",
    "is_legal_article_domain", "domain_for_category", "normalize_article_domain",
    "assert_legal_domain", "assert_legal_domains", "resolve_migrated_domain",
]
