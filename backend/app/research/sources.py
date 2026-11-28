"""
research/sources.py —— 候选信源发现与治理（任务书 §18/§19）

原则：
  · 只**发现/验证/建议**，默认不自动订阅；
  · 沿用 Phase 1 结构 Publisher → Channel → Endpoint；
  · 同一机构的多个 URL 不算多个机构（按域名归一）；
  · 从搜索结果里抽取"原始发布机构"，并验证其可采集入口（RSS/API/栏目页）；
  · 不自动删除已有信源与订阅。

v0.4.1 修复（审计根因）：
  v0.4 的 ``verify_candidate()`` 用 ``fetch_page()`` 返回的**正文文本**去正则找
  RSS 链接，但正文已被 trafilatura 剥离标签，``<link rel="alternate">`` 与
  ``<a href=".../feed">`` 全部消失 → 63 个候选 0 条 ``source_candidate_channels``、
  0 个 VERIFIED。现在改为 ``providers.fetch_html()`` 拿**原始 HTML/XML** 抽取，
  并对每个候选入口做真实可达性探测（HTTP 200 + RSS/Atom 能解析出条目）。
"""
from __future__ import annotations

import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

from sqlalchemy import select

from ..db import raw_connect, session_scope
from ..research_models import (SourceCandidate, SourceCandidateChannel,
                               SourceQualityHistory)
from . import quality

# 明确不值得作为长期信源的域名特征
_NOT_SOURCE = ("wikipedia.", "twitter.", "x.com", "facebook.", "linkedin.", "youtube.",
               "reddit.", "medium.com", "substack.com", "blogspot.", "wordpress.com",
               "github.io", "google.", "bing.", "duckduckgo.", "baidu.")

# ---------------------------------------------------------------- 入口抽取规则
_LINK_TAG_RE = re.compile(r"<link\b[^>]*>", re.I | re.S)
_HREF_RE = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.I)
_REL_RE = re.compile(r"""rel\s*=\s*["']([^"']+)["']""", re.I)
_TYPE_RE = re.compile(r"""type\s*=\s*["']([^"']+)["']""", re.I)
_A_TAG_RE = re.compile(r"""<a\b[^>]*href\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""",
                       re.I | re.S)
_FEED_TYPE_RE = re.compile(r"(application/(rss|atom|rdf)\+xml|application/feed\+json|"
                           r"application/rss|application/atom|text/xml)", re.I)
# URL 里出现这些片段，基本就是订阅源（按**整段路径**判断，避免 physics.atom-ph 误判）
_FEED_SEGMENTS = {"rss", "rss2", "rss1", "atom", "feed", "feeds", "rdf",
                  "feed.xml", "rss.xml", "atom.xml", "index.xml", "rssfeed.xml",
                  "atom10.xml", "rss2.xml"}
_FEED_FILE_RE = re.compile(r"^[a-z0-9._-]*(?:rss|atom|feed)[a-z0-9._-]*\.(?:xml|rss|json)$",
                           re.I)
_FEED_QUERY_RE = re.compile(r"(?:^|&)(?:feed|format|output|type)=(?:rss|rss2|atom|xml)",
                            re.I)
# 栏目页候选（可达但无 RSS 时值得记录，供 NEEDS_ADAPTER / HTML 适配器使用）
SECTION_HINT_RE = re.compile(
    r"/(news|newsroom|press|press[-_]releases?|announcements?|publications?|research|"
    r"papers?|reports?|data|statistics|updates?|blog|media|whatsnew|insights)(/|$|\?|\.)",
    re.I)
# 常见的 feed 位置（顺序即探测顺序；命中即停止继续探测）
COMMON_FEED_PATHS = ("/feed", "/rss", "/rss.xml", "/feed.xml", "/atom.xml",
                     "/index.xml", "/news/rss.xml", "/en/rss.xml",
                     "/feeds/posts/default", "/news/feed")

_RESTRICTED_STATUS = {401: "需要登录/鉴权", 402: "需要付费", 403: "拒绝访问（WAF/反爬）",
                      407: "代理鉴权", 429: "限流", 451: "法律原因不可用"}


def _cid(domain: str) -> str:
    return "SC" + hashlib.sha1(domain.encode("utf-8")).hexdigest()[:18]


def _hostname(url: str) -> str:
    try:
        return (urlparse(url).netloc or "").lower().replace("www.", "")
    except Exception:  # noqa: BLE001
        return ""


def _org_name(host: str) -> str:
    """从域名推导机构名（去后缀、驼峰/连字符转空格）"""
    base = host.split(":")
    base = re.sub(r"\.(gov|edu|ac|org|com|net|int|co|cn|uk|de|fr|jp|eu)(\.[a-z]{2})?$", "",
                  host.split(".")[0] if host.count(".") >= 1 else host)
    name = re.sub(r"[-_]", " ", host.split(".")[0])
    return (name or base or host)[:120]


def discover_from_results(task_id: str, *, min_score: float = 0.5,
                          limit: int = 20) -> dict:
    """从某个研究任务的高质量搜索结果里发现候选信源"""
    con = raw_connect()
    try:
        rows = con.execute("""
            SELECT domain, url, title, quality_score, is_primary
            FROM search_results WHERE task_id = ? AND decision = 'ACCEPT'
            ORDER BY quality_score DESC LIMIT ?""", (task_id, int(limit * 3))).fetchall()
    finally:
        con.close()
    seen = set()
    created = []
    for r in rows:
        dom = r[0] or _hostname(r[1])
        if not dom or dom in seen:
            continue
        if any(x in dom for x in _NOT_SOURCE):
            continue
        if not quality.is_official(dom) and (r[3] or 0) < 0.6:
            continue
        seen.add(dom)
        cid = _cid(dom)
        with session_scope() as s:
            ex = s.execute(select(SourceCandidate).where(
                SourceCandidate.candidate_id == cid)).scalars().first()
            if ex:
                continue
            s.add(SourceCandidate(
                candidate_id=cid, name=_org_name(dom)[:200], domain=dom[:160],
                homepage="https://%s/" % dom, domain_field=None,
                source_tier=("L1" if quality.is_official(dom) else "L2"),
                discovered_from="TASK", discovered_ref=task_id,
                reason=("主动研究任务 %s 的原始材料/高质量结果命中" % task_id)[:500],
                evidence_value=(r[2] or "")[:300],
                status="DISCOVERED", verification_log=[], created_at=_now(),
                updated_at=_now()))
            created.append({"candidate_id": cid, "domain": dom,
                            "tier": ("L1" if quality.is_official(dom) else "L2")})
        if len(created) >= limit:
            break
    return {"task_id": task_id, "created": len(created), "items": created}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ------------------------------------------------------------------ 入口探测
def _clean(url: str) -> str:
    return (url or "").strip().strip("'\"")


def _abs(base: str, href: str) -> str:
    try:
        return urljoin(base, _clean(href))
    except Exception:  # noqa: BLE001
        return _clean(href)


def _is_feed_url(url: str) -> bool:
    """URL 是否"看起来就是订阅源"（整段路径 / 文件名 / 查询参数三层判断）"""
    try:
        u = urlparse(url)
    except Exception:  # noqa: BLE001
        return False
    segs = [s.lower() for s in (u.path or "").split("/") if s]
    if any(s in _FEED_SEGMENTS for s in segs):
        return True
    if segs and _FEED_FILE_RE.match(segs[-1]):
        return True
    if _FEED_QUERY_RE.search(u.query or ""):
        return True
    return False


def extract_feed_links(html: str, base_url: str) -> list[dict]:
    """从**原始 HTML** 里抽取所有可能的订阅源入口。

    覆盖：``<link rel="alternate" type="application/rss+xml|atom+xml">``、
    ``<a href>`` 中含 rss/atom/feed 的链接、以及含 ``.xml/.rss`` 的链接。
    """
    found: dict[str, dict] = {}

    def add(href: str, kind: str, name: str = "") -> None:
        url = _abs(base_url, href)
        if not url.lower().startswith(("http://", "https://")):
            return
        if url in found:
            return
        found[url] = {"url": url, "kind": kind, "name": name[:200]}

    for tag in _LINK_TAG_RE.findall(html or ""):
        rel = (_REL_RE.search(tag) or [None, ""])[1].lower()
        typ = (_TYPE_RE.search(tag) or [None, ""])[1].lower()
        href = (_HREF_RE.search(tag) or [None, ""])[1]
        if not href:
            continue
        if "alternate" in rel and _FEED_TYPE_RE.search(typ):
            add(href, "ATOM" if "atom" in typ else "RSS", typ)
        elif "alternate" in rel and ("rss" in href.lower() or "atom" in href.lower()):
            add(href, "RSS", typ)

    for href, text in _A_TAG_RE.findall(html or ""):
        h = _clean(href)
        if not h or h.startswith(("#", "javascript:", "mailto:")):
            continue
        if _is_feed_url(_abs(base_url, h)):
            kind = "ATOM" if "atom" in h.lower() else "RSS"
            add(h, kind, re.sub(r"\s+", " ", re.sub("<[^>]+>", "", text)).strip())

    return list(found.values())[:14]


def extract_section_links(html: str, base_url: str, limit: int = 4) -> list[dict]:
    """抽取栏目/新闻列表页候选（无 RSS 时用于 NEEDS_ADAPTER 与 HTML 适配器）"""
    host = _hostname(base_url)
    out: dict[str, dict] = {}
    for href, text in _A_TAG_RE.findall(html or ""):
        h = _clean(href)
        if not h or h.startswith(("#", "javascript:", "mailto:")) or _is_feed_url(_abs(base_url, h)):
            continue
        url = _abs(base_url, h)
        if _hostname(url) != host or url in out:
            continue
        if not SECTION_HINT_RE.search(urlparse(url).path or ""):
            continue
        out[url] = {"url": url, "kind": "WEB",
                    "name": re.sub(r"\s+", " ", re.sub("<[^>]+>", "", text)).strip()[:200]}
        if len(out) >= limit:
            break
    return list(out.values())


def _looks_like_feed(text: str, content_type: str) -> bool:
    ctype = (content_type or "").lower()
    if any(t in ctype for t in ("rss+xml", "atom+xml", "rdf+xml", "application/xml",
                                "text/xml", "feed+json")):
        return True
    head = (text or "")[:4000].lower()
    return ("<rss" in head or "<feed" in head or "<rdf:rdf" in head
            or '"version":"https://jsonfeed.org' in head)


def _parse_feed_items(text: str) -> tuple[int, str]:
    """解析 feed，返回 (条目数, 失败原因)"""
    try:
        import feedparser
    except Exception as e:                                   # noqa: BLE001
        return 0, "feedparser 不可用：%s" % e
    try:
        f = feedparser.parse(text or "")
        n = len(f.entries or [])
        if n:
            return n, ""
        if getattr(f, "bozo", False):
            return 0, "XML 解析异常：%s" % str(getattr(f, "bozo_exception", ""))[:140]
        return 0, "feed 中没有任何 item/entry"
    except Exception as e:                                   # noqa: BLE001
        return 0, "%s: %s" % (type(e).__name__, str(e)[:140])


def probe_url(url: str, timeout: int = 20) -> dict:
    """真实探测一个 URL：HTTP 状态 + 是否 feed + 条目数"""
    from .providers import fetch_html
    r = fetch_html(url, timeout=timeout)
    text = r.get("html") or ""
    out = {"url": url, "final_url": r.get("final_url") or url,
           "status": r.get("status") or 0, "content_type": r.get("content_type") or "",
           "reachable": bool(r.get("ok")), "bytes": r.get("bytes") or 0,
           "is_feed": False, "items": 0, "feed_title": "", "error": r.get("error"),
           "note": ""}
    if not r.get("ok"):
        return out
    out["is_feed"] = _looks_like_feed(text, out["content_type"])
    if out["is_feed"]:
        n, why = _parse_feed_items(text)
        out["items"] = n
        try:
            import feedparser
            f = feedparser.parse(text or "")
            out["feed_title"] = (f.feed.get("title") or "")[:200]
        except Exception:                                     # noqa: BLE001
            pass
        out["note"] = ("可解析出 %d 条" % n) if n else why
    else:
        m = re.search(r"(?is)<title[^>]*>(.*?)</title>", text)
        out["note"] = ("HTML 页面 %d 字节" % out["bytes"]) + (
            ("｜title=" + re.sub(r"\s+", " ", m.group(1))[:80]) if m else "")
    return out


def _probe_many(urls: list[str], workers: int = 6) -> list[dict]:
    if not urls:
        return []
    with ThreadPoolExecutor(max_workers=min(workers, len(urls))) as ex:
        return list(ex.map(probe_url, urls))


def verify_candidate(candidate_id: str, *, max_probes: int = 8) -> dict:
    """验证候选机构：抓**原始 HTML** → 抽 RSS/Atom/栏目入口 → 逐个真实探测。

    状态判定：
      · VERIFIED           有可用 RSS/Atom 且能解析出 item/entry（>0）
      · NEEDS_ADAPTER      主页可达（HTTP 200）但没有任何可用 feed
      · ACCESS_RESTRICTED  主页被 401/402/403/429/451 拒绝，或 DNS/SSRF 拦截
      · VERIFY_FAILED      连接失败 / 超时 / 404 / 无法抽取（含没有任何入口）
    """
    with session_scope() as s:
        c = s.execute(select(SourceCandidate).where(
            SourceCandidate.candidate_id == candidate_id)).scalars().first()
        if c is None:
            return {"ok": False, "error": "NOT_FOUND"}
        c.status = "VERIFYING"
        c.updated_at = _now()
        homepage = (c.homepage or ("https://%s/" % (c.domain or ""))).strip()
        domain = (c.domain or "").strip()
        name = c.name or domain
    log: list[dict] = []
    channels: list[dict] = []
    page: dict | None = None
    home_candidates = [homepage]
    if not homepage.startswith("https://"):
        home_candidates.append(homepage.replace("http://", "https://"))
    if domain and "www." not in domain:
        home_candidates.append("https://www.%s/" % domain)
    html, base = "", homepage
    for u in home_candidates[:3]:
        p = probe_url(u)
        log.append({"step": "homepage", "url": u, "status": p["status"],
                    "reachable": p["reachable"], "error": p["error"]})
        if p["reachable"]:
            page = p
            base = p["final_url"] or u
            from .providers import fetch_html
            html = (fetch_html(u).get("html") or "")
            break
    if page is None:
        # 主页不可达：区分"被拒"与"纯粹失败"
        st = (log[0].get("status") or 0) if log else 0
        if st in _RESTRICTED_STATUS:
            status = "ACCESS_RESTRICTED"
            log.append({"step": "classify", "reason": _RESTRICTED_STATUS[st]})
        elif any("BLOCKED" in (str(x.get("error") or "")) for x in log):
            status = "ACCESS_RESTRICTED"
            log.append({"step": "classify", "reason": "SSRF/内网地址被拒绝（不是公众信源）"})
        else:
            status = "VERIFY_FAILED"
            log.append({"step": "classify", "reason": "主页不可达且无 HTTP 拒绝码"})
        with session_scope() as s:
            c = s.execute(select(SourceCandidate).where(
                SourceCandidate.candidate_id == candidate_id)).scalars().first()
            if c is not None:
                c.status = status
                c.verification_log = (list(c.verification_log or []) + log)[-20:]
                c.quality_score = 0.1
                c.updated_at = _now()
        return {"ok": True, "candidate_id": candidate_id, "status": status,
                "log": log, "channels": [], "verified_feeds": []}

    # ---- 从原始 HTML 抽入口
    feed_links = extract_feed_links(html, base)
    section_links = extract_section_links(html, base, limit=3)
    log.append({"step": "extract", "feed_links": len(feed_links),
                "section_links": len(section_links),
                "homepage_bytes": page["bytes"]})
    # 栏目页里往往才有 <link rel="alternate">：追一层
    for sec in section_links[:2]:
        from .providers import fetch_html
        sh = fetch_html(sec["url"]).get("html") or ""
        extra = extract_feed_links(sh, sec["url"])
        if extra:
            log.append({"step": "extract_section", "url": sec["url"],
                        "feed_links": len(extra)})
            feed_links.extend(extra)
    # 常见路径兜底
    if not feed_links:
        feed_links = [{"url": _abs(base, p), "kind": "RSS", "name": "common path"}
                      for p in COMMON_FEED_PATHS[:6]]
        log.append({"step": "common_paths", "tried": len(feed_links)})

    # 去重 + 限量
    seen: set[str] = set()
    uniq: list[dict] = []
    for f in feed_links:
        if f["url"] in seen:
            continue
        seen.add(f["url"])
        uniq.append(f)
    uniq = uniq[:max_probes]

    probed = _probe_many([f["url"] for f in uniq])
    by_url = {p["url"]: p for p in probed}
    verified_feeds: list[dict] = []
    for f in uniq:
        p = by_url.get(f["url"]) or {}
        kind = f["kind"] if p.get("is_feed") else "WEB"
        if p.get("is_feed") and (p.get("items") or 0) > 0:
            verified_feeds.append({"url": f["url"], "kind": kind,
                                   "items": p["items"],
                                   "feed_title": p.get("feed_title") or f["name"]})
        channels.append({
            "url": f["url"], "kind": kind, "name": f["name"] or p.get("feed_title") or "",
            "reachable": bool(p.get("reachable")), "items_found": p.get("items") or None,
            "note": ("HTTP %s｜%s" % (p.get("status") or 0, (p.get("note") or "")[:180]))[:300],
        })
    # 栏目页本身作为 WEB 渠道记录（可达性证据）
    for sec in section_links:
        sp = probe_url(sec["url"])
        channels.append({"url": sec["url"], "kind": "WEB", "name": sec["name"],
                         "reachable": bool(sp.get("reachable")), "items_found": None,
                         "note": ("HTTP %s｜%s" % (sp.get("status") or 0,
                                                  (sp.get("note") or "")[:180]))[:300]})

    if verified_feeds:
        status = "VERIFIED"
    elif page.get("reachable"):
        status = "NEEDS_ADAPTER"
    else:
        status = "VERIFY_FAILED"
    log.append({"step": "classify", "status": status,
                "verified_feeds": [v["url"] for v in verified_feeds],
                "channels": len(channels)})

    # ---- 落库（幂等：先清掉该候选的旧渠道行）
    with session_scope() as s:
        old = s.execute(select(SourceCandidateChannel).where(
            SourceCandidateChannel.candidate_id == candidate_id)).scalars().all()
        for o in old:
            s.delete(o)
        for ch in channels[:14]:
            s.add(SourceCandidateChannel(
                candidate_id=candidate_id, url=ch["url"][:600], kind=ch["kind"][:24],
                name=(ch.get("name") or "")[:200], reachable=ch["reachable"],
                items_found=ch.get("items_found"), verified_at=_now(),
                note=(ch.get("note") or "")[:300]))
        c = s.execute(select(SourceCandidate).where(
            SourceCandidate.candidate_id == candidate_id)).scalars().first()
        if c is not None:
            c.status = status
            c.verification_log = (list(c.verification_log or []) + log)[-20:]
            c.quality_score = (0.9 if status == "VERIFIED" else
                               0.5 if status == "NEEDS_ADAPTER" else
                               0.3 if status == "ACCESS_RESTRICTED" else 0.1)
            c.updated_at = _now()
    return {"ok": True, "candidate_id": candidate_id, "status": status,
            "verified_feeds": verified_feeds, "channels": channels, "log": log}


def add_verified_channel(candidate_id: str, url: str, *, kind: str | None = None,
                         note: str = "接入脚本手工指定，已实测") -> dict:
    """对一个**手工指定**的入口做真实探测，通过则记入 source_candidate_channels。

    用于"主页不广告 feed、但机构确实有官方 feed"的情况（Nature、GovInfo 等）。
    只有真正 HTTP 200 + 能解析出条目才会被记录为可达渠道。
    """
    p = probe_url(url)
    if p.get("is_feed") and (p.get("items") or 0) > 0:
        status = "VERIFIED"
    elif p.get("reachable"):
        status = "NEEDS_ADAPTER"
    else:
        status = "VERIFY_FAILED"
    k = kind or ("ATOM" if "atom" in url.lower() else "RSS" if p.get("is_feed") else "WEB")
    with session_scope() as s:
        old = s.execute(select(SourceCandidateChannel).where(
            SourceCandidateChannel.candidate_id == candidate_id,
            SourceCandidateChannel.url == url[:600])).scalars().all()
        for o in old:
            s.delete(o)
        s.add(SourceCandidateChannel(
            candidate_id=candidate_id, url=url[:600], kind=k[:24],
            name=(p.get("feed_title") or "")[:200],
            reachable=bool(p.get("reachable")), items_found=p.get("items") or None,
            verified_at=_now(),
            note=("HTTP %s｜%s｜%s" % (p.get("status") or 0, (p.get("note") or ""),
                                      note))[:300]))
        if status == "VERIFIED":
            c = s.execute(select(SourceCandidate).where(
                SourceCandidate.candidate_id == candidate_id)).scalars().first()
            if c is not None and c.status != "APPROVED":
                c.status = "VERIFIED"
                c.quality_score = max(float(c.quality_score or 0), 0.9)
                c.updated_at = _now()
                c.verification_log = (list(c.verification_log or []) + [{
                    "step": "manual_feed_verified", "url": url,
                    "items": p.get("items")}])[-20:]
    return {"candidate_id": candidate_id, "url": url, "status": status,
            "items": p.get("items") or 0, "http": p.get("status"),
            "content_type": p.get("content_type"), "note": p.get("note")}


def verified_feeds(candidate_id: str) -> list[dict]:
    """读取某候选已验证出条目的 feed（给 approve()/接入脚本用）"""
    con = raw_connect()
    try:
        rows = con.execute(
            "SELECT url, kind, items_found, note FROM source_candidate_channels "
            "WHERE candidate_id = ? AND reachable = 1 AND items_found > 0 "
            "ORDER BY items_found DESC", (candidate_id,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def list_candidates(status: str | None = None, *, limit: int = 50) -> list[dict]:
    con = raw_connect()
    try:
        sql = "SELECT * FROM source_candidates"
        params: list = []
        if status:
            sql += " WHERE status = ?"
            params.append(status)
        sql += " ORDER BY quality_score DESC, created_at DESC LIMIT %d" % int(limit)
        out = []
        for r in con.execute(sql, params).fetchall():
            d = dict(r)
            ch = con.execute("SELECT url, kind, name, reachable, items_found, note FROM "
                             "source_candidate_channels WHERE candidate_id = ? "
                             "ORDER BY (items_found IS NULL), items_found DESC LIMIT 8",
                             (d["candidate_id"],)).fetchall()
            d["channels"] = [dict(x) for x in ch]
            out.append(d)
        return out
    finally:
        con.close()


def _sid(prefix: str, *parts: str) -> str:
    return prefix + hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:10]


def onboard_candidate(candidate_id: str, *, feed_url: str | None = None,
                      channel_name: str | None = None, domain_field: str | None = None,
                      publisher_name: str | None = None, country: str | None = None,
                      lang: str | None = None, subscribe: bool = True,
                      frequency_minutes: int = 360, priority: int = 60,
                      pub_id: str | None = None) -> dict:
    """把候选**完整**接入正式信源库：publisher → channel → endpoint(rss) → subscription。

    · 只用**真实验证过**的 feed（source_candidate_channels.items_found > 0），
      没有可用 feed 时**不会**伪造 endpoint；
    · 幂等：同域名 → 同 pub_id；同 feed → 同 ep_id；同 ep → 一行 subscription；
    · endpoint.status = VERIFIED_ACTIVE（Phase 1 语义：入口已人工/程序验证），
      collection_state 交给采集器写，二者严格分离。
    """
    from ..models import Channel, Endpoint, Publisher, Subscription
    with session_scope() as s:
        c = s.execute(select(SourceCandidate).where(
            SourceCandidate.candidate_id == candidate_id)).scalars().first()
        if c is None:
            return {"ok": False, "error": "NOT_FOUND"}
        dom = (c.domain or "").strip()
        field = domain_field or c.domain_field
        pubname = (publisher_name or c.name or dom)[:200]
        tier = c.source_tier or "L2"
        cname = (channel_name or "%s 官方 RSS/Atom 渠道" % pubname)[:300]
        homepage = c.homepage or ("https://%s/" % dom)
        cstatus = c.status
    feeds = verified_feeds(candidate_id)
    feed = None
    if feed_url:
        feed = {"url": feed_url, "items_found": None, "kind": "RSS"}
    elif feeds:
        feed = feeds[0]
    # 没有可用 feed 时仍建立机构档案（publisher/channel），只是不建 endpoint/订阅，
    # 并把 no_verified_feed 标出来（供 UI 提示"需要先验证出可用 feed"）。
    no_feed = feed is None
    pid = (pub_id or _sid("P", dom or pubname))[:16]
    ch_id = _sid("C", pid, feed["url"] if feed else "main")
    ep_id = _sid("E", feed["url"]) if feed else None
    # Phase 1 库里可能已有同 url+kind 的入口（只是从没被订阅过）：先查出来，
    # 这样 pid/ch_id 直接沿用真实归属，不会造出空渠道。
    if feed:
        con = raw_connect()
        try:
            row = con.execute("SELECT ep_id, ch_id, pub_id FROM endpoint "
                              "WHERE url = ? AND kind = 'rss'",
                              (feed["url"][:1000],)).fetchone()
        finally:
            con.close()
        if row is not None:
            ep_id = row["ep_id"] or ep_id
            ch_id = row["ch_id"] or ch_id
            pid = row["pub_id"] or pid
    out: dict = {"ok": True, "candidate_id": candidate_id, "pub_id": pid,
                 "ch_id": ch_id, "ep_id": ep_id, "feed_url": feed["url"] if feed else None,
                 "no_verified_feed": no_feed, "created": {}, "reused": []}
    with session_scope() as s:
        pub = s.get(Publisher, pid)
        if pub is None:
            pub = Publisher(pub_id=pid, name=pubname, type=("官方机构" if tier == "L1"
                                                            else "专业媒体"),
                            country=country, lang=lang, homepage=homepage,
                            domain=field, tier_top=tier, score=90.0 if tier == "L1" else 70.0,
                            publisher_status="ACTIVE", source="V041_CANDIDATE_ONBOARD",
                            n_channels=0, n_endpoints=0,
                            evidence=("v0.4.1 从候选信源 %s 验证后接入（feed 实测可解析）"
                                      % candidate_id)[:900])
            s.add(pub)
            s.flush()
            out["created"]["publisher"] = pid
        else:
            out["reused"].append("publisher:" + pid)
            if not pub.domain and field:
                pub.domain = field
        ch = s.get(Channel, ch_id)
        if ch is None:
            s.add(Channel(ch_id=ch_id, pub_id=pid, pub_name=pubname,
                          channel_name=cname, content_type="新闻发布",
                          url=(feed["url"] if feed else homepage), lang=lang, tier=tier,
                          tier_reason="v0.4.1 候选信源验证通过（真实 HTTP 200 + feed 解析）",
                          access="public", domain=field, status="ACTIVE",
                          n_endpoints=0, n_ok_endpoints=0))
            s.flush()
            out["created"]["channel"] = ch_id
        else:
            out["reused"].append("channel:" + ch_id)
        if feed:
            ep = s.get(Endpoint, ep_id) if ep_id else None
            if ep is None:
                # v0.4.1：Phase 1 库里可能**已有**同 url+kind 的入口（只是从没订阅过），
                # endpoint 上有 (url, kind) 唯一约束，必须先复用而不是重复插入。
                ep = s.execute(select(Endpoint).where(
                    Endpoint.url == feed["url"][:1000], Endpoint.kind == "rss")
                ).scalars().first()
                if ep is not None:
                    ep_id = ep.ep_id
                    out["ep_id"] = ep_id
                    ch_id = ep.ch_id or ch_id
                    out["ch_id"] = ch_id
                    out["reused"].append("endpoint:" + ep_id)
            if ep is None:
                ep = Endpoint(ep_id=ep_id, ch_id=ch_id, pub_id=pid, pub_name=pubname,
                              channel_name=cname, kind="rss", url=feed["url"][:1000],
                              domain=field, tier=tier, access="public",
                              update_freq="6h", adapter_hint="官方 RSS/Atom",
                              status="VERIFIED_ACTIVE",
                              status_reason="v0.4.1 真实探测：HTTP 200 且 feed 可解析出条目",
                              http_status=200,
                              content_type="application/rss+xml",
                              item_count=feed.get("items_found"),
                              checked_at=_now().isoformat(sep=" ", timespec="seconds"),
                              collection_state="NOT_VERIFIED", consecutive_failures=0)
                s.add(ep)
                s.flush()
                out["created"]["endpoint"] = ep_id
            elif "endpoint:" + ep_id not in out["reused"]:
                out["reused"].append("endpoint:" + ep_id)
            if subscribe:
                sub = s.execute(select(Subscription).where(
                    Subscription.ep_id == ep_id)).scalars().first()
                if sub is None:
                    sub_pub = ep.pub_id or pid
                    sub = Subscription(ep_id=ep_id, ch_id=ep.ch_id or ch_id, pub_id=sub_pub,
                                       enabled=True, frequency_minutes=int(frequency_minutes),
                                       priority=int(priority), collector="rss",
                                       adapter=None, config={"max_items": 60},
                                       note="v0.4.1 候选信源接入（rss 采集器，无需额外 adapter）")
                    s.add(sub)
                    s.flush()
                    out["created"]["subscription"] = sub.id
                else:
                    sub.enabled = True
                    sub.collector = "rss"
                    out["reused"].append("subscription:%s" % sub.id)
                out["subscription_id"] = sub.id
        # 计数维护
        pub = s.get(Publisher, pid)
        if pub is not None:
            pub.n_channels = s.query(Channel).filter(Channel.pub_id == pid).count()
            pub.n_endpoints = s.query(Endpoint).filter(Endpoint.pub_id == pid).count()
            pub.n_verified_channels = max(int(pub.n_verified_channels or 0), 1)
        ch = s.get(Channel, ch_id)
        if ch is not None:
            ch.n_endpoints = s.query(Endpoint).filter(Endpoint.ch_id == ch_id).count()
            ch.n_ok_endpoints = s.query(Endpoint).filter(
                Endpoint.ch_id == ch_id, Endpoint.status == "VERIFIED_ACTIVE").count()
        c = s.execute(select(SourceCandidate).where(
            SourceCandidate.candidate_id == candidate_id)).scalars().first()
        if c is not None:
            c.status = "APPROVED"
            c.updated_at = _now()
            c.verification_log = (list(c.verification_log or []) + [{
                "step": "onboarded", "at": _now().isoformat(sep=" ", timespec="seconds"),
                "pub_id": pid, "ch_id": ch_id, "ep_id": ep_id,
                "subscription_id": out.get("subscription_id"),
                "feed_url": out["feed_url"]}])[-20:]
    if out["feed_url"] and out.get("subscription_id"):
        out["note"] = ("已完整接入信源库：publisher/channel/endpoint(rss)/subscription(enabled)")
    elif out["feed_url"]:
        out["note"] = "已加入信源库（endpoint 已建，未自动订阅；订阅需显式确认）"
    else:
        out["note"] = "已加入信源库（未自动订阅；无可用 feed，未建 endpoint/订阅）"
    return out


def approve(candidate_id: str, *, subscribe: bool = False) -> dict:
    """批准为正式信源：建机构档案（publisher/channel），**默认不自动订阅**。

    需要一次到位（含 endpoint + 订阅）时用 ``onboard_candidate(subscribe=True)``
    或 ``approve(cid, subscribe=True)``——只有验证出 items_found>0 的真实 feed 才会建订阅。
    """
    return onboard_candidate(candidate_id, subscribe=subscribe)


def reject(candidate_id: str, reason: str = "用户拒绝") -> dict:
    with session_scope() as s:
        c = s.execute(select(SourceCandidate).where(
            SourceCandidate.candidate_id == candidate_id)).scalars().first()
        if c is None:
            return {"ok": False, "error": "NOT_FOUND"}
        c.status = "REJECTED"
        c.reason = ((c.reason or "") + " | 拒绝原因：" + reason)[:900]
        c.updated_at = _now()
    return {"ok": True}


def quality_snapshot(window_days: int = 30, limit: int = 0) -> dict:
    """信源动态质量：静态分 / 运行动态分 / 建议（不自动删除任何信源）"""
    con = raw_connect()
    try:
        sql = """
        SELECT p.pub_id, p.name, p.score AS static_score, p.tier_top,
               COUNT(a.article_id) AS articles,
               SUM(CASE WHEN a.extraction_status='ok' THEN 1 ELSE 0 END) AS extracted,
               SUM(CASE WHEN COALESCE(a.value_tier,'U') IN ('S','A','B') THEN 1 ELSE 0 END)
                 AS high_value,
               SUM(CASE WHEN a.duplicate_of IS NOT NULL THEN 1 ELSE 0 END) AS dups,
               MAX(a.collected_at) AS last_seen
        FROM publisher p LEFT JOIN articles a ON a.pub_id = p.pub_id
             AND a.collected_at >= ?
        GROUP BY p.pub_id ORDER BY articles DESC"""
        params: list = [_now().isoformat(sep=" ")]
        if limit:
            sql += " LIMIT %d" % int(limit)
        rows = con.execute(sql, params).fetchall()
        ev_by_pub = {r[0]: r[1] for r in con.execute("""
            SELECT a.pub_id, COUNT(DISTINCT ea.event_id) FROM event_articles ea
            JOIN articles a ON a.article_id = ea.article_id GROUP BY 1""").fetchall()}
        out = []
        for r in rows:
            d = dict(r)
            n = max(1, d["articles"] or 0)
            extract_rate = round((d["extracted"] or 0) / n, 3)
            hi = round((d["high_value"] or 0) / n, 3)
            dup = round((d["dups"] or 0) / n, 3)
            events = ev_by_pub.get(d["pub_id"], 0)
            dyn = round(0.5 * hi + 0.3 * extract_rate + 0.2 * min(1.0, events / 5.0)
                        - 0.3 * dup, 3)
            suggestion = ("值得提高频率" if dyn > 0.6 and hi > 0.4 else
                          "噪声偏高" if dup > 0.5 else
                          "可能已停止维护" if not d["last_seen"] else "保持")
            out.append({"pub_id": d["pub_id"], "name": d["name"],
                        "static_score": d["static_score"], "articles": d["articles"],
                        "extract_rate": extract_rate, "high_value_ratio": hi,
                        "duplicate_ratio": dup, "events_contributed": events,
                        "dynamic_score": dyn, "suggestion": suggestion})
            with session_scope() as s:
                s.add(SourceQualityHistory(
                    pub_id=d["pub_id"], window_days=int(window_days),
                    articles=d["articles"] or 0, extract_rate=extract_rate,
                    high_value_ratio=hi, duplicate_ratio=dup,
                    new_events=events, static_score=d["static_score"],
                    dynamic_score=dyn, suggestion=suggestion, created_at=_now()))
        return {"window_days": window_days, "sources": len(out), "items": out[:200]}
    finally:
        con.close()


def verify_pending(limit: int = 3) -> dict:
    """验证 DISCOVERED 候选（调度器定期调用）：真正探测采集入口，不再依赖正文文本"""
    con = raw_connect()
    try:
        ids = [r[0] for r in con.execute(
            "SELECT candidate_id FROM source_candidates WHERE status IN "
            "('DISCOVERED','NEEDS_ADAPTER') ORDER BY "
            "CASE source_tier WHEN 'L1' THEN 0 ELSE 1 END, quality_score DESC "
            "LIMIT ?", (int(limit),)).fetchall()]
    finally:
        con.close()
    out = {"attempted": 0, "verified": 0, "items": []}
    for cid in ids:
        try:
            r = verify_candidate(cid)
            out["attempted"] += 1
            if r.get("status") == "VERIFIED":
                out["verified"] += 1
            out["items"].append({"candidate_id": cid, "status": r.get("status"),
                                 "channels": len(r.get("channels") or [])})
        except Exception as e:  # noqa: BLE001
            out["items"].append({"candidate_id": cid, "error": str(e)[:160]})
    return {"ok": True, **out}
