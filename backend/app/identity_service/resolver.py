"""
identity_service/resolver.py —— 来源身份的**唯一**解析实现（v0.6.2 Phase C）

一句话模型：
  **机构（谁在法律上发布）→ 发布主体（以什么名义发布）→ 入口/通道（从哪里取）→
  材料（哪一份原始材料）**，独立性只在「机构」层计数；托管平台、索引站、镜像、
  转载、同一材料的不同版本与不同收录，一律**不增加**独立来源数。

本模块负责四类解析（全部只依赖 `rules.py` 与标准库，无数据库、无网络）：

  `resolve_organization()`  机构：域名/名称/别名 → `org_*`（平台域名**不得**当机构键）
  `resolve_publisher()`     发布主体：`pub_*`（机构内对外署名的品牌/子公司）
  `resolve_material()`      材料：结构化自身标识（DOI/arXiv/规范 URL）→ `DOI:`/`ARXIV:`/`URL:`…
  `classify_reference()`    引用分类：**自身**标识（结构化元数据/文头）还是**正文引用**（关系边）

外加独立性口径：
  `resolve_independence()`  一篇材料算不算"独立来源"（按原始机构与来源角色）
  `count_independent()`     一组材料 → 独立来源数（同一材料多来源只算 1；未知不瞎猜）

数据结构上明确区分（审计要求逐个可表达）：
  托管平台 platform_host ≠ 原始发布者 publisher ≠ 所属机构 organization ≠
  关联机构 related_organizations；原始材料 material ≠ 索引记录 index_record ≠
  镜像 mirror ≠ 转载 reprint ≠ 同一材料的另一版本 version_of ≠
  对其它材料的引用 citation —— 引用**只是关系边**，不改变材料身份（SIG-04）。
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from . import rules as R

# ---------------------------------------------------------------------------
# 1. 解析结果的数据结构
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OrganizationResolution:
    """机构解析结果。`rule` 记录**是因为哪条规则**得到这个键（可审计、可复算）。"""
    organization_id: str
    rule: str                      # binding | domain | name | alias_language | name_slug | domain_new | name_new
    status: str                    # confirmed | needs_review
    matched_on: str = ""           # 命中的域名/名称原文
    platform_host: str = ""        # 若首页是托管平台，记下平台域（平台≠机构）
    related_organization_ids: tuple[str, ...] = ()
    uncertain: bool = False
    evidence: str = ""

    def to_dict(self) -> dict:
        return {
            "organization_id": self.organization_id,
            "rule": self.rule,
            "status": self.status,
            "matched_on": self.matched_on,
            "platform_host": self.platform_host,
            "related_organization_ids": list(self.related_organization_ids),
            "uncertain": self.uncertain,
            "evidence": self.evidence,
        }


@dataclass(frozen=True)
class PublisherResolution:
    publisher_key: str
    organization_id: str | None
    publisher_name: str
    is_platform_hosted: bool
    platform_host: str = ""
    rule: str = ""


@dataclass(frozen=True)
class ReferenceClassification:
    """一个文献标识符的分类结果：`own`（本文自身）或 `cites`（正文引用他人）。"""
    identifier: str        # DOI:10.x/y | ARXIV:2601.12345
    kind: str              # DOI | ARXIV
    relation: str          # own | cites
    basis: str             # url | canonical_url | structured_metadata | header_metadata | body_citation
    confidence: float = 1.0

    def to_dict(self) -> dict:
        return {"identifier": self.identifier, "kind": self.kind, "relation": self.relation,
                "basis": self.basis, "confidence": self.confidence}


@dataclass(frozen=True)
class MaterialResolution:
    """材料身份。`relations` 是**边**（cites/version_of/…），不是身份的一部分。"""
    material_key: str
    kind: str                                    # DOI | ARXIV | REPRINT | PRESS_RELEASE | URL | TITLE_FINGERPRINT | UNKNOWN
    own_identifiers: tuple[str, ...] = ()
    cited_identifiers: tuple[str, ...] = ()
    relations: tuple[dict, ...] = ()
    uncertain: bool = False
    basis: str = ""

    def to_dict(self) -> dict:
        return {
            "material_key": self.material_key,
            "kind": self.kind,
            "own_identifiers": list(self.own_identifiers),
            "cited_identifiers": list(self.cited_identifiers),
            "relations": [dict(r) for r in self.relations],
            "uncertain": self.uncertain,
            "basis": self.basis,
        }


@dataclass(frozen=True)
class IndependenceResolution:
    """独立性口径：`independent=False` 的角色（索引/聚合/镜像/转载）不计独立来源。"""
    key: str                      # ORG:<id> / GROUP:<id> / UNCERTAIN:<fallback>
    organization_id: str | None
    publisher_role: str
    independent: bool
    basis: str
    uncertain: bool = False
    note: str = ""

    def to_dict(self) -> dict:
        return {"key": self.key, "organization_id": self.organization_id,
                "publisher_role": self.publisher_role, "independent": self.independent,
                "basis": self.basis, "uncertain": self.uncertain, "note": self.note}


# ---------------------------------------------------------------------------
# 2. 机构 / 发布主体
# ---------------------------------------------------------------------------


def _clean_name(value: str | None) -> str:
    return unicodedata.normalize("NFKC", value or "").strip()


def platform_host_of(homepage: str, *, rules: R.Rules | None = None) -> str:
    """首页若落在多租户平台主机上，返回该平台域（否则空串）。平台只是托管位置。"""
    r = rules or R.load()
    for cand in R.host_candidates(homepage or ""):
        if r.is_platform_domain(cand):
            return cand
    return ""


def _binding_hit(r: R.Rules, *, publisher_name: str, legal_name: str,
                 domains: Sequence[str]) -> dict | None:
    pn, ln = R.normalize_name(publisher_name), R.normalize_name(legal_name)
    for row in r.bindings:
        m = row["match"]
        if m.get("_publisher_name") and m["_publisher_name"] != pn:
            continue
        if m.get("_legal_name") and m["_legal_name"] != ln:
            continue
        if not m.get("_publisher_name") and not m.get("_legal_name"):
            continue
        if m.get("_domain") and m["_domain"] not in domains:
            continue
        if not m.get("_domain") and not (m.get("_publisher_name") or m.get("_legal_name")):
            continue
        return row
    return None


def resolve_organization(legal_name: str, homepage: str = "", *,
                         publisher_name: str | None = None,
                         extra_homepages: Iterable[str] = (),
                         rules: R.Rules | None = None) -> OrganizationResolution:
    """机构解析（唯一实现）。解析顺序是**审计结论**，不要调换：

      0. 人工裁决绑定（`organization_bindings`，只对规则无法唯一定位的行）；
      1. 域名：命中注册表里**唯一**机构声明的域名（含 extra_domains）→ 该机构。
         为什么域名优先：`loc.gov` 与 `congress.gov`、`op.europa.eu` 与
         `ted.europa.eu` 是同名 publisher 的不同机构行，只有域名能区分（禁止按名硬合并）。
      2. 名称：注册表 `names` → `aliases` 里的名称（唯一命中）；
      3. 平台域 / 无域名：名称 slug 键（平台域名**绝不**作为机构键）；
      4. 其余域名：域名键（新域名 → 新机构，并标 `uncertain`，需要人工确认是否同机构多域名）。
    """
    r = rules or R.load()
    legal = _clean_name(legal_name)
    pub = _clean_name(publisher_name) if publisher_name else ""
    homepages = [h for h in ([homepage] if homepage else []) + list(extra_homepages) if h]
    cands: list[str] = []
    for hp in homepages:
        for c in R.host_candidates(hp):
            if c not in cands:
                cands.append(c)

    # ---- 0) 人工裁决绑定
    hit = _binding_hit(r, publisher_name=pub or legal, legal_name=legal, domains=cands)
    if hit:
        org = r.org(hit["organization_id"])
        return OrganizationResolution(
            organization_id=hit["organization_id"], rule="binding", status=hit["status"],
            matched_on="%s|%s" % (pub or legal, hit["match"].get("_domain") or ""),
            platform_host=platform_host_of(homepage, rules=r) if homepage else "",
            related_organization_ids=tuple(
                o for o in ([org.parent_organization_id] if org and org.parent_organization_id else [])),
            uncertain=hit["status"] != "confirmed",
            evidence=hit["evidence"])

    # ---- 1) 域名
    for dom in cands:
        oid = r.domain_index.get(dom)
        if oid and not r.is_platform_domain(dom):
            org = r.org(oid)
            return OrganizationResolution(
                organization_id=oid, rule="domain", status=org.status if org else "confirmed",
                matched_on=dom, platform_host="",
                related_organization_ids=tuple(
                    o for o in ([org.parent_organization_id]
                                if org and org.parent_organization_id else [])),
                uncertain=(org.status != "confirmed") if org else False,
                evidence=(org.evidence if org else ""))

    # ---- 2) 名称（先一级 names，再二级 aliases，最后跨语言别名表）
    for raw_name in (pub, legal):
        key = R.normalize_name(raw_name)
        if not key:
            continue
        oid = r.name_index.get(key) or r.alias_index.get(key)
        if oid:
            org = r.org(oid)
            return OrganizationResolution(
                organization_id=oid, rule="name", status=org.status if org else "confirmed",
                matched_on=raw_name,
                platform_host=platform_host_of(homepage, rules=r) if homepage else "",
                uncertain=(org.status != "confirmed") if org else False,
                evidence=(org.evidence if org else ""))
        lang = r.language_aliases.get(key)
        if lang:
            oid = lang.get("organization_id") or ""
            if oid:
                return OrganizationResolution(
                    organization_id=oid, rule="alias_language",
                    status=str(lang.get("status") or "confirmed"), matched_on=raw_name,
                    platform_host=platform_host_of(homepage, rules=r) if homepage else "",
                    uncertain=False, evidence=str(lang.get("evidence") or ""))

    # ---- 3) 平台域 / 无域名 → 名称 slug 键（平台域名不作机构键）
    platform = platform_host_of(homepage, rules=r) if homepage else ""
    slug = R.organization_slug(pub or legal, r.legal_form_suffixes)
    if platform or not cands:
        if slug:
            oid = R.make_id("organization", slug)
            known = r.org(oid)
            return OrganizationResolution(
                organization_id=oid, rule="name_slug",
                status=known.status if known else "confirmed", matched_on=slug,
                platform_host=platform, uncertain=False,
                evidence=(known.evidence if known else
                          "平台域/无域名 → 名称 slug 键；平台（%s）不是机构" % (platform or "-")))
        if cands:
            return OrganizationResolution(
                organization_id=R.make_id("organization", cands[0]), rule="domain_new",
                status="needs_review", matched_on=cands[0], platform_host=platform,
                uncertain=True, evidence="无名称且首页是平台域，只能用域名兜底键")

    # ---- 4) 新域名 → 域名键（可能是同机构多域名的方向二失真，标 uncertain 待复核）
    if cands:
        dom = cands[0]
        return OrganizationResolution(
            organization_id=R.make_id("organization", dom), rule="domain_new",
            status="needs_review", matched_on=dom, uncertain=True,
            evidence="注册表未收录该域名：按域名键落库，需人工确认是否同机构多域名")

    # ---- 5) 兜底：名称 slug / 清洗后的名称（绝静默造 NULL）
    fallback = slug or re.sub(r"\s+", "", legal)
    return OrganizationResolution(
        organization_id=R.make_id("organization", fallback), rule="name_new",
        status="needs_review", matched_on=legal, uncertain=True,
        evidence="既无可用域名又未命中注册表，按名称 slug 兜底")


def resolve_publisher(name: str, homepage: str = "", *,
                      organization_id: str | None = None,
                      rules: R.Rules | None = None) -> PublisherResolution:
    """发布主体键：`make_id("publisher", 域名|名称, 名称)`。

    与 v0.6 保持一致（publisher 层不放宽也不收紧）：它表达"以什么名义发布"，
    机构归并交给 `resolve_organization`。平台主机在这里被记下（`is_platform_hosted`），
    因为"发布者是 GitHub 上的某个组织"与"发布者就是 GitHub"是两件事。
    """
    r = rules or R.load()
    nm = _clean_name(name)
    # 发布主体键沿用 v0.6 口径：registrable domain + 名称（这一层不动，避免把
    # "以什么名义发布"和"哪个机构"混成一个键；机构归并只在 resolve_organization 发生）
    dom = R.registrable_domain(R.host_of(homepage or "")) if homepage else ""
    platform = platform_host_of(homepage, rules=r) if homepage else ""
    key = R.make_id("publisher", dom or nm, nm)
    return PublisherResolution(publisher_key=key, organization_id=organization_id,
                               publisher_name=nm, is_platform_hosted=bool(platform),
                               platform_host=platform,
                               rule="domain+name" if dom else "name")


# ---------------------------------------------------------------------------
# 3. 材料身份与引用分类（SIG-04）
# ---------------------------------------------------------------------------

_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", re.I)
_ZENODO_REC_RE = re.compile(r"zenodo\.org/(?:records?|api/records)/(\d+)", re.I)
_ARXIV_RE = re.compile(r"\b(?:arxiv[:/\s]*|arxiv\.org/(?:abs|pdf|html)/)(\d{4}\.\d{4,5})(?:v\d+)?\b", re.I)

#: 公开别名（`events/source_identity.py` 等旧调用方按老名字引用这些正则）
DOI_RE = _DOI_RE
ZENODO_REC_RE = _ZENODO_REC_RE
ARXIV_RE = _ARXIV_RE

#: **自身**标识的文头元数据形态：只认"**带标签**的值"，或裸 doi.org / arxiv.org 链接。
#: 这就是 SIG-04 的修复点——正文前 450 字符里**不带标签**地出现别人的 DOI（例如
#: "We review prior work 10.1234/example and present a replication."）不再被当成自身 DOI；
#: 而 "DOI: 10.x" / "Indexed abstract (doi:10.x)" / "https://doi.org/10.x" 这类
#: 明确文头元数据仍然算本文自身标识（同论文多索引收录必须继续合并成 1 份材料）。
_OWN_HEADER_RES = (
    ("DOI", re.compile(r"\bdoi\s*[:：]\s*(10\.\d{4,9}/[^\s，。；、)）\"']+)", re.I)),
    ("DOI", re.compile(r"https?://(?:dx\.)?doi\.org/(10\.\d{4,9}/[^\s，。；、)）\"']+)", re.I)),
    ("ARXIV", re.compile(r"\barxiv(?:\s*id)?\s*[:：]\s*(\d{4}\.\d{4,5})(?:v\d+)?", re.I)),
    ("ARXIV", re.compile(r"https?://arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})", re.I)),
)

#: 文头（标题前/摘要前）允许的最大字符数，用于识别"明确的文头元数据"。
HEADER_CHARS = 450


def _norm_doi(raw: str) -> str:
    return raw.strip().lower().rstrip(".,;)]}，。；、）")


def own_identifier_from_url(url: str) -> tuple[str, str] | None:
    """URL 里**自身**的 DOI/arXiv（URL 是本文地址，不是引用）。"""
    if not url:
        return None
    m = _ZENODO_REC_RE.search(url)
    if m:
        return "DOI:10.5281/zenodo.%s" % m.group(1), "DOI"
    m = _DOI_RE.search(url)
    if m:
        return "DOI:" + _norm_doi(m.group(1)), "DOI"
    m = _ARXIV_RE.search(url)
    if m:
        return "ARXIV:" + m.group(1), "ARXIV"
    return None


def structured_identifier(meta: dict | None) -> tuple[str, str] | None:
    """结构化元数据里的自身标识（最可信：`meta.doi` / `meta.arxiv_id` / `meta.identifiers`）。"""
    if not isinstance(meta, dict):
        return None
    doi = str(meta.get("doi") or "").strip().lower().lstrip("doin:").rstrip(".")
    if doi.startswith("10."):
        return "DOI:" + _norm_doi(doi), "DOI"
    sid = str(meta.get("self_doi") or "").strip().lower()
    if sid.startswith("10."):
        return "DOI:" + _norm_doi(sid), "DOI"
    aid = str(meta.get("arxiv_id") or meta.get("arxiv") or "").strip()
    if aid:
        return "ARXIV:" + re.sub(r"^arxiv:", "", aid, flags=re.I), "ARXIV"
    return None


def header_identifier(body: str | None) -> tuple[str, str] | None:
    """正文**文头**（前 450 字符）里带标签的自身标识：`DOI: 10.x` / `doi.org/10.x` / `arXiv:2601.`。"""
    head = unicodedata.normalize("NFKC", (body or "")[:HEADER_CHARS])
    if not head.strip():
        return None
    for kind, rx in _OWN_HEADER_RES:
        m = rx.search(head)
        if m:
            value = m.group(1)
            if kind == "DOI":
                return "DOI:" + _norm_doi(value), "DOI"
            return "ARXIV:" + value, "ARXIV"
    return None


def cited_identifiers(body: str | None, *, exclude: Iterable[str] = ()) -> list[str]:
    """正文里**引用到的**文献标识符（关系边用；绝不当成自身标识）。"""
    text = body or ""
    skip = {x.upper() for x in exclude}
    out: list[str] = []
    for m in _DOI_RE.finditer(text):
        ident = "DOI:" + _norm_doi(m.group(1))
        if ident.upper() not in skip and ident not in out:
            out.append(ident)
    for m in _ARXIV_RE.finditer(text):
        ident = "ARXIV:" + m.group(1)
        if ident.upper() not in skip and ident not in out:
            out.append(ident)
    return out


def classify_reference(*, url: str | None = None, canonical_url: str | None = None,
                       meta: dict | None = None, body: str | None = None) -> list[ReferenceClassification]:
    """把一个页面/记录里出现的文献标识符**逐个**分类：`own` 还是 `cites`。

    优先级（审计结论）：结构化元数据 > URL/canonical URL > 文头标签 > 正文引用。
    """
    out: list[ReferenceClassification] = []
    seen: set[str] = set()

    def _add(ident: str, kind: str, relation: str, basis: str, conf: float) -> None:
        if ident in seen:
            return
        seen.add(ident)
        out.append(ReferenceClassification(identifier=ident, kind=kind, relation=relation,
                                           basis=basis, confidence=conf))

    st = structured_identifier(meta)
    if st:
        _add(st[0], st[1], "own", "structured_metadata", 1.0)
    for basis_name, value in (("canonical_url", canonical_url), ("url", url)):
        hit = own_identifier_from_url(value or "")
        if hit:
            _add(hit[0], hit[1], "own", basis_name, 0.95)
    hd = header_identifier(body)
    if hd:
        _add(hd[0], hd[1], "own", "header_metadata", 0.8)
    for ident in cited_identifiers(body, exclude=[x.identifier for x in out]):
        kind = ident.split(":", 1)[0]
        _add(ident, kind, "cites", "body_citation", 0.6)
    return out


def _norm_title(t: str | None) -> str:
    s = unicodedata.normalize("NFKC", t or "").lower()
    s = re.sub(r"[\s\u3000]+", " ", s)
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff ]+", "", s)
    return s.strip()


# 电头/通稿前缀剥离（与 v0.6.1 一致，保证历史 source_identity 键不漂移）
_EN_DATELINE_PREFIX_RE = re.compile(
    r"^\s*(?:FOR\s+IMMEDIATE\s+RELEASE|PRESS\s+RELEASE|NEWS\s+RELEASE|MEDIA\s+RELEASE)\s*[:\-—–|]*\s*",
    re.I,
)
_EN_WIRE_PREFIX_RE = re.compile(
    r"^\s*[A-Z][A-Za-z0-9\s,./()\-]{1,65}?"
    r"(?:"
    r"--\s*\([^)]{2,30}\)\s*--"
    r"|/\s*(?:PRNewswire|Business\s*Wire|GlobeNewswire|ACCESSWIRE)\s*/\s*[-—–]+"
    r"|\(\s*(?:Reuters|AP|Associated\s+Press|AFP|Bloomberg|Xinhua|Dow\s+Jones|PRNewswire|Business\s*Wire)\s*\)\s*[-—–:]+"
    r"|,\s*(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z.]*\s+\d{1,2}(?:,\s*\d{4})?(?:\s*\([^)]{2,25}\))?\s*[-—–:]+"
    r")\s*",
    re.I,
)
_ZH_DATELINE_PREFIX_RE = re.compile(
    r"^\s*(?:"
    r"【[^】]{1,30}(?:讯|消息|报道|通稿|电)】"
    r"|(?:新华社|中新社|中新网|人民日报|人民网|央视网|本报|证券时报|财联社)[^\n。！？；]{0,32}?(?:电|讯)"
    r"(?:\s*[（(][^)）]{1,30}[)）])?"
    r"|(?:来源|转载自|发布机构)\s*[:：][^\n|｜]{1,35}[|｜\n]"
    r")\s*[-—–:：]*\s*"
)
_PRESS_HINTS = re.compile(
    r"(press release|news release|for immediate release|media release|新闻稿|通稿|媒体通稿|"
    r"prnewswire|business\s*wire|globenewswire|accesswire|embargoed until|all rights reserved)",
    re.I,
)


def _strip_datelines(body: str | None) -> str:
    s = unicodedata.normalize("NFKC", body or "").strip()
    for _ in range(3):
        prev = s
        s = _EN_DATELINE_PREFIX_RE.sub("", s)
        s = _EN_WIRE_PREFIX_RE.sub("", s)
        s = _ZH_DATELINE_PREFIX_RE.sub("", s)
        if s == prev:
            break
    return s.strip()


def _normalized_lead_chars(body: str | None, limit: int = 350) -> str:
    stripped = _strip_datelines(body)
    alnum_cjk = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", stripped.lower())
    return alnum_cjk[:limit]


def _fingerprint(title: str | None, lead: str | None) -> str:
    base = _norm_title(title)[:120] + "|" + re.sub(r"\s+", " ", (lead or "")[:400]).lower()
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:24]


def resolve_material(*, url: str | None = None, canonical_url: str | None = None,
                     title: str | None = None, body: str | None = None,
                     meta: dict | None = None, published_date: str | None = None,
                     rules: R.Rules | None = None) -> MaterialResolution:
    """材料身份（唯一实现）。

    与 v0.6.1 的差别**只有一处**（SIG-04）：正文前 450 字符里的 DOI 不再自动算"自身 DOI"，
    必须是带标签的文头元数据；其余 DOI 一律变成 `cites` 关系边。这样"两篇独立评议引用
    同一篇论文"仍是 **2 份材料**，而"同一论文被两个索引收录"仍合并成 1 份。
    """
    refs = classify_reference(url=url, canonical_url=canonical_url, meta=meta, body=body)
    own = [x for x in refs if x.relation == "own"]
    cites = [x for x in refs if x.relation == "cites"]

    if own:
        # 同一种标识符里取置信度最高者（结构化元数据 > URL > 文头）
        best = sorted(own, key=lambda x: (-x.confidence, x.identifier))[0]
        key = best.identifier
        rels = [{"type": "cites", "target": c.identifier,
                 "confidence": c.confidence, "basis": c.basis} for c in cites]
        return MaterialResolution(
            material_key=key, kind=best.kind, own_identifiers=tuple(x.identifier for x in own),
            cited_identifiers=tuple(x.identifier for x in cites),
            relations=tuple(rels), uncertain=False, basis=best.basis)

    host = ""
    path = ""
    for u in (canonical_url, url):
        if not u:
            continue
        mm = re.match(r"https?://([^/]+)(/.*)?$", u)
        if mm:
            host = mm.group(1).lower().replace("www.", "")
            path = (mm.group(2) or "/").rstrip("/")
            break

    lead_norm = _normalized_lead_chars(body, limit=350)
    tris = {lead_norm[i:i + 3] for i in range(len(lead_norm) - 2)} if len(lead_norm) >= 3 else set()
    has_wire_or_press = bool(
        _PRESS_HINTS.search((body or "")[:1500])
        or _EN_WIRE_PREFIX_RE.search((body or "")[:200])
        or _ZH_DATELINE_PREFIX_RE.search((body or "")[:200])
        or host.startswith(("prnewswire", "businesswire", "globenewswire", "accesswire"))
    )
    rels = tuple({"type": "cites", "target": c.identifier, "confidence": c.confidence,
                  "basis": c.basis} for c in cites)

    if (has_wire_or_press and len(lead_norm) >= 40 and len(tris) >= 15) or (
            len(lead_norm) >= 60 and len(tris) >= 28):
        digest = hashlib.sha1(lead_norm.encode("utf-8")).hexdigest()[:24]
        return MaterialResolution(
            material_key="REPRINT:" + digest,
            kind=("PRESS_RELEASE" if has_wire_or_press else "REPRINT"),
            cited_identifiers=tuple(x.identifier for x in cites), relations=rels,
            basis="lead_fingerprint")

    lead = (body or "")[:400]
    if host and path and path not in ("/", ""):
        return MaterialResolution(
            material_key="URL:%s:%s" % (host, hashlib.sha1(path.encode("utf-8")).hexdigest()[:16]),
            kind="URL", cited_identifiers=tuple(x.identifier for x in cites), relations=rels,
            basis="url_path")
    if title:
        return MaterialResolution(
            material_key="TITLE:" + _fingerprint(title, lead), kind="TITLE_FINGERPRINT",
            cited_identifiers=tuple(x.identifier for x in cites), relations=rels,
            basis="title_fingerprint", uncertain=True)
    return MaterialResolution(material_key="UNKNOWN:0", kind="UNKNOWN", relations=rels,
                              basis="unknown", uncertain=True)


# ---------------------------------------------------------------------------
# 4. 独立性口径（ID-03）
# ---------------------------------------------------------------------------


def resolve_independence(*, organization_id: str | None = None,
                         publisher_role: str | None = None,
                         source_group_id: str | None = None,
                         material_key: str | None = None,
                         fallback_key: str | None = None,
                         rules: R.Rules | None = None) -> IndependenceResolution:
    """一条证据的独立性口径。

    规则（审计 ID-03）：
      * 只有 **原始机构 + 独立角色（primary/…) ** 才计为独立来源；
      * 索引/聚合/镜像/转载/转发角色（index/aggregator/mirror/syndication/republisher/manual）
        **不计**独立来源，退回它所在的分组键（同组只算一次）；
      * 机构未知时**不猜**成 primary：返回 `UNCERTAIN:` 键且 `independent=False`。
    """
    r = rules or R.load()
    role = (str(publisher_role or "").strip().lower()) or "unknown"
    if organization_id:
        if role in r.independent_roles():
            return IndependenceResolution(
                key="ORG:" + organization_id, organization_id=organization_id,
                publisher_role=role, independent=True, basis="organization+independent_role")
        if role in r.non_independent_roles():
            return IndependenceResolution(
                key="GROUP:" + (source_group_id or organization_id),
                organization_id=organization_id, publisher_role=role, independent=False,
                basis="non_independent_role", note="索引/聚合/镜像/转载角色不计独立来源")
        return IndependenceResolution(
            key="UNCERTAIN:" + (fallback_key or organization_id), organization_id=organization_id,
            publisher_role=role, independent=False, basis="unknown_role", uncertain=True,
            note="未知来源角色：保留不确定，不当作一手来源")
    return IndependenceResolution(
        key="UNCERTAIN:" + (fallback_key or material_key or "unknown"), organization_id=None,
        publisher_role=role, independent=False, basis="unknown_organization", uncertain=True,
        note="机构未知：保留不确定，不当作独立来源")


def count_independent(pairs: Iterable[tuple]) -> int:
    """`(material_key, 独立性)` 集合上的最大二分图匹配基数。

    右端元素可以是
      * `IndependenceResolution` —— **只有 `independent=True` 的才参与匹配**
        （索引/聚合/镜像/转载角色、未知角色都不增数，这是 ID-03 的口径）；
      * 字符串键（`ORG:…` / `LEGACY:…`）—— 调用方已自行判定，原样参与匹配。

    语义：同一材料（同 DOI / 同通稿 / 同 URL）无论多少来源都只算 1；
    同一机构（`ORG:` 键相同）无论多少材料也只算 1。
    """
    adj: dict[str, set[str]] = {}
    for item in pairs:
        m_key, right = item[0], item[1]
        if isinstance(right, IndependenceResolution):
            if not right.independent:
                continue
            r_key = right.key
        else:
            r_key = str(right)
        adj.setdefault(m_key, set()).add(r_key)
    if not adj:
        return 0

    match_right: dict[str, str] = {}

    def _dfs(m_node: str, visited: set[str]) -> bool:
        for r_node in adj.get(m_node, ()):
            if r_node in visited:
                continue
            visited.add(r_node)
            if r_node not in match_right or _dfs(match_right[r_node], visited):
                match_right[r_node] = m_node
                return True
        return False

    matched = 0
    for m_node in adj:
        if _dfs(m_node, set()):
            matched += 1
    return matched


def count_independent_organizations(records: Iterable[IndependenceResolution]) -> int:
    """独立**机构**数：`ORG:` 键去重（非独立角色/未知项不计入）。"""
    return len({r.key for r in records if r.independent})


def uncertainty_summary(records: Iterable[IndependenceResolution]) -> dict:
    recs = list(records)
    return {
        "total": len(recs),
        "independent": sum(1 for r in recs if r.independent),
        "non_independent": sum(1 for r in recs if not r.independent and not r.uncertain),
        "uncertain": sum(1 for r in recs if r.uncertain),
    }


def describe() -> dict:
    """当前生效规则的身份摘要（规则版本 + 哈希 + 条目数）。"""
    return R.describe()
