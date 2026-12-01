"""
collector_runner.py —— 采集闭环：一个入口 → 采集 → 去重 → 提取 → 初筛 → 入库 → 状态更新

这是 v0.1 的核心。所有采集器都通过 `run_one(ep_id)` 进入，行为完全一致。

并发与 SQLite（重要）：
  网络采集可以并发（默认 3~4），但 **数据库写入必须串行** —— SQLite 单库多写会 "database is locked"。
  因此把一次采集拆成两个阶段：
    A. 无锁阶段：读配置 → 采集 → （可选）抓正文 —— 全是网络 IO；
    B. 加锁阶段：去重 → 入库 → 状态/历史/任务记录 —— 全是 DB 写。
  这样既保留了并发收益，又不会互相锁死。

错误分类（任务书 §10）：
  OK / EMPTY / LOW_FREQUENCY / NETWORK_ERROR / AUTH_ERROR / PARSE_ERROR /
  RESTRICTED / ADAPTER_NEEDED / PAUSED / NOT_VERIFIED
"""
from __future__ import annotations

import threading
import time
import traceback
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import session_scope
from ..models import (Article, CollectionJob, Endpoint, EndpointStatusHistory, Subscription,
                      UserArticleState)
from ..processing import dedup, extract, rules
from ..processing.text import canonical_url, detect_language
from ..collectors.api_adapters import adapter_for_url
from ..collectors.http import fetcher
from ..collectors.html_list import HtmlListCollector
from ..collectors.rss import RssCollector
from .settings_service import get as get_setting

RSS = RssCollector()
HTML = HtmlListCollector()
WRITE_LOCK = threading.RLock()      # 串行化所有写事务

STATE = {
    "OK": "OK", "EMPTY": "EMPTY", "LOW_FREQUENCY": "LOW_FREQUENCY", "NETWORK": "NETWORK_ERROR",
    "AUTH": "AUTH_ERROR", "PARSE": "PARSE_ERROR", "RESTRICTED": "RESTRICTED",
    "ADAPTER": "ADAPTER_NEEDED", "CONFIG": "ADAPTER_NEEDED", "PAUSED": "PAUSED",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def resolve_collector(sub: Subscription, ep: Endpoint):
    collector = (sub.collector or ep.kind or "").lower()
    cfg = dict(sub.config or {})
    if collector == "rss":
        return RSS, cfg, "rss"
    if collector == "api":
        ad = adapter_for_url(ep.url or "", sub.adapter)
        if ad:
            return ad, cfg, "api:%s" % ad.adapter_key
        return None, cfg, "api:unknown"
    if collector == "html":
        return HTML, cfg, "html"
    return None, cfg, collector or "unknown"


def _record_state(s: Session, ep: Endpoint, state: str, http_status: int | None,
                  reason: str | None) -> None:
    ep.collection_state = state
    ep.last_run_at = _now()
    if state in ("OK", "EMPTY", "LOW_FREQUENCY"):
        ep.last_success_at = ep.last_run_at
        ep.consecutive_failures = 0
        ep.last_error = None
    else:
        ep.consecutive_failures = (ep.consecutive_failures or 0) + 1
        ep.last_error = (reason or state)[:500]
    s.add(EndpointStatusHistory(ep_id=ep.ep_id, state=state, http_status=http_status,
                                reason=(reason or "")[:400]))


def _maybe_autopause(s: Session, ep: Endpoint, sub: Subscription | None, coll: dict) -> None:
    """连续失败达到阈值 → 暂停订阅（保留信源记录，绝不删除）"""
    max_fail = int(coll.get("max_consecutive_failures", 5) or 5)
    if sub is not None and sub.enabled and (ep.consecutive_failures or 0) >= max_fail:
        sub.enabled = False
        sub.note = ((sub.note or "") + " | 连续失败 %d 次自动暂停" % max_fail)[-500:]
        s.add(EndpointStatusHistory(ep_id=ep.ep_id, state="PAUSED", http_status=None,
                                    reason="连续失败 %d 次，已自动暂停订阅（可手动恢复）" % max_fail))


def _prepare_item(item, enable_fetch: bool, budget: int) -> tuple[str, dict, dict]:
    """无锁阶段：为一条 item 取正文（feed 全文优先，必要时抓原页）"""
    if item.content_html and len(item.content_html) > 400:
        ex = extract.from_feed_html(item.content_html, item.title)
        if ex.status == "ok":
            return ("ok", {"content": ex.content, "html": ex.html, "note": ex.note,
                           "raw_html": item.content_html},
                    {"fetched_body": False})
    if enable_fetch and budget > 0:
        try:
            res = fetcher().get(item.url)
            if res.status < 400:
                ex = extract.from_webpage(item.url, res.text)
                return (ex.status, {"content": ex.content, "html": ex.html, "note": ex.note},
                        {"fetched_body": True})
        except Exception as e:  # noqa: BLE001
            return ("failed", {"content": item.summary or "", "html": "",
                               "note": "抓取原文失败：%s" % str(e)[:120]},
                    {"fetched_body": False})
    if item.summary:
        ex = extract.from_summary_only(item.summary)
        return (ex.status, {"content": ex.content, "html": "", "note": ex.note},
                {"fetched_body": False})
    return ("failed", {"content": "", "html": "", "note": "无正文可用"}, {"fetched_body": False})


def _run_one(ep_id: str, trigger: str = "manual", enable_fetch_body: bool | None = None,
            max_items: int | None = None) -> dict:
    t0 = time.time()
    coll = get_setting("collection", {}) or {}
    enable_fetch = enable_fetch_body if enable_fetch_body is not None else bool(
        coll.get("fetch_body", True))
    body_budget = int(coll.get("max_body_fetch_per_run", 8))

    # 读配置（无锁，短事务）
    with session_scope() as s:
        ep0 = s.get(Endpoint, ep_id)
        sub0 = (s.execute(select(Subscription).where(Subscription.ep_id == ep_id))
                .scalars().first())
        if ep0 is None or sub0 is None:
            return {"ok": False, "error": "端点或订阅不存在: %s" % ep_id}
        collector, cfg, cname = resolve_collector(sub0, ep0)
        ep_snapshot = {"url": ep0.url, "etag": ep0.etag, "last_modified": ep0.last_modified,
                       "cursor": ep0.cursor, "pub_id": ep0.pub_id, "ch_id": ep0.ch_id,
                       "tier": ep0.tier, "domain": ep0.domain, "kind": ep0.kind,
                       "enabled": sub0.enabled}
        sub_cfg = dict(sub0.config or {})
        sub_enabled = sub0.enabled

    job_id = None
    if collector is None:
        with WRITE_LOCK, session_scope() as s:
            ep = s.get(Endpoint, ep_id)
            job = CollectionJob(ep_id=ep_id, ch_id=ep.ch_id, collector=cname, trigger=trigger,
                                status="FAILED", error_type="ADAPTER",
                                error_message="没有匹配的采集器/适配器：%s" % cname,
                                finished_at=_now(), started_at=_now())
            s.add(job)
            s.flush()
            job_id = job.id
            if ep:
                _record_state(s, ep, "ADAPTER_NEEDED", None, job.error_message)
        return {"ok": False, "job_id": job_id, "error_type": "ADAPTER",
                "error": "没有匹配的采集器/适配器：%s" % cname}

    if not sub_enabled:
        with WRITE_LOCK, session_scope() as s:
            ep = s.get(Endpoint, ep_id)
            job = CollectionJob(ep_id=ep_id, ch_id=ep_snapshot["ch_id"], collector=cname,
                                trigger=trigger, status="SKIPPED", finished_at=_now(),
                                error_type="PAUSED", error_message="订阅已停用")
            s.add(job)
            s.flush()
            job_id = job.id
        return {"ok": False, "skipped": True, "reason": "订阅已停用", "job_id": job_id}

    # ---------- A. 无锁：网络采集
    cfg = dict(sub_cfg)
    if max_items:
        cfg["max_items"] = max_items
    err = None
    result = None
    try:
        result = collector.collect(url=ep_snapshot["url"], config=cfg,
                                   etag=ep_snapshot["etag"],
                                   last_modified=ep_snapshot["last_modified"],
                                   cursor=ep_snapshot["cursor"])
    except Exception as e:  # noqa: BLE001 —— 采集器异常绝不能让进程崩
        err = "采集器异常：%s" % str(e)[:300]
        traceback.print_exc()

    prepared = []
    if result is not None and result.ok:
        budget = body_budget
        for item in result.items:
            status, payload, meta = _prepare_item(item, enable_fetch, budget)
            if meta.get("fetched_body"):
                budget -= 1
            prepared.append((item, status, payload))

    # ---------- B. 加锁：写库
    with WRITE_LOCK, session_scope() as s:
        ep = s.get(Endpoint, ep_id)
        sub = s.execute(select(Subscription).where(Subscription.ep_id == ep_id)).scalars().first()
        job = CollectionJob(ep_id=ep_id, ch_id=ep.ch_id, collector=cname, trigger=trigger,
                            status="RUNNING")
        s.add(job)
        s.flush()
        job_id = job.id
        job.duration_ms = int((time.time() - t0) * 1000)

        if result is None:
            job.status = "FAILED"
            job.error_type = "INTERNAL"
            job.error_message = err
            job.finished_at = _now()
            _record_state(s, ep, "NETWORK_ERROR", None, err)
            return {"ok": False, "job_id": job_id, "error": err}

        job.http_status = result.http_status
        if result.etag:
            ep.etag = result.etag[:300]
        if result.last_modified:
            ep.last_modified = result.last_modified[:120]
        if result.cursor:
            ep.cursor = result.cursor[:300]

        if not result.ok:
            job.status = "FAILED"
            job.error_type = result.error_type or "UNKNOWN"
            job.error_message = (result.error_message or "")[:800]
            job.finished_at = _now()
            state = STATE.get(result.error_type or "", "NETWORK_ERROR")
            _record_state(s, ep, state, result.http_status, result.error_message)
            if sub is not None:
                _maybe_autopause(s, ep, sub, coll)
            return {"ok": False, "job_id": job_id, "error_type": result.error_type,
                    "error": result.error_message, "http_status": result.http_status}

        fetched = len(prepared)
        new_count = dup_count = extracted = filtered = 0
        fts_queue: list[tuple[int, str, str, str, str]] = []
        for item, ex_status, payload in prepared:
            cu = canonical_url(item.url)
            if dedup.find_exact(s, ep.ep_id, item.url, item.guid, None) is not None:
                dup_count += 1
                continue
            body = payload.get("content") or item.summary or ""
            chash = dedup.compute_hash(item.title, body)
            existing_hash = s.execute(select(Article).where(Article.content_hash == chash)
                                      .limit(1)).scalars().first()
            if existing_hash is not None:
                dup_count += 1
                continue
            art = Article(
                pub_id=ep.pub_id, ch_id=ep.ch_id, ep_id=ep.ep_id,
                original_url=item.url[:1200], canonical_url=cu[:1200],
                original_title=(item.title or "")[:800],
                original_language=item.language or detect_language(item.title),
                published_at=item.published_at, updated_at=item.updated_at,
                discovered_at=_now(), collected_at=_now(),
                content_type=item.content_type_hint or ep.kind,
                source_tier=ep.tier, primary_domain=ep.domain,
                source_metadata=dict(item.raw or {}, extract_note=payload.get("note"),
                                     thin_content=(ex_status != "ok")),
                extraction_status=ex_status,
                clean_content=(body or "")[:200000],
                # 原始 feed 内容（已做安全清洗）保留下来，便于溯源与重新提取
                raw_content=(payload.get("raw_html") or "")[:200000] or None,
                content_hash=chash,
                processing_status="NEW",
            )
            keep, reason = rules.prefilter(item.title, body, item.summary, item.url)
            if not keep:
                art.processing_status = "FILTERED"
                art.source_metadata["filtered_reason"] = reason
                filtered += 1
            if ex_status in ("ok", "partial"):
                extracted += 1
            s.add(art)
            s.flush()
            new_count += 1
            if item.published_at is not None:
                near, _score = dedup.find_near_duplicate(s, ep.pub_id, item.title,
                                                         item.published_at, body,
                                                         exclude_id=art.article_id)
                if near is not None:
                    art.duplicate_of = near.article_id
                group, _aid = dedup.find_related_group(s, item.title, item.published_at,
                                                       ep.pub_id, exclude_id=art.article_id)
                if group:
                    art.relation_group = group
            s.add(UserArticleState(article_id=art.article_id))
            # v0.2.1：入库即做价值/时间/语言/领域判定（纯规则、零成本）
            try:
                from ..models import Publisher as _Pub
                from ..quality import assess_service as _assess
                pub = s.get(_Pub, ep.pub_id) if ep.pub_id else None
                fields = _assess.assess_one(
                    art, publisher_name=(pub.name if pub else None),
                    publisher_type=(pub.type if pub else None),
                    publisher_score=(pub.score if pub else None),
                    publisher_domain=(pub.domain if pub else None),
                    channel_domain=ep.domain, collector=cname,
                    relation_group_size=1)
                detail = fields.pop("_value_detail")
                for k, v in fields.items():
                    setattr(art, k, v)
                art.source_metadata = dict(art.source_metadata or {}, value_detail=detail)
                s.flush()
            except Exception:  # noqa: BLE001 —— 评估失败绝不能影响入库
                traceback.print_exc()
            fts_queue.append((art.article_id, art.original_title or "", art.title_zh or "",
                              art.summary_zh or (item.summary or "")[:500],
                              art.clean_content or ""))

        if fetched == 0:
            job.status = "EMPTY"
            _record_state(s, ep, "EMPTY", result.http_status, result.note or "无新条目")
        else:
            job.status = "SUCCESS"
            _record_state(s, ep, "OK", result.http_status, None)
        job.fetched = fetched
        job.new_articles = new_count
        job.duplicates = dup_count
        job.extracted = extracted
        job.finished_at = _now()
        job.duration_ms = int((time.time() - t0) * 1000)
        job.detail = {"collector": cname, "note": result.note, "from_cache": result.from_cache,
                      "filtered": filtered}

        _maybe_autopause(s, ep, sub, coll)

    # FTS 在写事务提交之后同步（避免与自己争锁）
    try:
        from ..internal.schema import fts_sync
        for aid, t, tz, sm, ct in fts_queue:
            fts_sync(aid, t, tz, sm, ct)
    except Exception:  # noqa: BLE001
        traceback.print_exc()

    return {"ok": True, "job_id": job_id, "fetched": fetched, "new": new_count,
            "duplicates": dup_count, "extracted": extracted, "filtered": filtered,
            "http_status": result.http_status, "collector": cname,
            "duration_ms": int((time.time() - t0) * 1000)}


def run_many(ep_ids: list[str], trigger: str = "scheduler",
             limit_concurrency: int | None = None) -> list[dict]:
    from concurrent.futures import ThreadPoolExecutor
    coll = get_setting("collection", {}) or {}
    conc = limit_concurrency or int(coll.get("max_concurrency", settings.max_concurrency))
    out = []
    with ThreadPoolExecutor(max_workers=max(1, conc)) as ex:
        futs = [ex.submit(run_one, eid, trigger) for eid in ep_ids]
        for f, eid in zip(futs, ep_ids):
            try:
                r = f.result()
                r["ep_id"] = eid
                out.append(r)
            except Exception as e:  # noqa: BLE001
                out.append({"ok": False, "ep_id": eid, "error": str(e)[:200]})
    return out


def due_subscriptions(now: datetime | None = None) -> list[str]:
    now = now or _now()
    ids = []
    with session_scope() as s:
        subs = s.execute(select(Subscription).where(Subscription.enabled.is_(True))).scalars().all()
        for sub in subs:
            ep = s.get(Endpoint, sub.ep_id)
            if ep is None:
                continue
            if ep.last_run_at is None:
                ids.append(sub.ep_id)
                continue
            last = ep.last_run_at
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            if (now - last) >= timedelta(minutes=max(5, sub.frequency_minutes or 360)):
                ids.append(sub.ep_id)
    return sorted(ids)


def run_one(ep_id: str, trigger: str = "manual", enable_fetch_body=None,
            max_items=None, request_context=None):
    from ..registry import admission, fetch
    from ..registry.models import RegistrySource
    from ..collectors.http import request_scope
    if request_context is None:
        with session_scope() as session:
            sources = session.scalars(select(RegistrySource).where(RegistrySource.legacy_ep_id == ep_id)).all()
            if len(sources) != 1:
                return {"ok": False, "skipped": True, "error_type": "ADMISSION", "error": "Missing or ambiguous registry source"}
            row = sources[0]
            sid, fingerprint = row.source_id, admission.configuration_fingerprint(row)
            budget = fetch.RequestBudget(row.request_budget_per_run or 6)
        if not admission.execution_check(sid, expected_fingerprint=fingerprint).allowed:
            return {"ok": False, "skipped": True, "error_type": "ADMISSION", "error": "No valid admission"}
        request_context = fetch.RequestContext(source_id=sid, admission_fingerprint=fingerprint,
            budget=budget, daily=fetch.daily_budget(),
            cancel_check=lambda: not admission.execution_check(sid, expected_fingerprint=fingerprint).allowed)
    with request_scope(request_context) as client:
        out = _run_one(ep_id, trigger=trigger, enable_fetch_body=enable_fetch_body, max_items=max_items)
        out["request_stats"] = dict(client.stats)
        out["budget_used"] = request_context.budget.used
        return out
