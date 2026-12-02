"""
events/source_identity.py —— 证据独立性与四维事件材料计数（v0.4.2 §7.4；v0.6.2 Phase C 重写）

## 这个文件在 v0.6.2 变了什么（审计 ID-03 / SIG-04）

v0.6.1 的问题：
  * `publisher_key_of()` 只返回 `PUB:<pub_id>`：**同一机构的两个栏目/两个语种**算两个独立源，
    索引站/聚合站/镜像站与原始发布者一视同仁（`events/source_identity.py:220`）；
  * 本文件与 `signals/detector.py` 都不读 `organization_id` / `publisher_role` / `material_links`；
  * `compute_identity()` 把**正文前 450 字符**里出现的任何 DOI 当成"本文自身 DOI"，
    于是"一篇复现 + 一篇反驳"引用同一篇论文时被合并成一份材料（SIG-04）。

现在的口径（都委托 `app/identity_service`，本文件不再自带第二套规则）：
  1. **材料身份** → `resolver.resolve_material()`：自身标识只认结构化元数据 / URL /
     带标签的文头元数据；正文里引用别人的 DOI/arXiv **只是关系边 `cites`**，不改变材料身份；
  2. **独立性** → `resolver.resolve_independence()` + `resolver.count_independent()`：
     按**原始机构**计数；索引/聚合/镜像/转载角色（`publisher_role`）不计独立来源；
     同一材料多来源只算 1；机构/角色未知时**保留不确定**（不瞎猜成 primary）；
  3. 机构/角色信息来自 `registry_sources`（经 `material_links.source_id` 或
     `articles.source_metadata.registry_source_id`，最后退回 `legacy_pub_id`）；
  4. **没有 v0.6 治理记录的 legacy 文章**（v0.5 数据）退回 `LEGACY:<pub_id>` 口径，
     并在结果里标 `legacy=True`——这是保留旧链路的已知残余风险，不是"猜成 primary"。

`count_independent_sources_for_articles()` / `compute_identity()` 的签名与返回保持不变，
所以 `signals/detector.py`、`events/cluster.py`、`registry/ingest_bridge.py` 不需要改。
"""
from __future__ import annotations

import hashlib
import re
import unicodedata  # noqa: F401  （保留：历史调用方可能引用本模块的正则/常量）
from typing import Iterable
from urllib.parse import urlparse

from sqlalchemy import select, text

from ..db import raw_connect, session_scope
from ..identity_service import resolver
from ..identity_service.resolver import IndependenceResolution, MaterialResolution
from ..models import Article

#: 兼容旧引用：材料键正则/常量曾经在本模块定义，现在唯一实现在 identity_service.resolver
_DOI_RE = resolver.DOI_RE
_ARXIV_RE = resolver.ARXIV_RE
_ZENODO_REC_RE = resolver.ZENODO_REC_RE

#: `material_links.link_kind`（与 ingest_bridge 的取值保持一致）
LINK_CITES = "cites"

#: 引用分类（自身标识 vs 正文引用）——唯一实现在 identity_service.resolver
classify_reference = resolver.classify_reference


_TWO_PART_SUFFIXES = {
    "co.uk", "gov.uk", "org.uk", "ac.uk", "nhs.uk", "mod.uk",
    "com.cn", "gov.cn", "org.cn", "edu.cn", "ac.cn", "net.cn",
    "com.hk", "gov.hk", "org.hk", "edu.hk",
    "com.tw", "gov.tw", "org.tw", "edu.tw",
    "co.jp", "go.jp", "ac.jp", "or.jp",
    "co.kr", "go.kr", "ac.kr", "or.kr",
    "com.au", "gov.au", "org.au", "edu.au",
    "com.sg", "gov.sg", "edu.sg",
    "com.br", "gov.br", "org.br",
    "co.in", "gov.in", "ac.in",
    "europa.eu", "gouv.fr", "bund.de",
    "blogspot.com", "github.io", "substack.com", "wordpress.com",
}
_GENERIC_SUBDOMAINS = {
    "www", "m", "mobile", "amp", "news", "press", "media", "blog",
    "blogs", "ir", "investor", "investors", "docs", "en", "zh", "cn",
}


def root_domain_of(url: str | None) -> str:
    """根域名——**legacy 口径**（v0.5/v0.6.1 原样保留，不参与 v0.6.2 的机构解析）。

    为什么保留这份实现而不是换成 `registrable_domain()`：它是 `LEGACY:<pub_id>` 回退键
    的一部分，历史 signal/事件计数与回归测试都依赖它"每个主机门户一个键"的旧语义。
    新的机构口径（`ORG:` 键）走 `identity_service`，两套口径在结果里分得很清楚
    （`basis="legacy_pub_id"` vs `basis="organization+independent_role"`）。
    """
    if not url:
        return ""
    try:
        host = (urlparse(url).hostname or "").lower().strip(".")
    except Exception:  # noqa: BLE001
        return ""
    if not host:
        return ""
    parts = [p for p in host.split(".") if p]
    while len(parts) > 2 and parts[0] in _GENERIC_SUBDOMAINS:
        parts = parts[1:]
    if len(parts) <= 2:
        return ".".join(parts)
    tail2 = ".".join(parts[-2:])
    if tail2 in _TWO_PART_SUFFIXES and len(parts) >= 3:
        return ".".join(parts[-3:])
    if parts[-1] in ("org", "edu", "gov", "mil", "int") and len(parts) == 3 \
            and parts[0] not in _GENERIC_SUBDOMAINS:
        return ".".join(parts)
    return tail2


# ---------------------------------------------------------------------------
# 1. 材料身份（唯一实现：identity_service.resolver.resolve_material）
# ---------------------------------------------------------------------------


def compute_identity(
    *,
    article_id: int,
    url: str | None,
    title: str | None,
    body: str | None,
    canonical_url: str | None = None,
    meta: dict | None = None,
) -> tuple[str, str]:
    """返回 `(source_identity, source_identity_kind)`。

    SIG-04 修复点：正文里的 DOI/arXiv **不再**算本文自身标识（只有
    `DOI: 10.x`、`doi.org/10.x`、`arXiv:2601.` 这类**带标签的文头元数据**才算），
    其余一律成为 `cites` 关系边 → 两篇独立评议各自保留自己的材料键。
    """
    res = resolve_article_material(article_id=article_id, url=url, title=title, body=body,
                                  canonical_url=canonical_url, meta=meta)
    return res.material_key, res.kind


def resolve_article_material(
    *,
    article_id: int,
    url: str | None,
    title: str | None,
    body: str | None,
    canonical_url: str | None = None,
    meta: dict | None = None,
) -> MaterialResolution:
    """完整材料解析（含 `own_identifiers` / `cited_identifiers` / `relations`）。"""
    res = resolver.resolve_material(url=url, canonical_url=canonical_url, title=title,
                                   body=body, meta=meta)
    if res.material_key == "UNKNOWN:0":
        return MaterialResolution(material_key="UNKNOWN:%d" % article_id, kind="UNKNOWN",
                                  own_identifiers=res.own_identifiers,
                                  cited_identifiers=res.cited_identifiers,
                                  relations=res.relations, uncertain=True, basis=res.basis)
    return res


def material_key_of(article: Article) -> str:
    if article.source_identity:
        return article.source_identity
    ident, _ = compute_identity(
        article_id=article.article_id or 0,
        url=article.original_url,
        title=article.original_title,
        body=article.clean_content,
        canonical_url=article.canonical_url,
        meta=(article.source_metadata if isinstance(article.source_metadata, dict) else None),
    )
    return ident or (article.canonical_url or f"AID:{article.article_id}")


# ---------------------------------------------------------------------------
# 2. registry 索引（机构 / 角色 / 分组）—— 一次查询，多处复用
# ---------------------------------------------------------------------------


class _RegistryLookup:
    """`registry_sources` + `material_links` 的只读索引。

    取不到治理表（例如只装了 Phase-1 表的老库、或审计用的最小 fixture）时返回 None，
    调用方据此退回 legacy `pub_id` 口径——**绝不**把 absence-of-data 说成 primary。
    """

    def __init__(self, sources: list[dict], links: list[dict]):
        self.by_source = {s["source_id"]: s for s in sources}
        self.by_legacy_pub: dict[str, list[dict]] = {}
        for s in sources:
            if s.get("legacy_pub_id"):
                self.by_legacy_pub.setdefault(s["legacy_pub_id"], []).append(s)
        self.article_sources = {}
        for row in links:
            if row.get("source_id") and row.get("is_primary_material"):
                self.article_sources.setdefault(int(row["article_id"]), set()).add(row["source_id"])

    def source_for_article(self, article):
        ids = set(self.article_sources.get(int(getattr(article, "article_id", 0) or 0), set()))
        meta = getattr(article, "source_metadata", None)
        if isinstance(meta, dict) and meta.get("registry_source_id"):
            ids.add(str(meta["registry_source_id"]))
        if ids:
            hits = [self.by_source[i] for i in ids if i in self.by_source]
            if len(hits) != len(ids):
                return None
            identities = {(h.get("organization_id"), h.get("publisher_role"), h.get("source_group_id")) for h in hits}
            return hits[0] if len(identities) == 1 else None
        hits = self.by_legacy_pub.get(getattr(article, "pub_id", None)) or []
        return hits[0] if len(hits) == 1 else None


def _load_registry(session=None, *, connection=None) -> _RegistryLookup | None:
    sql_sources = ("SELECT source_id, legacy_pub_id, organization_id, publisher_role, role, "
                   "source_group_id, publisher_name, endpoint FROM registry_sources")
    sql_links = ("SELECT id, article_id, source_id, is_primary_material FROM material_links"
                 " WHERE article_id IS NOT NULL")
    try:
        if connection is not None:
            sources = [dict(r) for r in connection.execute(sql_sources).fetchall()]
            links = [dict(r) for r in connection.execute(sql_links).fetchall()]
        elif session is not None and hasattr(session, "execute"):
            sources = [dict(r._mapping) for r in session.execute(text(sql_sources)).fetchall()]
            links = [dict(r._mapping) for r in session.execute(text(sql_links)).fetchall()]
        else:
            con = raw_connect()
            try:
                con.row_factory = None
                cur = con.execute(sql_sources)
                cols = [c[0] for c in cur.description]
                sources = [dict(zip(cols, row)) for row in cur.fetchall()]
                cur = con.execute(sql_links)
                cols = [c[0] for c in cur.description]
                links = [dict(zip(cols, row)) for row in cur.fetchall()]
            finally:
                con.close()
    except Exception:  # noqa: BLE001 —— 治理表缺失/老库：退回 legacy 口径
        return None
    if not sources:
        return None
    return _RegistryLookup(sources, links)


# ---------------------------------------------------------------------------
# 3. 独立性（ID-03）
# ---------------------------------------------------------------------------


def independence_of_article(article: Article, *,
                            lookup: _RegistryLookup | None = None) -> IndependenceResolution:
    """一篇材料算不算独立来源（按**原始机构** + 来源角色）。"""
    lookup = lookup or _load_registry()
    row = lookup.source_for_article(article) if lookup else None
    if row:
        role = str(row.get("publisher_role") or row.get("role") or "").strip().lower()
        return resolver.resolve_independence(
            organization_id=row.get("organization_id"),
            publisher_role=role or None,
            source_group_id=row.get("source_group_id"),
            fallback_key="SRC:" + str(row.get("source_id") or ""))
    # ---- legacy（v0.5 数据，没有 registry_sources 行）：保留旧 pub_id 口径并标注
    pub = getattr(article, "pub_id", None)
    dom = root_domain_of(getattr(article, "canonical_url", None)
                         or getattr(article, "original_url", None))
    if pub:
        key = "LEGACY:PUB:%s" % pub
    elif dom:
        key = "LEGACY:DOM:%s" % dom
    else:
        key = "LEGACY:AID:%s" % getattr(article, "article_id", 0)
    return IndependenceResolution(
        key=key, organization_id=None, publisher_role="legacy_unknown", independent=False,
        basis="legacy_pub_id", uncertain=True,
        note="该材料没有 v0.6 治理记录（机构/角色未知）：退回旧 pub_id 口径，属已知残余风险")


def publisher_key_of(article: Article, *, lookup: _RegistryLookup | None = None) -> str:
    """**独立性键**（不再是裸 `PUB:<pub_id>`）。

    `ORG:<organization_id>` = 独立一手来源；`GROUP:<…>` = 索引/聚合/镜像/转载角色；
    `UNCERTAIN:<…>` = 角色或机构未知；`LEGACY:…` = 无治理记录的旧数据。
    """
    return independence_of_article(article, lookup=lookup).key


def reviewed_support_status(session, article_ids, claim):
    from ..material_evidence import has_reviewed_direct_claim
    reviewed = [aid for aid in article_ids if has_reviewed_direct_claim(session.get(Article, aid), claim)]
    if not reviewed:
        return "SOURCE_CLAIM"
    if count_independent_sources_for_articles(reviewed, session=session) >= 2:
        return "CORROBORATED"
    return "DIRECTLY_SUPPORTED"


def count_independent_sources_for_articles(article_ids: list[int], *, session=None) -> int:
    """给定一组 `support_article_ids`，计算其**真实独立来源数**（绝不用 `len(article_ids)`）。

    口径：`(material_key, independence_key)` 最大二分图匹配，但**只有独立角色/机构参与匹配**：
      * 同一材料多来源（同 DOI / 同通稿 / 同 URL）= 1；
      * 同一机构多栏目/多语种/多域名 = 1；
      * 索引站、聚合站、镜像站、转载角色**不增数**；
      * 两个确实互不隶属的机构 = 2（正例必须保留）。
    """
    return count_independent_detail(article_ids, session=session)["independent_source_count"]


def count_independent_detail(article_ids: list[int], *, session=None) -> dict:
    """同上的完整口径：计数 + 每个材料的独立性明细（不确定性显式列出，方便审计）。"""
    clean_ids: list[int] = []
    for x in (article_ids or []):
        try:
            v = int(x)
            if v not in clean_ids:
                clean_ids.append(v)
        except Exception:  # noqa: BLE001
            continue
    if not clean_ids:
        return {"independent_source_count": 0, "articles": [], "independent_organizations": 0,
                "uncertain": 0, "non_independent": 0, "legacy": 0}

    def _calc(s) -> dict:
        lookup = _load_registry(s)
        pairs: list[tuple[str, str]] = []
        rows: list[dict] = []
        resolutions: list[IndependenceResolution] = []
        for aid in clean_ids:
            a = s.get(Article, aid)
            if a is None:
                continue
            m_key = material_key_of(a)
            ind = independence_of_article(a, lookup=lookup)
            resolutions.append(ind)
            rows.append({"article_id": aid, "material_key": m_key, **ind.to_dict()})
            if ind.independent and not ind.uncertain:
                pairs.append((m_key, ind.key))
        return {
            "independent_source_count": resolver.count_independent(pairs),
            "independent_organizations": resolver.count_independent_organizations(resolutions),
            "articles": rows,
            "uncertain": sum(1 for r in resolutions if r.uncertain),
            "non_independent": sum(1 for r in resolutions
                                   if not r.independent and not r.uncertain),
            "legacy": sum(1 for r in resolutions if r.basis == "legacy_pub_id"),
        }

    if session is not None:
        return _calc(session)
    with session_scope() as s:
        return _calc(s)


# ---------------------------------------------------------------------------
# 4. 材料关系边（cites）：引用不是身份（SIG-04）
# ---------------------------------------------------------------------------


def persist_material_relations(article_id: int, resolution: MaterialResolution, *,
                               session=None, created_by: str = "source_identity") -> int:
    """把 `cites` 关系写进 `material_links`（幂等：已存在则跳过）。返回新写的边数。

    为什么用 `material_links` 而不是新表：那张表建模的就是"材料 ⇄ 文章"边，
    `link_kind` 已可承载 `exact/reprint/near_dup`，这里加 `cites` 不改变它的唯一键语义
    （`(material_key, article_id)`），因此**不需要** alembic 迁移。
    """
    from app.registry.models import MaterialLink

    rels = [r for r in (resolution.relations or []) if r.get("type") == "cites"]
    if not rels:
        return 0
    written = 0

    def _run(s) -> int:
        nonlocal written
        for rel in rels:
            target = str(rel.get("target") or "")[:80]
            if not target:
                continue
            exists = s.execute(
                select(MaterialLink.id).where(MaterialLink.material_key == target,
                                              MaterialLink.article_id == article_id).limit(1)
            ).first()
            if exists:
                continue
            s.add(MaterialLink(material_key=target, article_id=article_id, source_id=None,
                               link_kind=LINK_CITES,
                               confidence=float(rel.get("confidence") or 0.6),
                               is_primary_material=False, created_by=created_by))
            written += 1
        return written

    if session is not None:
        return _run(session)
    with session_scope() as s:
        return _run(s)


def cited_materials(article_id: int, *, session=None) -> list[str]:
    """查一个材料**引用**了哪些材料（关系边可查，证明"引用 ≠ 同一材料"）。"""
    from app.registry.models import MaterialLink

    def _run(s) -> list[str]:
        rows = s.execute(
            select(MaterialLink.material_key).where(MaterialLink.article_id == article_id,
                                                    MaterialLink.link_kind == LINK_CITES)
        ).fetchall()
        return sorted({r[0] for r in rows})

    if session is not None:
        return _run(session)
    with session_scope() as s:
        return _run(s)


def citing_articles(material_key: str, *, session=None) -> list[int]:
    """反过来查：哪些文章引用了某个材料键。"""
    from app.registry.models import MaterialLink

    def _run(s) -> list[int]:
        rows = s.execute(
            select(MaterialLink.article_id).where(MaterialLink.material_key == material_key,
                                                  MaterialLink.link_kind == LINK_CITES)
        ).fetchall()
        return sorted({int(r[0]) for r in rows})

    if session is not None:
        return _run(session)
    with session_scope() as s:
        return _run(s)


# ---------------------------------------------------------------------------
# 5. 事件四维计数
# ---------------------------------------------------------------------------


def compute_event_counts(event_id: str, *, persist: bool = True, session=None, registry=None) -> dict:
    """计算并（可选）写回事件的六维材料与证据统计（v0.6.4 严格分离各口径）：
      1. `article_count`              原始关联文章数
      2. `deduped_material_count`     去重后的材料数量（按 source_identity 归并）
      3. `independent_source_count`   独立发布机构数量（按原始机构 + 角色计数，ID-03）
      4. `primary_material_count`     一手材料数量（经核实文章角色属于 PRIMARY_ROLES 且去重）
      5. `analysis_material_count`    专业分析及报道材料数量（INDEPENDENT_ANALYSIS / NEWS_REPORT 且去重）
      6. `verified_evidence_count`    已核验的具体事实证据数量
      7. `unknown_role_material_count` 尚未确认角色的材料数量（UNKNOWN 且去重）
    """
    from ..event_models import Event, EventArticle, EventClaim
    from ..material_evidence import TAXONOMY_VERSION, classify_material, reviewed_direct_claim
    from ..research_models import EvidenceDiscovery

    def _run(s) -> dict:
        e = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e is None:
            return {
                "article_count": 0,
                "independent_organization_count": 0,
                "deduped_material_count": 0,
                "primary_material_count": 0,
                "analysis_material_count": 0,
                "unknown_role_material_count": 0,
                "independent_source_count": 0,
                "verified_evidence_count": 0,
            }
        ea_rows = list(
            s.execute(select(EventArticle).where(EventArticle.event_id == event_id)).scalars().all()
        )
        ed_rows = list(
            s.execute(
                select(EvidenceDiscovery).where(
                    EvidenceDiscovery.event_id == event_id,
                    EvidenceDiscovery.quote_verified.is_(True),
                )
            ).scalars().all()
        )
        claim_texts = {str(c.id): c.claim_text for c in s.scalars(select(EventClaim).where(
            EventClaim.event_id == event_id)) if c.claim_kind not in ("PLAN", "OPINION")
            and not c.is_retracted}
        verified_links = {(ed.claim_id, ed.article_id) for ed in ed_rows
                          if ed.claim_id in claim_texts and ed.verification_status == "CURRENT"
                          and reviewed_direct_claim(s.get(Article, ed.article_id), claim_texts[ed.claim_id], ed.raw_quote)
                          and ed.final_evidence_class in ("NEW_FACT_EVIDENCE", "INDEPENDENT_CORROBORATION",
                                                          "CONTRADICTING_EVIDENCE", "CORRECTION_EVIDENCE")}
        total_articles = 0
        deduped_materials: set[str] = set()
        primary_materials: set[str] = set()
        analysis_materials: set[str] = set()
        unknown_materials: set[str] = set()
        pairs: list[tuple[str, str]] = []
        lookup = registry if registry is not None else _load_registry(s)
        ind_orgs: set[str] = set()
        uncertain = 0

        for ea in ea_rows:
            a = s.get(Article, ea.article_id)
            if a is None:
                continue
            total_articles += 1
            m_key = material_key_of(a)
            ind = independence_of_article(a, lookup=lookup)
            if ind.independent and not ind.uncertain:
                pairs.append((m_key, ind.key))
                if ind.organization_id:
                    ind_orgs.add(ind.organization_id)
            elif ind.uncertain:
                uncertain += 1
            if not a.source_identity and persist:
                ident, ikind = compute_identity(
                    article_id=a.article_id, url=a.original_url,
                    title=a.original_title, body=a.clean_content,
                    canonical_url=a.canonical_url,
                    meta=(a.source_metadata if isinstance(a.source_metadata, dict) else None),
                )
                a.source_identity = ident
                a.source_identity_kind = ikind
                m_key = ident
            deduped_materials.add(m_key)
            mat = classify_material(a)
            if mat["is_primary"]:
                primary_materials.add(m_key)
            elif mat["is_analysis"]:
                analysis_materials.add(m_key)
            elif mat["is_unknown"]:
                unknown_materials.add(m_key)

        ind_sources = resolver.count_independent(pairs)
        res = {
            "article_count": total_articles,
            "deduped_material_count": len(deduped_materials),
            "primary_material_count": len(primary_materials),
            "analysis_material_count": len(analysis_materials),
            "unknown_role_material_count": len(unknown_materials),
            "independent_source_count": ind_sources,
            "verified_evidence_count": len(verified_links),
            # 口径明细（不写库，供审计/接口展示）
            "independent_organization_count": len(ind_orgs),
            "uncertain_independence_count": uncertain,
            "derived_taxonomy_version": TAXONOMY_VERSION,
        }
        if persist:
            e.article_count = res["article_count"]
            e.independent_organization_count = len(ind_orgs)
            e.deduped_material_count = res["deduped_material_count"]
            e.primary_material_count = res["primary_material_count"]
            e.analysis_material_count = res["analysis_material_count"]
            e.unknown_role_material_count = res["unknown_role_material_count"]
            e.independent_source_count = res["independent_source_count"]
            e.verified_evidence_count = res["verified_evidence_count"]
            e.derived_taxonomy_version = TAXONOMY_VERSION
        return res

    if session is not None:
        return _run(session)
    with session_scope() as s:
        return _run(s)


def assign_identity(article_id: int) -> dict:
    """计算并写回一篇文章的 `source_identity`（幂等，已有则跳过），并落 `cites` 关系边。"""
    with session_scope() as s:
        a = s.get(Article, article_id)
        if a is None:
            return {"ok": False, "error": "NOT_FOUND"}
        if a.source_identity:
            res = resolve_article_material(
                article_id=article_id, url=a.original_url, title=a.original_title,
                body=a.clean_content, canonical_url=a.canonical_url,
                meta=(a.source_metadata if isinstance(a.source_metadata, dict) else None))
            edges = persist_material_relations(article_id, res, session=s)
            return {"ok": True, "skipped": True, "identity": a.source_identity,
                    "kind": a.source_identity_kind, "relation_edges": edges}
        res = resolve_article_material(
            article_id=article_id, url=a.original_url, title=a.original_title,
            body=a.clean_content, canonical_url=a.canonical_url,
            meta=(a.source_metadata if isinstance(a.source_metadata, dict) else None))
        a.source_identity = res.material_key
        a.source_identity_kind = res.kind
        edges = persist_material_relations(article_id, res, session=s)
        return {"ok": True, "identity": res.material_key, "kind": res.kind,
                "relation_edges": edges, "cited": list(res.cited_identifiers)}


def backfill(limit: int = 0) -> dict:
    """给历史文章补 source_identity（顺带补 `cites` 关系边）。"""
    con = raw_connect()
    try:
        sql = "SELECT article_id FROM articles WHERE COALESCE(source_identity,'')=''"
        if limit:
            sql += " LIMIT %d" % int(limit)
        ids = [r[0] for r in con.execute(sql).fetchall()]
    finally:
        con.close()
    done = 0
    for aid in ids:
        try:
            if assign_identity(aid).get("ok"):
                done += 1
        except Exception:  # noqa: BLE001
            continue
    return {"pending": len(ids), "assigned": done}


def group_of(article_id: int) -> str:
    with session_scope() as s:
        a = s.get(Article, article_id)
        if a is None:
            return "AID:%d" % article_id
        return material_key_of(a)


def independence_stats(event_id: str | None = None) -> dict:
    """统计某事件（或全库）的四维材料与独立来源指标。"""
    if event_id:
        c = compute_event_counts(event_id, persist=False)
        return {
            "event_id": event_id,
            "articles": c["article_count"],
            "identities": c["deduped_material_count"],
            "publishers": c["independent_source_count"],
            **c,
        }
    con = raw_connect()
    try:
        eids = [r[0] for r in con.execute("SELECT DISTINCT event_id FROM event_articles").fetchall()]
    finally:
        con.close()
    return {"events": [independence_stats(eid) for eid in eids]}

def article_identity_details(session, articles):
    """Shared per-article provenance contract for API, event and signal consumers."""
    lookup = _load_registry(session)
    from ..material_evidence import classify_material
    result = {}
    for article in articles:
        source = lookup.source_for_article(article) if lookup else None
        identity = independence_of_article(article, lookup=lookup)
        result[article.article_id] = {
            **identity.to_dict(),
            "publisher_role": identity.publisher_role,
            "registry_source_id": source.get("source_id") if source else None,
            "original_publisher": source.get("publisher_name") if source else None,
            "source_url": getattr(article, "original_url", None),
            "is_primary_material": classify_material(article)['is_primary'],
            "material_role": classify_material(article)['role'],
        }
    return result
