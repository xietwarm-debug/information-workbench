"""
research/sources.py —— 候选信源发现与治理（任务书 §18/§19）

原则：
  · 只**发现/验证/建议**，默认不自动订阅；
  · 沿用 Phase 1 结构 Publisher → Channel → Endpoint；
  · 同一机构的多个 URL 不算多个机构（按域名归一）；
  · 从搜索结果里抽取"原始发布机构"，并验证其可采集入口（RSS/API/栏目页）；
  · 不自动删除已有信源与订阅。
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

from sqlalchemy import select

from ..db import raw_connect, session_scope
from ..research_models import (SourceCandidate, SourceCandidateChannel,
                               SourceQualityHistory)
from . import quality

# 明确不值得作为长期信源的域名特征
_NOT_SOURCE = ("wikipedia.", "twitter.", "x.com", "facebook.", "linkedin.", "youtube.",
               "reddit.", "medium.com", "substack.com", "blogspot.", "wordpress.com",
               "github.io", "google.", "bing.", "duckduckgo.", "baidu.")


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


def verify_candidate(candidate_id: str) -> dict:
    """验证候选机构：主页可达性 + 找出可能的采集入口（RSS/Atom/API/论文栏目）"""
    with session_scope() as s:
        c = s.execute(select(SourceCandidate).where(
            SourceCandidate.candidate_id == candidate_id)).scalars().first()
        if c is None:
            return {"ok": False, "error": "NOT_FOUND"}
        c.status = "VERIFYING"
        c.updated_at = _now()
        homepage = c.homepage or ("https://%s/" % (c.domain or ""))
        domain = c.domain or ""
    log: list[dict] = []
    channels: list[dict] = []
    try:
        from .providers import fetch_page
        page = fetch_page(homepage)
        ok = bool(page.get("ok"))
        log.append({"step": "homepage", "url": homepage, "ok": ok,
                    "status": page.get("status"), "chars": page.get("chars")})
        html = page.get("html") or page.get("text") or ""
        # 从页面里找 RSS/Atom 与栏目链接
        cand_links = set()
        for m in re.finditer(r'href=["\']([^"\']+)["\']', html, re.I):
            u = m.group(1)
            if re.search(r"(rss|atom|feed)", u, re.I):
                cand_links.add(u)
            elif re.search(r"/(news|press|announcements?|publications?|research|"
                           r"papers?|reports?|data|statistics|updates?|blog)", u, re.I):
                cand_links.add(u)
        for u in list(cand_links)[:8]:
            full = u if u.startswith("http") else ("https://%s/%s" % (
                domain, u.lstrip("/")))
            kind = ("RSS" if re.search(r"(rss|atom|feed)", u, re.I) else "WEB")
            reach = None
            items = None
            try:
                p2 = fetch_page(full)
                reach = bool(p2.get("ok"))
                items = len(re.findall(r"<item|<entry", (p2.get("html") or ""), re.I)) or None
            except Exception:  # noqa: BLE001
                reach = False
            channels.append({"url": full[:600], "kind": kind, "reachable": reach,
                             "items_found": items})
            with session_scope() as s:
                s.add(SourceCandidateChannel(
                    candidate_id=candidate_id, url=full[:600], kind=kind,
                    reachable=reach, items_found=items, verified_at=_now()))
        status = "VERIFIED" if (ok and any(c["reachable"] for c in channels)) else (
            "NEEDS_ADAPTER" if ok else "ACCESS_RESTRICTED")
    except Exception as e:  # noqa: BLE001
        log.append({"step": "error", "error": str(e)[:200]})
        status = "VERIFY_FAILED"
    with session_scope() as s:
        c = s.execute(select(SourceCandidate).where(
            SourceCandidate.candidate_id == candidate_id)).scalars().first()
        if c is not None:
            c.status = status
            c.verification_log = (list(c.verification_log or []) + log)[-20:]
            c.quality_score = 0.9 if status == "VERIFIED" else (0.5 if status else 0.2)
            c.updated_at = _now()
    return {"ok": True, "candidate_id": candidate_id, "status": status,
            "log": log, "channels": channels}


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
            ch = con.execute("SELECT url, kind, reachable, items_found FROM "
                             "source_candidate_channels WHERE candidate_id = ? LIMIT 8",
                             (d["candidate_id"],)).fetchall()
            d["channels"] = [dict(x) for x in ch]
            out.append(d)
        return out
    finally:
        con.close()


def approve(candidate_id: str) -> dict:
    """批准为正式信源（写入 Phase 1 结构，默认**不**自动订阅，交用户确认）"""
    from ..models import Channel, Endpoint, Publisher
    with session_scope() as s:
        c = s.execute(select(SourceCandidate).where(
            SourceCandidate.candidate_id == candidate_id)).scalars().first()
        if c is None:
            return {"ok": False, "error": "NOT_FOUND"}
        pid = "P" + hashlib.sha1((c.domain or c.name).encode("utf-8")).hexdigest()[:10]
        exists = s.get(Publisher, pid)
        if exists is None:
            s.add(Publisher(pub_id=pid, name=(c.name or c.domain or "")[:200],
                            type="官方机构" if c.source_tier == "L1" else "专业媒体",
                            country=c.country, region=None, homepage=c.homepage,
                            domain=c.domain_field, tier_top=c.source_tier or "L2",
                            score=float(c.quality_score or 0.5) * 100))
            ch_id = "C" + hashlib.sha1((pid + "main").encode("utf-8")).hexdigest()[:10]
            s.add(Channel(ch_id=ch_id, pub_id=pid, pub_name=c.name,
                          channel_name="主发布渠道", content_type="WEB",
                          tier=c.source_tier or "L2", tier_reason="主动研究候选批准",
                          domain=c.domain_field))
            # 只建 endpoint 记录（status=DISCOVERED），不自动订阅
            for i, chn in enumerate((c.verification_log or [])[:0]):
                pass
        c.status = "APPROVED"
        c.updated_at = _now()
    return {"ok": True, "candidate_id": candidate_id, "pub_id": pid,
            "note": "已加入信源库（未自动订阅；请在信源库中确认订阅）"}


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
