"""
events/source_identity.py —— 证据独立性与四维事件材料计数（v0.4.2 §7.4）

核心能力：
  1. `compute_identity`：识别同一原始材料（DOI / arXiv / 跨站通稿与通讯社电头转载 `REPRINT:<sha1>` / URL / 标题指纹）；
     即使站点不在 prnewswire/businesswire 名单中，只要剥离电头前缀（如 `BEIJING, Nov 28 (Reuters) -`、
     `新华社北京...电`）后的前 350 个规范化非空白字符一致且具备真实正文复杂度，即归入同一 `REPRINT:<sha1>`；
  2. `count_independent_sources_for_articles`：按「不同 `source_identity` × 不同 `pub_id`/根域名」二分图最大匹配
     计算真实独立支持源数（同 DOI 双镜像=1，同通稿多站转载=1，同机构多页面=1）；
  3. `compute_event_counts`：统一计算并持久化事件的 4 个维度计数：
       · `article_count`           —— 关联文章总数
       · `primary_material_count`  —— 不同 `source_identity`（原始材料）数
       · `independent_source_count`—— 跨不同 `source_identity` 组的不同发布机构/根域名数
       · `verified_evidence_count` —— 含 `EvidenceDiscovery.quote_verified==True` 或 S/A 一手核实主张的不同材料组数
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from urllib.parse import urlparse

from sqlalchemy import select

from ..db import raw_connect, session_scope
from ..models import Article

_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", re.I)
_ZENODO_REC_RE = re.compile(r"zenodo\.org/(?:records?|api/records)/(\d+)", re.I)
_ARXIV_RE = re.compile(r"\b(?:arxiv[:/\s]*|arxiv\.org/(?:abs|pdf|html)/)(\d{4}\.\d{4,5})(?:v\d+)?\b", re.I)
_ISSN_RE = re.compile(r"\b(\d{4}-\d{3}[\dXx])\b")
_PRESS_HINTS = re.compile(
    r"(press release|news release|for immediate release|media release|新闻稿|通稿|媒体通稿|"
    r"prnewswire|business\s*wire|globenewswire|accesswire|embargoed until|all rights reserved)",
    re.I,
)

# 剥离常见英文/中文通讯社与新闻稿电头前缀，使跨站转载正文首段对齐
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
    if parts[-1] in ("org", "edu", "gov", "mil", "int") and len(parts) == 3 and parts[0] not in _GENERIC_SUBDOMAINS:
        return ".".join(parts)
    return tail2


def _norm_title(t: str | None) -> str:
    s = unicodedata.normalize("NFKC", t or "").lower()
    s = re.sub(r"[\s\u3000]+", " ", s)
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff ]+", "", s)
    return s.strip()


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


def compute_identity(
    *,
    article_id: int,
    url: str | None,
    title: str | None,
    body: str | None,
    canonical_url: str | None = None,
    meta: dict | None = None,
) -> tuple[str, str]:
    """返回 `(source_identity, source_identity_kind)`。"""
    # 1) 优先从 URL / canonical_url / 标题 / 结构化 meta 提取自身编号（防止误抓正文参考文献里的他人 DOI！）
    header_text = " ".join([(url or ""), (canonical_url or ""), (title or "")])
    mz = _ZENODO_REC_RE.search(header_text)
    if mz:
        return f"DOI:10.5281/zenodo.{mz.group(1)}", "DOI"
    m = _DOI_RE.search(header_text)
    if m:
        return "DOI:" + m.group(1).lower().rstrip(".,;)"), "DOI"
    m = _ARXIV_RE.search(header_text)
    if m:
        return "ARXIV:" + m.group(1), "ARXIV"
    if meta and isinstance(meta, dict):
        doi = str(meta.get("doi") or "").strip().lower().rstrip(".")
        if doi.startswith("10."):
            return "DOI:" + doi, "DOI"
        aid = str(meta.get("arxiv_id") or "").strip()
        if aid:
            return "ARXIV:" + aid, "ARXIV"
    # 2) 仅在正文前 450 字符（文头元数据区，不含后文引用）查找自身 DOI / arXiv
    lead_meta = (body or "")[:450]
    m = _DOI_RE.search(lead_meta)
    if m:
        return "DOI:" + m.group(1).lower().rstrip(".,;)"), "DOI"
    m = _ARXIV_RE.search(lead_meta)
    if m:
        return "ARXIV:" + m.group(1), "ARXIV"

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

    # 跨站通稿 / 通讯社转载识别：剥离电头后的前 350 个规范化非空白字符指纹
    # 同时校验字符三元组多样性（排除测试中 "正文..."*60 / "body "*100 等低熵占位串误碰）
    lead_norm = _normalized_lead_chars(body, limit=350)
    tris = {lead_norm[i:i + 3] for i in range(len(lead_norm) - 2)} if len(lead_norm) >= 3 else set()
    has_wire_or_press = bool(
        _PRESS_HINTS.search((body or "")[:1500])
        or _EN_WIRE_PREFIX_RE.search((body or "")[:200])
        or _ZH_DATELINE_PREFIX_RE.search((body or "")[:200])
        or host.startswith(("prnewswire", "businesswire", "globenewswire", "accesswire"))
    )
    if (has_wire_or_press and len(lead_norm) >= 40 and len(tris) >= 15) or (
        len(lead_norm) >= 60 and len(tris) >= 28
    ):
        digest = hashlib.sha1(lead_norm.encode("utf-8")).hexdigest()[:24]
        return "REPRINT:" + digest, ("PRESS_RELEASE" if has_wire_or_press else "REPRINT")

    lead = (body or "")[:400]
    if host and path and path not in ("/", ""):
        return "URL:%s:%s" % (host, hashlib.sha1(path.encode("utf-8")).hexdigest()[:16]), "URL"
    if title:
        return "TITLE:" + _fingerprint(title, lead), "TITLE_FINGERPRINT"
    return "UNKNOWN:%d" % article_id, "UNKNOWN"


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


def publisher_key_of(article: Article) -> str:
    if article.pub_id:
        return f"PUB:{article.pub_id}"
    dom = root_domain_of(article.canonical_url or article.original_url)
    if dom:
        return f"DOM:{dom}"
    meta = article.source_metadata if isinstance(article.source_metadata, dict) else {}
    s_pub = str(meta.get("search_publisher") or "").strip().lower()
    if s_pub:
        return f"NAME:{s_pub}"
    return f"AID:{article.article_id}"


def _max_bipartite_matching(pairs: list[tuple[str, str]]) -> int:
    """计算 `(material_key, publisher_key)` 集合上的最大二分图匹配基数：
      · 任一独立来源链最多占用 1 个 `source_identity` 组，且最多占用 1 个发布机构/根域名；
      · 严格满足：同 DOI 双站=1、同通稿多站=1、同机构多文=1、双源双机构=2。
    """
    if not pairs:
        return 0
    adj: dict[str, set[str]] = {}
    for m_key, p_key in pairs:
        adj.setdefault(m_key, set()).add(p_key)

    match_pub: dict[str, str] = {}

    def _dfs(m_node: str, visited: set[str]) -> bool:
        for p_node in adj.get(m_node, ()):
            if p_node in visited:
                continue
            visited.add(p_node)
            if p_node not in match_pub or _dfs(match_pub[p_node], visited):
                match_pub[p_node] = m_node
                return True
        return False

    matched = 0
    for m_node in adj:
        if _dfs(m_node, set()):
            matched += 1
    return matched


def count_independent_sources_for_articles(article_ids: list[int], *, session=None) -> int:
    """给定一组 `support_article_ids`，计算其真实独立来源数（绝不用 `len(article_ids)`）。"""
    clean_ids = []
    for x in (article_ids or []):
        try:
            v = int(x)
            if v not in clean_ids:
                clean_ids.append(v)
        except Exception:  # noqa: BLE001
            continue
    if not clean_ids:
        return 0

    def _calc(s) -> int:
        pairs: list[tuple[str, str]] = []
        for aid in clean_ids:
            a = s.get(Article, aid)
            if a is None:
                continue
            pairs.append((material_key_of(a), publisher_key_of(a)))
        return _max_bipartite_matching(pairs)

    if session is not None:
        return _calc(session)
    with session_scope() as s:
        return _calc(s)


def compute_event_counts(event_id: str, *, persist: bool = True, session=None) -> dict:
    """计算并（可选）写回事件的四维证据统计：
      1. `article_count`
      2. `primary_material_count`
      3. `independent_source_count`
      4. `verified_evidence_count`
    """
    from ..event_models import Event, EventArticle, EventClaim
    from ..research_models import EvidenceDiscovery

    def _run(s) -> dict:
        e = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e is None:
            return {
                "article_count": 0,
                "primary_material_count": 0,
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
        verified_ed_aids = {int(ed.article_id) for ed in ed_rows if ed.article_id is not None}

        claim_rows = list(
            s.execute(select(EventClaim).where(EventClaim.event_id == event_id)).scalars().all()
        )
        verified_claim_aids: set[int] = set()
        for c in claim_rows:
            if c.claim_kind in ("PLAN", "OPINION"):
                continue
            if c.status in ("DIRECTLY_SUPPORTED", "CORROBORATED"):
                for aid in (c.support_article_ids or []):
                    try:
                        verified_claim_aids.add(int(aid))
                    except Exception:  # noqa: BLE001
                        continue

        total_articles = 0
        materials: set[str] = set()
        pairs: list[tuple[str, str]] = []
        verified_materials: set[str] = set()

        for ea in ea_rows:
            a = s.get(Article, ea.article_id)
            if a is None:
                continue
            total_articles += 1
            m_key = material_key_of(a)
            p_key = publisher_key_of(a)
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
            materials.add(m_key)
            pairs.append((m_key, p_key))

            has_ed_verified = a.article_id in verified_ed_aids
            has_tier_sa_claim = (
                a.article_id in verified_claim_aids
                and (
                    (a.value_tier or "") in ("S", "A")
                    or (a.source_tier or "") == "L1"
                    or (ea.relation_type or "") == "PRIMARY"
                )
            )
            if has_ed_verified or has_tier_sa_claim:
                verified_materials.add(m_key)

        ind_sources = _max_bipartite_matching(pairs)
        res = {
            "article_count": total_articles,
            "primary_material_count": len(materials),
            "independent_source_count": ind_sources,
            "verified_evidence_count": len(verified_materials),
        }
        if persist:
            e.article_count = res["article_count"]
            e.primary_material_count = res["primary_material_count"]
            e.independent_source_count = res["independent_source_count"]
            e.verified_evidence_count = res["verified_evidence_count"]
        return res

    if session is not None:
        return _run(session)
    with session_scope() as s:
        return _run(s)


def assign_identity(article_id: int) -> dict:
    """计算并写回一篇文章的 source_identity（幂等，已有则跳过）"""
    with session_scope() as s:
        a = s.get(Article, article_id)
        if a is None:
            return {"ok": False, "error": "NOT_FOUND"}
        if a.source_identity:
            return {"ok": True, "skipped": True, "identity": a.source_identity,
                    "kind": a.source_identity_kind}
        ident, kind = compute_identity(
            article_id=article_id, url=a.original_url, title=a.original_title,
            body=a.clean_content, canonical_url=a.canonical_url,
            meta=(a.source_metadata if isinstance(a.source_metadata, dict) else None))
        a.source_identity = ident
        a.source_identity_kind = kind
        return {"ok": True, "identity": ident, "kind": kind}


def backfill(limit: int = 0) -> dict:
    """给历史文章补 source_identity"""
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
            "identities": c["primary_material_count"],
            "publishers": c["independent_source_count"],
            **c,
        }
    con = raw_connect()
    try:
        eids = [r[0] for r in con.execute("SELECT DISTINCT event_id FROM event_articles").fetchall()]
    finally:
        con.close()
    return {"events": [independence_stats(eid) for eid in eids]}
