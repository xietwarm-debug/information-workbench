"""sources.py —— 信源库：机构 / 渠道 / 入口 / 订阅"""
from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import func, or_, select

from ..db import session_scope
from ..models import (Adapter, Article, Channel, Endpoint, Evidence, Publisher,
                      Subscription)
from ..services import collector_runner
from .common import ApiError, Page, iso

router = APIRouter(tags=["sources"])

# 运行时状态（与 Phase 1 的 endpoint.status 严格区分）
COLLECTION_STATES = ["OK", "EMPTY", "LOW_FREQUENCY", "NETWORK_ERROR", "AUTH_ERROR", "PARSE_ERROR",
                     "RESTRICTED", "ADAPTER_NEEDED", "PAUSED", "NOT_VERIFIED", "SEEDED"]


def _pub_card(p: Publisher, ch_count: int | None = None, ep_count: int | None = None,
              sub_count: int = 0) -> dict:
    return {
        "pub_id": p.pub_id, "name": p.name, "name_local": p.name_local, "type": p.type,
        "country": p.country, "region": p.region, "lang": p.lang, "homepage": p.homepage,
        "domain": p.domain, "subdomain": p.subdomain, "tier_top": p.tier_top, "score": p.score,
        "n_channels": ch_count if ch_count is not None else p.n_channels,
        "n_endpoints": ep_count if ep_count is not None else p.n_endpoints,
        "subscribed": sub_count, "interest_note": p.interest_note,
        "background": p.background,
    }


# v0.6.1 自动创建行的标记（ingest_bridge.ensure_legacy_triple 写入）
AUTO_REGISTRY_SOURCE = "v0.6.1/ingest_bridge"
AUTO_REGISTRY_STATUS = "AUTO_REGISTRY"


@router.get("/publishers")
def list_publishers(page: int = Query(1, ge=1), size: int = Query(40, ge=1, le=200),
                    q: str | None = None, domain: str | None = None, country: str | None = None,
                    region: str | None = None, type: str | None = None,
                    tier: str | None = None, sort: str = Query("score"),
                    subscribed: bool | None = None,
                    include_auto: bool = Query(False, description="是否包含 v0.6.1 自动创建的骨架机构")):
    """机构列表。subscribed=True/False 会在 SQL 层过滤（分页前），避免分页后过滤造成页内为空。

    v0.6.1：默认隐藏 `ingest_bridge` 自动创建的骨架机构（它们不是 v0.5 的订阅对象）。
    """
    with session_scope() as s:
        base = select(Publisher)
        if not include_auto:
            base = base.where(or_(Publisher.source.is_(None),
                                  Publisher.source != AUTO_REGISTRY_SOURCE))
        if q:
            like = "%%%s%%" % q
            base = base.where(or_(Publisher.name.like(like), Publisher.name_local.like(like),
                                  Publisher.pub_id == q,
                                  Publisher.homepage.like(like)))
        if domain:
            base = base.where(or_(Publisher.domain == domain,
                                  Publisher.second_domains.like("%%%s%%" % domain)))
        if country:
            base = base.where(Publisher.country == country)
        if region:
            base = base.where(Publisher.region == region)
        if type:
            base = base.where(Publisher.type == type)
        if tier:
            base = base.where(Publisher.tier_top == tier)
        if subscribed is not None:
            sub_ids = select(Subscription.pub_id).where(Subscription.enabled.is_(True))
            base = base.where(Publisher.pub_id.in_(sub_ids) if subscribed
                              else Publisher.pub_id.notin_(sub_ids))
        sub = base.subquery()
        total = s.execute(select(func.count()).select_from(sub)).scalar_one()
        if sort == "name":
            base = base.order_by(Publisher.name.asc())
        elif sort == "channels":
            base = base.order_by(Publisher.n_channels.desc())
        else:
            base = base.order_by(Publisher.score.desc().nullslast(), Publisher.name.asc())
        rows = s.execute(base.offset((page - 1) * size).limit(size)).scalars().all()
        ids = [p.pub_id for p in rows]
        cnt = dict(s.execute(select(Channel.pub_id, func.count())
                             .where(Channel.pub_id.in_(ids)).group_by(Channel.pub_id)).all()) if ids else {}
        subs = dict(s.execute(select(Subscription.pub_id, func.count())
                              .where(Subscription.pub_id.in_(ids),
                                     Subscription.enabled.is_(True))
                              .group_by(Subscription.pub_id)).all()) if ids else {}
        items = [_pub_card(p, cnt.get(p.pub_id, 0), None, subs.get(p.pub_id, 0)) for p in rows]
    return Page(items, total, page, size).as_dict()


@router.get("/publishers/{pub_id}")
def get_publisher(pub_id: str):
    with session_scope() as s:
        p = s.get(Publisher, pub_id)
        if p is None:
            raise ApiError(404, "PUBLISHER_NOT_FOUND", "机构不存在：%s" % pub_id)
        chans = s.execute(select(Channel).where(Channel.pub_id == pub_id)
                          .order_by(Channel.score.desc().nullslast())).scalars().all()
        ch_ids = [c.ch_id for c in chans]
        eps = s.execute(select(Endpoint).where(Endpoint.ch_id.in_(ch_ids))).scalars().all() \
            if ch_ids else []
        subs = {x.ep_id: x for x in s.execute(
            select(Subscription).where(Subscription.pub_id == pub_id)).scalars().all()}
        ev = s.execute(select(Evidence).where(Evidence.entity_type == "publisher",
                                              Evidence.entity_id == pub_id).limit(20)).scalars().all()
        art_count = s.execute(select(func.count()).select_from(Article)
                              .where(Article.pub_id == pub_id)).scalar_one()
        return {
            "publisher": _pub_card(p),
            "channels": [{
                "ch_id": c.ch_id, "name": c.channel_name, "content_type": c.content_type,
                "url": c.url, "tier": c.tier, "tier_reason": c.tier_reason,
                "update_freq": c.update_freq, "access": c.access, "lang": c.lang,
                "domain": c.domain, "subdomain": c.subdomain, "score": c.score,
                "status": c.status, "latest_item": c.latest_item,
                "n_endpoints": c.n_endpoints,
            } for c in chans],
            "endpoints": [{
                "ep_id": e.ep_id, "ch_id": e.ch_id, "kind": e.kind, "url": e.url,
                "phase1_status": e.status, "phase1_reason": e.status_reason,
                "checked_at": e.checked_at, "collection_state": e.collection_state,
                "last_run_at": iso(e.last_run_at), "last_success_at": iso(e.last_success_at),
                "consecutive_failures": e.consecutive_failures, "last_error": e.last_error,
                "subscribed": e.ep_id in subs, "enabled": bool(subs[e.ep_id].enabled)
                if e.ep_id in subs else False,
            } for e in eps],
            "evidence": [{"source_url": x.source_url, "claim": x.claim,
                          "checked_at": x.checked_at} for x in ev],
            "article_count": art_count,
        }


def _adapter_config_for(ep_id: str) -> dict | None:
    """如果 config/adapters 里已有针对该入口的 YAML 适配器，直接复用其选择器配置"""
    from pathlib import Path

    import yaml

    from ..config import settings
    d = Path(settings.config_dir) / "adapters"
    if not d.exists():
        return None
    for p in sorted(d.glob("html_*.yaml")):
        try:
            spec = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        if str(spec.get("ep_id") or "").strip() == ep_id:
            cfg = dict(spec.get("config") or {})
            cfg.setdefault("name", spec.get("name"))
            return cfg
    return None


@router.get("/channels")
def list_channels(page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
                  q: str | None = None, pub_id: str | None = None, domain: str | None = None,
                  tier: str | None = None, content_type: str | None = None,
                  collectable: bool | None = None,
                  include_auto: bool = Query(False)):
    with session_scope() as s:
        base = select(Channel)
        if not include_auto:
            base = base.where(or_(Channel.status.is_(None),
                                  Channel.status != AUTO_REGISTRY_STATUS))
        if q:
            like = "%%%s%%" % q
            base = base.where(or_(Channel.channel_name.like(like), Channel.pub_name.like(like),
                                  Channel.ch_id == q))
        if pub_id:
            base = base.where(Channel.pub_id == pub_id)
        if domain:
            base = base.where(Channel.domain == domain)
        if tier:
            base = base.where(Channel.tier == tier)
        if content_type:
            base = base.where(Channel.content_type == content_type)
        if collectable:
            base = base.where(or_(Channel.status == "VERIFIED_ACTIVE",
                                  Channel.status == "VERIFIED_LOW_FREQUENCY",
                                  Channel.status == "VERIFIED_MANUAL"))
        sub = base.subquery()
        total = s.execute(select(func.count()).select_from(sub)).scalar_one()
        rows = s.execute(base.order_by(Channel.score.desc().nullslast())
                         .offset((page - 1) * size).limit(size)).scalars().all()
        items = [{
            "ch_id": c.ch_id, "pub_id": c.pub_id, "publisher": c.pub_name,
            "name": c.channel_name, "content_type": c.content_type, "url": c.url,
            "tier": c.tier, "tier_reason": c.tier_reason, "update_freq": c.update_freq,
            "access": c.access, "domain": c.domain, "score": c.score, "status": c.status,
            "latest_item": c.latest_item, "n_endpoints": c.n_endpoints,
        } for c in rows]
    return Page(items, total, page, size).as_dict()


@router.get("/endpoints")
def list_endpoints(page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
                   kind: str | None = None, collection_state: str | None = None,
                   phase1_status: str | None = None, domain: str | None = None,
                   pub_id: str | None = None, q: str | None = None,
                   include_auto: bool = Query(False)):
    with session_scope() as s:
        base = select(Endpoint)
        if not include_auto:
            base = base.where(or_(Endpoint.status.is_(None),
                                  Endpoint.status != AUTO_REGISTRY_STATUS))
        if kind:
            base = base.where(Endpoint.kind == kind)
        if collection_state:
            base = base.where(Endpoint.collection_state == collection_state)
        if phase1_status:
            base = base.where(Endpoint.status == phase1_status)
        if domain:
            base = base.where(Endpoint.domain == domain)
        if pub_id:
            base = base.where(Endpoint.pub_id == pub_id)
        if q:
            like = "%%%s%%" % q
            base = base.where(or_(Endpoint.url.like(like), Endpoint.channel_name.like(like),
                                  Endpoint.pub_name.like(like)))
        sub = base.subquery()
        total = s.execute(select(func.count()).select_from(sub)).scalar_one()
        rows = s.execute(base.order_by(Endpoint.last_run_at.desc().nullslast(),
                                       Endpoint.ep_id).offset((page - 1) * size)
                         .limit(size)).scalars().all()
        items = [{
            "ep_id": e.ep_id, "ch_id": e.ch_id, "publisher": e.pub_name,
            "channel": e.channel_name, "kind": e.kind, "url": e.url, "tier": e.tier,
            "domain": e.domain, "phase1_status": e.status, "phase1_reason": e.status_reason,
            "collection_state": e.collection_state, "last_run_at": iso(e.last_run_at),
            "last_success_at": iso(e.last_success_at),
            "consecutive_failures": e.consecutive_failures, "last_error": e.last_error,
        } for e in rows]
    return Page(items, total, page, size).as_dict()


@router.get("/subscriptions")
def list_subscriptions(enabled: bool | None = None):
    with session_scope() as s:
        q = select(Subscription, Endpoint).join(Endpoint, Endpoint.ep_id == Subscription.ep_id)
        if enabled is not None:
            q = q.where(Subscription.enabled.is_(enabled))
        rows = s.execute(q.order_by(Subscription.priority, Subscription.id)).all()
        items = [{
            "id": sub.id, "ep_id": sub.ep_id, "ch_id": sub.ch_id, "pub_id": sub.pub_id,
            "enabled": sub.enabled, "frequency_minutes": sub.frequency_minutes,
            "priority": sub.priority, "collector": sub.collector, "adapter": sub.adapter,
            "note": sub.note, "url": ep.url, "kind": ep.kind, "publisher": ep.pub_name,
            "channel": ep.channel_name, "domain": ep.domain,
            "collection_state": ep.collection_state, "last_run_at": iso(ep.last_run_at),
            "last_success_at": iso(ep.last_success_at),
            "consecutive_failures": ep.consecutive_failures, "last_error": ep.last_error,
        } for sub, ep in rows]
    return {"items": items, "total": len(items)}


@router.post("/subscriptions")
def create_subscription(payload: dict):
    ep_id = (payload or {}).get("ep_id")
    if not ep_id:
        raise ApiError(400, "MISSING_EP_ID", "必须提供 ep_id")
    with session_scope() as s:
        ep = s.get(Endpoint, ep_id)
        if ep is None:
            raise ApiError(404, "ENDPOINT_NOT_FOUND", "入口不存在：%s" % ep_id)
        if s.execute(select(Subscription).where(Subscription.ep_id == ep_id)).scalars().first():
            raise ApiError(409, "ALREADY_SUBSCRIBED", "该入口已订阅")
        kind = (payload.get("collector") or ep.kind or "").lower()
        cfg = payload.get("config")
        # listing（网页列表）入口必须带可用的选择器配置，否则明确告知需要适配器，
        # 而不是笼统的 400 —— Phase 1 里约 83% 的入口属于这一类。
        if kind == "listing":
            cfg = cfg or _adapter_config_for(ep.ep_id)
            if not cfg or not cfg.get("item_selector"):
                raise ApiError(
                    422, "NEEDS_ADAPTER",
                    "这是网页列表入口，需要先配置 HTML 选择器才能采集（当前未配置）",
                    {"ep_id": ep.ep_id, "url": ep.url,
                     "how_to": "在 config/adapters/ 下新增 html_*.yaml（含该 ep_id 与 "
                               "item_selector 等字段），运行 scripts/install_html_adapters.py "
                               "--test 验证后即可订阅；也可以直接阅读原文。"})
            kind = "html"
        if kind not in ("rss", "api", "html"):
            raise ApiError(400, "UNSUPPORTED_COLLECTOR", "暂不支持采集类型：%s" % kind)
        if kind == "api":
            from ..collectors.api_adapters import adapter_for_url
            if adapter_for_url(ep.url, payload.get("adapter")) is None:
                raise ApiError(422, "NO_ADAPTER", "该 API 尚无适配器，已记录为待适配")
        sub = Subscription(ep_id=ep_id, ch_id=ep.ch_id, pub_id=ep.pub_id, enabled=True,
                           frequency_minutes=int(payload.get("frequency_minutes") or 360),
                           priority=int(payload.get("priority") or 100), collector=kind,
                           adapter=payload.get("adapter") or (cfg or {}).get("name"),
                           config=cfg,
                           note=payload.get("note") or "用户手动添加")
        s.add(sub)
        s.flush()
        return {"id": sub.id, "ep_id": ep_id, "collector": kind}


@router.patch("/subscriptions/{sub_id}")
def update_subscription(sub_id: int, payload: dict):
    with session_scope() as s:
        sub = s.get(Subscription, sub_id)
        if sub is None:
            raise ApiError(404, "SUBSCRIPTION_NOT_FOUND", "订阅不存在")
        for k in ("enabled", "frequency_minutes", "priority", "note"):
            if k in payload and payload[k] is not None:
                setattr(sub, k, payload[k])
        if "config" in payload:
            sub.config = payload["config"]
        return {"id": sub.id, "enabled": sub.enabled,
                "frequency_minutes": sub.frequency_minutes, "priority": sub.priority}


@router.delete("/subscriptions/{sub_id}")
def delete_subscription(sub_id: int):
    with session_scope() as s:
        sub = s.get(Subscription, sub_id)
        if sub is None:
            raise ApiError(404, "SUBSCRIPTION_NOT_FOUND", "订阅不存在")
        s.delete(sub)
        return {"deleted": sub_id}


@router.post("/subscriptions/{sub_id}/collect")
def collect_now(sub_id: int):
    with session_scope() as s:
        sub = s.get(Subscription, sub_id)
        if sub is None:
            raise ApiError(404, "SUBSCRIPTION_NOT_FOUND", "订阅不存在")
        ep_id = sub.ep_id
    return collector_runner.run_one(ep_id, trigger="manual")


@router.post("/endpoints/{ep_id}/collect")
def collect_endpoint(ep_id: str):
    return collector_runner.run_one(ep_id, trigger="manual")


@router.get("/sources/facets")
def facets():
    with session_scope() as s:
        domains = s.execute(select(Publisher.domain, func.count()).group_by(Publisher.domain)
                            .order_by(func.count().desc())).all()
        countries = s.execute(select(Publisher.country, func.count())
                              .group_by(Publisher.country)
                              .order_by(func.count().desc()).limit(60)).all()
        regions = s.execute(select(Publisher.region, func.count()).group_by(Publisher.region)
                            .order_by(func.count().desc())).all()
        types = s.execute(select(Publisher.type, func.count()).group_by(Publisher.type)
                          .order_by(func.count().desc())).all()
        tiers = s.execute(select(Channel.tier, func.count()).group_by(Channel.tier)).all()
        states = s.execute(select(Endpoint.collection_state, func.count())
                           .group_by(Endpoint.collection_state)).all()
    return {"domains": [{"value": d, "count": c} for d, c in domains if d],
            "countries": [{"value": d, "count": c} for d, c in countries if d],
            "regions": [{"value": d, "count": c} for d, c in regions if d],
            "types": [{"value": d, "count": c} for d, c in types if d],
            "tiers": [{"value": d, "count": c} for d, c in tiers if d],
            "collection_states": [{"value": d, "count": c} for d, c in states if d]}


@router.get("/adapters")
def list_adapters(pub_id: str | None = None, limit: int = Query(100, ge=1, le=500)):
    with session_scope() as s:
        q = select(Adapter)
        if pub_id:
            q = q.where(Adapter.pub_id == pub_id)
        rows = s.execute(q.limit(limit)).scalars().all()
        return {"items": [{"adapter_id": a.adapter_id, "ep_id": a.ep_id, "type": a.type,
                           "spec": a.spec, "status": a.status, "effort": a.effort}
                          for a in rows]}
