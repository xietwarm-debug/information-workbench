"""
probe_service.py —— 五级探测流水线（移植 se_v06/probe.py 到生产形态）

五级判定（严格区分，01 文档 §2.1）：
  L1 official_entry_reachable : DNS 可解析 + 主机通过 SSRF 校验 + HTTPS 有响应（状态码 <500）
  L2 endpoint_reachable       : 采集入口本身 2xx（或 304）
  L3 sample_obtained          : 至少取到 1 条候选条目/链接/文档
  L4 sample_parsed            : 条目正文或结构化字段达到可用阈值
  L5 lts_stable               : **恒为 None**——单次探测无法证明长期稳定（硬性克制）

三重刹车（§4.3）：
  * 每源 ≤ `requests_budget` 次请求（默认 3：robots + 入口 + 详情）
  * 同主机 ≥ `registry_host_min_interval` 秒（HttpClient 的 HostRateLimiter）
  * 全局每日请求预算（DailyRequestBudget）+ 同源 15 分钟内去重复用缓存

落地：`probe_runs` + `probe_issues` 只追加；`registry_sources.status` 只通过
`health_service.transition_to()`（状态机白名单）改；健康计数交给
`health_service.record_outcome()`（退避/熔断/漂移的唯一写入点）。
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from ..config import settings
from ..db import session_scope
from ..models import Endpoint, utcnow
from . import adapters, guards, health_service, identity, service
from .adapters.base import AdapterContext, UnknownAdapterError
from .fetch import (BudgetExhausted, DailyRequestBudget, RequestBudget, UnsafeURLError, check_robots,
                    daily_budget, default_client, resolve_host, sniff_format)
from .identity import host_of, registrable_domain, url_key
from .models import ProbeIssue, ProbeRun, RegistrySource

MIN_USABLE_TEXT = 300
SCHEMA_VERSION = "se_v06.probe/1"


# ============================================================ 五级 / 能力分
def evaluate_levels(record: dict) -> dict:
    """
    由探测记录重算五级（可审计：同样的记录永远算出同样的结论）。

    `lts_stable` 恒 None；若记录里出现非 None，视为越权声明，另由 `persist_probe` 记 `LTS_OVERCLAIM`。
    """
    dns = record.get("dns") or {}
    request = record.get("request") or {}
    parse = record.get("parse") or {}
    detail = record.get("detail") or {}
    status = record.get("http_status")
    prior = record.get("levels") or {}
    levels = {
        "official_entry_reachable": bool(dns.get("ok")) and status is not None and status < 500,
        "endpoint_reachable": (status is not None and 200 <= status < 300) or status == 304,
        "sample_obtained": bool(prior.get("sample_obtained")) or int(
            record.get("sample_count") or 0) > 0,
        "sample_parsed": bool(prior.get("sample_parsed")),
        "lts_stable": None,
    }
    if detail.get("text_chars") and int(detail["text_chars"]) >= MIN_USABLE_TEXT:
        levels["sample_parsed"] = True          # 详情页正文达标即可升级（每源最多 1 篇）
    if parse.get("kind") in ("feed", "json", "sitemap") and int(record.get("sample_count") or 0):
        levels["sample_obtained"] = True
    return levels


def capability_score(levels: dict) -> int:
    """L1 20 / L2 25 / L3 20 / L4 35（§4.1 的加权）。"""
    return (20 * bool(levels.get("official_entry_reachable"))
            + 25 * bool(levels.get("endpoint_reachable"))
            + 20 * bool(levels.get("sample_obtained"))
            + 35 * bool(levels.get("sample_parsed")))


def capability_class(levels: dict, *, declared_kind: str | None = None,
                     observed_format: str | None = None) -> tuple[int, str]:
    """能力分 → 四档（direct / adapter_needed / limited / manual_only），含声明-实测不符的降档。"""
    score = capability_score(levels)
    mismatch = False
    if observed_format and declared_kind:
        if declared_kind in ("json_api", "xml_api", "sitemap") and observed_format == "html":
            mismatch = True
        if declared_kind in ("rss", "atom") and observed_format not in (
                "rss", "atom", "rdf", "empty", "unknown"):
            mismatch = True
    if mismatch:
        score = min(score, 60)      # 最高只给 adapter_needed
    cls = ("direct" if score >= 90 else
           "adapter_needed" if score >= 60 else
           "limited" if score >= 20 else "manual_only")
    return score, cls


def _recommend(record: dict, *, declared_kind: str | None) -> str:
    failure = record.get("failure") or {}
    stage = failure.get("stage")
    fmt = (record.get("detect") or {}).get("format") or record.get("observed_format")
    levels = record.get("levels") or {}
    if stage == "policy":
        return "人工/授权访问；不纳入自动采集（robots 或服务条款不允许）"
    if stage == "dns":
        return "核对域名是否迁移/过期；不要重试轰炸，人工确认新入口"
    if stage == "budget":
        return "等预算重置或提高 registry.probe_daily_budget；不得绕过预算"
    if stage == "transport":
        return "网络或 TLS 问题：记录后人工确认；SSRF 拦截绝不重试"
    if stage == "http":
        auth = record.get("auth_probe") or {}
        if auth.get("requires_auth"):
            return "需要凭据：申请免费 Key 或以 institutional 模式人工接入"
        return "核对入口是否已迁移（站点改版/URL 变更），人工确认新入口"
    if stage == "adapter":
        return "缺适配器：需要选择器/API 映射（%s）" % failure.get("reason", "")
    if not levels.get("sample_obtained"):
        if fmt == "html" and declared_kind in ("js_render", "html_list"):
            return "HTML 无静态条目 → 需要 JS 渲染（Playwright）或改用 sitemap/官方 API"
        return "入口可达但无结构 → 需专门适配器（选择器/分页/鉴权）"
    if fmt in ("rss", "atom", "rdf"):
        return "直接使用 feed 轮询；保留 ETag/Last-Modified 做增量"
    if fmt == "json":
        return "JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流"
    if fmt == "html":
        return "HTML 列表页 + 详情页正文提取（trafilatura 主、readability/bs4 备）"
    if fmt == "pdf":
        return "PDF 直接下载 + 文本抽取；监控页数/字节漂移"
    if fmt == "csv":
        return "开放数据文件整体下载，按行级主键做增量比对"
    return "人工确认采集方式"


# ============================================================ 持久化
def _new_probe_id() -> str:
    return identity.make_id("probe", datetime.now(timezone.utc).isoformat(),
                            str(time.perf_counter()))


def persist_probe(source_id: str, record: dict, issues: list[dict],
                  *, run_kind: str = "manual", actor: str = "user",
                  probe_id: str | None = None) -> int:
    """
    写 `probe_runs` + `probe_issues`（只追加、不可变）。返回 probe_runs.id（契约 §4 的 probe_run_id）。
    """
    pid = probe_id or record.get("probe_id") or _new_probe_id()
    record["probe_id"] = pid
    # v0.6.1（审计 P1-5）：整条 record 统一走 guards.redact_obj() 再落库。
    # 为什么不是逐字段挑着改：同一份 record 里 final_url / headers / error_message /
    # failure.detail / issues[].message / text_sample 都可能带凭据，挑着改必然漏一个；
    # 递归脱敏后 return 给前端/日志的也是同一份净化记录（单一事实，不出现"库干净但接口脏"）。
    safe = guards.redact_obj(record)
    safe["probe_id"] = pid
    record.clear()
    record.update(safe)
    levels = record.get("levels") or {}
    failure = record.get("failure") or {}
    with session_scope() as session:
        run = ProbeRun(
            probe_id=pid, source_id=source_id, run_kind=run_kind, triggered_by=actor[:40],
            tested_at=health_service._naive(record.get("tested_at")) or utcnow(),  # noqa: SLF001
            official_entry_reachable=bool(levels.get("official_entry_reachable")),
            endpoint_reachable=bool(levels.get("endpoint_reachable")),
            sample_obtained=bool(levels.get("sample_obtained")),
            sample_parsed=bool(levels.get("sample_parsed")),
            lts_stable=None,
            capability_score=record.get("capability_score"),
            capability_class=record.get("capability_class"),
            http_status=record.get("http_status"),
            final_url=guards.redact(guards.redact_url((record.get("final_url") or "")))[:1000]
            or None,
            redirect_count=record.get("redirect_count"),
            content_type=(record.get("content_type") or "")[:120] or None,
            observed_format=(record.get("observed_format") or "")[:16] or None,
            encoding=(record.get("encoding") or "")[:32] or None,
            robots_status=(record.get("robots_status") or "")[:16] or None,
            attempts=int(record.get("attempts") or 0),
            elapsed_ms=record.get("elapsed_ms"),
            bytes_received=record.get("bytes_received"),
            truncated=bool(record.get("truncated")),
            sample_count=record.get("sample_count"),
            text_chars=record.get("text_chars"),
            date_available=bool(record.get("date_available")),
            date_source=(record.get("date_source") or "")[:24] or None,
            failure_stage=(failure.get("stage") or "")[:20] or None,
            failure_reason=(failure.get("reason") or "")[:40] or None,
            failure_detail=(str(failure.get("detail") or "")[:2000]) or None,
            record=record, schema_version=SCHEMA_VERSION)
        session.add(run)
        session.flush()
        run_id = run.id
        seen: set[tuple] = set()
        for issue in issues:
            key = (issue.get("code"), issue.get("field"))
            if key in seen:
                continue
            seen.add(key)
            session.add(ProbeIssue(
                probe_id=pid, source_id=source_id,
                severity=(issue.get("severity") or "warning")[:8],
                code=(issue.get("code") or "UNKNOWN")[:48],
                field=((str(issue["field"])[:60]) if issue.get("field") else None),
                message=(guards.redact(str(issue["message"]))[:600]
                         if issue.get("message") else None),
                evidence_ref=((guards.redact_url(str(issue["evidence_ref"]))[:200])
                              if issue.get("evidence_ref") else None)))
        # 越权声明审计：单次探测不允许出现 lts_stable
        if record.get("lts_stable") is not None or levels.get("lts_stable") is not None:
            session.add(ProbeIssue(probe_id=pid, source_id=source_id, severity="error",
                                   code="LTS_OVERCLAIM", field="lts_stable",
                                   message="单次探测不得声明长期稳定（lts_stable 必须为 None）"))
        session.flush()
    return run_id


def _run_payload(run: ProbeRun) -> dict:
    """把 probe_runs 行渲染成契约 §4 的 result 形状。"""
    rec = run.record or {}
    return {
        "probe_id": run.probe_id, "source_id": run.source_id,
        "tested_at": service.iso_z(run.tested_at), "http_status": run.http_status,
        "dns_ok": bool((rec.get("dns") or {}).get("ok", run.endpoint_reachable)),
        "robots_status": run.robots_status, "observed_format": run.observed_format,
        "levels": {"official_entry_reachable": bool(run.official_entry_reachable),
                   "endpoint_reachable": bool(run.endpoint_reachable),
                   "sample_obtained": bool(run.sample_obtained),
                   "sample_parsed": bool(run.sample_parsed),
                   "lts_stable": None},
        "sample_count": run.sample_count, "text_chars": run.text_chars,
        "date_available": bool(run.date_available),
        "elapsed_ms": run.elapsed_ms, "bytes": run.bytes_received,
        "capability_score": run.capability_score,
        "capability_class": run.capability_class,
        "recommended_strategy": rec.get("recommended_strategy"),
        "failure": ({"stage": run.failure_stage, "reason": run.failure_reason,
                     "detail": run.failure_detail} if run.failure_stage else None),
        "issues": rec.get("issues") or [],
        "adapter": rec.get("adapter"),
        "requests_used": rec.get("requests_used"),
    }


def latest_probe(source_id: str) -> dict | None:
    with session_scope() as session:
        run = health_service.latest_probe_run(session, source_id)
        return _run_payload(run) if run is not None else None


# ============================================================ 主流程
# 凭据类查询参数：**单一实现已迁到** `guards.SENSITIVE_QUERY_KEYS`（本别名只为兼容旧引用）
SENSITIVE_QUERY_KEYS = tuple(guards.SENSITIVE_QUERY_KEYS)


def redact_url(url: str) -> str:
    """
    把 URL 查询串里的密钥类参数替换成 ***，用于落库与前端展示。

    实现已统一到 `guards.redact_url()`（v0.6.1 审计 P1-5：脱敏只能有一个实现，
    否则 probe/import/日志三处口径必然漂移）。保留本函数名是因为 API/测试已引用它。

    为什么必须做：`api_auth` 适配器支持 `query_key` 方式传密钥，而探测记录会保存
    `final_url`——不脱敏就等于把凭据明文写进 `probe_runs`（审计实测可复现）。
    只脱敏值，保留参数名，便于排查"这个源有没有带 key"。
    """
    return guards.redact_url(url)


def _now(now: datetime | None) -> datetime:    return health_service._naive(now) or datetime.now(timezone.utc).replace(tzinfo=None)  # noqa: SLF001


def _dedupe_run(source_id: str, *, minutes: int) -> ProbeRun | None:
    """15 分钟内同源重复探测直接复用缓存结果（契约 §4 的 `cached=true`）。

    注意：导入时写入的 `run_kind='import'` 记录只是"占位"，字段不全
    （无 dns/bytes/capability_score），不能用来命中缓存，否则详情页会出现
    "dns_ok=false 但入口可达"这类自相矛盾的展示。
    """
    with session_scope() as session:
        run = health_service.latest_probe_run(session, source_id)
        if run is None:
            return None
        if str(getattr(run, "run_kind", "") or "") == "import":
            return None
        tested = health_service._naive(run.tested_at)  # noqa: SLF001
        if tested is None:
            return None
        if tested >= _now(None) - timedelta(minutes=max(1, int(minutes))):
            return run
        return None


def probe_source(
    source_id: str,
    *,
    detail: bool | None = None,
    force: bool = False,
    run_kind: str = "manual",
    actor: str = "user",
    requests_budget: int | None = None,
    store_record: bool = True,
    now: datetime | None = None,
    http=None,
    daily: DailyRequestBudget | None = None,
) -> dict:
    """
    对单个源做一次五级探测。

    返回契约 §4 的形状：`{"probe_run_id": int|None, "cached": bool, "result": {...}}`；
    预算耗尽时额外带 `error`，并把原因 `PROBE_BUDGET_EXCEEDED` 写进 probe_runs.failure_reason
    （可审计，不是静默跳过）。
    """
    now_dt = _now(now)
    dedupe_minutes = int(getattr(settings, "registry_probe_dedupe_minutes", 15))
    detail = bool(getattr(settings, "registry_probe_detail", True)) if detail is None else detail
    budget_max = int(requests_budget if requests_budget is not None
                     else getattr(settings, "registry_probe_max_requests", 3))

    with session_scope() as session:
        row = session.get(RegistrySource, source_id)
        if row is None:
            raise service.RegistryError("SOURCE_NOT_FOUND", "来源不存在：%s" % source_id,
                                        {"source_id": source_id}, status=404)
        snapshot = {
            "source_id": row.source_id, "display_name": row.display_name,
            "fingerprint": __import__("app.registry.admission", fromlist=["configuration_fingerprint"]).configuration_fingerprint(row),
            "initially_enabled": bool(row.enabled),
            "endpoint": row.endpoint, "endpoint_kind": row.endpoint_kind,
            "adapter_config": dict(row.adapter_config or {}),
            "etag": row.etag, "last_modified": row.last_modified,
            "observed_format": row.observed_format, "status": row.status,
            "max_items": int(row.max_items or 60), "legacy_ep_id": row.legacy_ep_id,
            "languages": list(row.languages or []),
        }

    if not force:
        cached = _dedupe_run(source_id, minutes=dedupe_minutes)
        if cached is not None:
            return {"probe_run_id": cached.id, "cached": True, "result": _run_payload(cached)}

    if daily is None:
        daily = daily_budget()
    t_start = time.monotonic()
    record: dict = {
        "schema": SCHEMA_VERSION, "probe_id": _new_probe_id(), "source_id": source_id,
        "display_name": snapshot["display_name"], "endpoint": snapshot["endpoint"],
        "endpoint_kind": snapshot["endpoint_kind"], "tested_at": service.iso_z(now_dt),
        "levels": {"official_entry_reachable": False, "endpoint_reachable": False,
                   "sample_obtained": False, "sample_parsed": False, "lts_stable": None},
        "issues": [], "configuration_fingerprint": snapshot["fingerprint"],
    }
    issues: list[dict] = record["issues"]

    if daily.exhausted():
        record["failure"] = {"stage": "budget", "reason": "PROBE_BUDGET_EXCEEDED",
                             "detail": "全局每日请求预算已用尽（%d/%d）"
                                       % (daily.used, daily.limit)}
        record["recommended_strategy"] = _recommend(record, declared_kind=snapshot["endpoint_kind"])
        run_id = persist_probe(source_id, record, issues, run_kind=run_kind, actor=actor) \
            if store_record else None
        return {"probe_run_id": run_id, "cached": False,
                "error": {"code": "PROBE_BUDGET_EXCEEDED",
                          "message": "全局每日请求预算已耗尽",
                          "detail": daily.snapshot()},
                "result": record}

    client = http or default_client(daily=daily, sleep=False)
    budget = RequestBudget(max_requests=budget_max)
    from . import admission
    client.budget = budget
    record["request_stats"] = client.stats
    client.cancel_check = lambda: not admission.probe_execution_check(source_id, snapshot["fingerprint"], snapshot["initially_enabled"]).allowed
    host = host_of(snapshot["endpoint"])

    # ---------------- L1: DNS + SSRF ----------------
    dns = resolve_host(host)
    record["dns"] = {"host": host, "ok": dns.ok, "addresses": dns.addresses,
                     "error": dns.error, "elapsed_ms": dns.elapsed_ms,
                     "registrable_domain": registrable_domain(host)}
    if not dns.ok:
        record["failure"] = {"stage": "dns", "reason": "NXDOMAIN/解析失败", "detail": dns.error}
        record["recommended_strategy"] = _recommend(record, declared_kind=snapshot["endpoint_kind"])
        _finalize_record(record, snapshot, t_start, adapter_name=None)
        run_id = persist_probe(source_id, record, issues, run_kind=run_kind, actor=actor) \
            if store_record else None
        _apply_outcome(source_id, record, ok=False, error_type="DNS", now=now_dt,
                       run_kind=run_kind, probe_id=record["probe_id"])
        return {"probe_run_id": run_id, "cached": False, "result": record}

    try:
        from .fetch import assert_safe_url
        assert_safe_url(snapshot["endpoint"])
    except UnsafeURLError as exc:
        record["failure"] = {"stage": "policy", "reason": "SSRF_BLOCKED",
                             "detail": str(exc)[:300]}
        record["policy_blocked"] = True
        record["recommended_strategy"] = "该主机解析到非公网地址，按安全策略拒绝，不重试"
        _finalize_record(record, snapshot, t_start, adapter_name=None)
        run_id = persist_probe(source_id, record, issues, run_kind=run_kind, actor=actor) \
            if store_record else None
        _apply_outcome(source_id, record, ok=False, error_type="BLOCKED", now=now_dt,
                       run_kind=run_kind, probe_id=record["probe_id"])
        return {"probe_run_id": run_id, "cached": False, "result": record}

    # ---------------- robots ----------------
    verdict = None
    try:
        verdict = check_robots(snapshot["endpoint"], client.ua, client.get_text_probe)
    except Exception as exc:  # noqa: BLE001 —— 预算不足或取回失败都不能中断探测
        record["robots"] = {"status": "unavailable",
                            "note": "%s: %s" % (type(exc).__name__, str(exc)[:200])}
        record["robots_status"] = "unavailable"
    else:
        record["robots"] = verdict.as_dict()
        if verdict.crawl_delay and verdict.crawl_delay > client.limiter.min_interval:
            client.limiter.min_interval = float(verdict.crawl_delay)
            record["robots"]["applied_crawl_delay"] = verdict.crawl_delay
        record["robots_status"] = verdict.status

    if verdict is not None and verdict.status == "disallowed":
        record["failure"] = {"stage": "policy", "reason": "ROBOTS_DISALLOW",
                             "detail": verdict.robots_url}
        record["policy_blocked"] = True
        record["recommended_strategy"] = "仅人工访问/申请授权；程序化采集不执行"
        issues.append({"code": "ROBOTS_DISALLOW", "severity": "error", "field": "robots.txt",
                       "message": "robots.txt 明确禁止采集该路径：%s" % (verdict.robots_url or ""),
                       "evidence_ref": verdict.robots_url})
        _finalize_record(record, snapshot, t_start, adapter_name=None)
        _apply_outcome(source_id, record, ok=False, error_type="ACCESS_RESTRICTED", now=now_dt,
                       run_kind=run_kind, probe_id=record["probe_id"], policy_blocked=True)
        run_id = persist_probe(source_id, record, issues, run_kind=run_kind, actor=actor) \
            if store_record else None
        return {"probe_run_id": run_id, "cached": False, "result": record}

    # ---------------- 适配器 ----------------
    adapter = None
    try:
        adapter = adapters.resolve_adapter(snapshot["endpoint_kind"],
                                          observed_format=snapshot["observed_format"])
    except UnknownAdapterError as exc:
        record["failure"] = {"stage": "adapter", "reason": "UNKNOWN_ADAPTER_KIND",
                             "detail": str(exc)[:300]}
        issues.append({"code": "UNKNOWN_ADAPTER_KIND", "severity": "error",
                       "field": "endpoint_kind", "message": str(exc)[:300]})
        record["recommended_strategy"] = _recommend(record, declared_kind=snapshot["endpoint_kind"])
        _finalize_record(record, snapshot, t_start, adapter_name=None)
        run_id = persist_probe(source_id, record, issues, run_kind=run_kind, actor=actor) \
            if store_record else None
        _apply_outcome(source_id, record, ok=False, error_type="ADAPTER", now=now_dt,
                       run_kind=run_kind, probe_id=record["probe_id"])
        return {"probe_run_id": run_id, "cached": False, "result": record}

    # ---------------- js_render 总闸（默认禁用，审计 P1-6） ----------------
    # 为什么在 probe 侧硬闸而不是"由适配器自己判断"：适配器的 `page.goto` 会自行跟随 30x
    # 并加载页面内任意子资源（含 169.254.169.254 / 内网 / file: / data:），一旦启用就等于
    # 绕过逐跳 SSRF。本文件**不在** adapters/（另一位工程师负责接线 page.route 守卫），
    # 所以这里保持"未实现即禁用"：禁用时不发任何请求，也不把"没渲染"当成功。
    if str(getattr(adapter, "kind", "")) == "js_render" and not guards.js_render_enabled():
        record["failure"] = {"stage": "policy", "reason": "JS_RENDER_DISABLED",
                             "detail": "Playwright 渲染默认禁用（IW_REGISTRY_JS_RENDER=false）；"
                                       "启用前必须先接线 page.route 子请求守卫"}
        record["reason_code"] = "JS_RENDER_DISABLED"
        record["js_render"] = {"enabled": False, "routed": False,
                               "subrequest_guard": "guards.route_guard"}
        issues.append({"code": "JS_RENDER_DISABLED", "severity": "warning",
                       "field": "endpoint_kind",
                       "message": "该源声明 js_render，但渲染总闸关闭（默认策略）；"
                                  "已改用其他适配器或人工路径，不得声称已解析渲染内容"})
        _finalize_record(record, snapshot, t_start, adapter_name=adapter.adapter_name)
        _apply_outcome(source_id, record, ok=False, error_type="ADAPTER", now=now_dt,
                       run_kind=run_kind, probe_id=record["probe_id"])
        run_id = persist_probe(source_id, record, issues, run_kind=run_kind, actor=actor) \
            if store_record else None
        return {"probe_run_id": run_id, "cached": False, "result": record}

    ctx = AdapterContext(source_id=source_id, endpoint_url=snapshot["endpoint"],
                         config=snapshot["adapter_config"], http=client, budget=budget,
                         etag=None, last_modified=None,
                         max_items=snapshot["max_items"], now=now_dt,
                         kind=snapshot["endpoint_kind"])
    result = adapter.probe(ctx)
    record.update({
        "adapter": adapter.adapter_name, "adapter_kind": adapter.kind,
        "degradation_path": adapter.degradation_path,
        "http_status": result.http_status, "final_url": result.final_url,
        "content_type": result.content_type, "observed_format": result.observed_format,
        "encoding": result.encoding, "truncated": result.truncated,
        "sample_count": result.sample_count, "text_chars": result.text_chars,
        "date_available": result.date_available, "date_source": result.date_source,
        "levels": dict(result.levels, lts_stable=None),
        "detect": result.raw.get("detect") or {},
        "requests_used": budget.used, "bytes_received": result.bytes_received,
        "elapsed_ms": result.elapsed_ms, "etag": result.etag,
        "last_modified": result.last_modified,
    })
    if result.raw:
        record["parse"] = result.raw
    if result.raw.get("auth_probe"):
        record["auth_probe"] = result.raw["auth_probe"]
    issues.extend(result.issues)
    if result.reason_code:
        record["reason_code"] = result.reason_code
    if not result.ok:
        record["failure"] = {"stage": _failure_stage(result), "reason": result.error_type,
                             "detail": (result.error_message or "")[:500]}

    # ---------------- MIME 交叉校验（与格式检测共用同一份证据） ----------------
    # 关键约束：**格式结论不在这里产生**。`detect.format` 来自 `fetch.sniff_format()`（唯一来源），
    # 这里只用 `guards.check_mime()` 比对"声明的 Content-Type vs 实测格式/magic 证据"，
    # 因此不会出现"probe 说 json、mime 检查说 html"这类互相矛盾的两套结论。
    mime_mismatch = False
    if result.http_status is not None and result.http_status < 400:
        detect = result.raw.get("detect") or {}
        verdict = guards.check_mime(result.content_type or "",
                                    sniffed_format=detect.get("format"),
                                    evidence=detect.get("evidence") or [])
        record["mime"] = verdict.as_dict()
        record["mime_mismatch"] = not verdict.ok
        mime_mismatch = not verdict.ok
        if mime_mismatch:
            issues.append({"code": "MIME_MISMATCH", "severity": "warning",
                           "field": "content_type",
                           "message": "声明 Content-Type=%r 与实际内容不一致（%s：%s）；"
                                      "按不匹配留痕处理，不静默解析"
                                      % (verdict.declared, verdict.issue,
                                         ",".join(verdict.evidence[:3]))})

    # ---------------- 详情页样本（每源最多 1 次请求；MIME 不匹配时不追正文） ----------------
    if detail and result.ok and result.sample_obtained and not result.sample_parsed \
            and budget.remaining > 0 and not mime_mismatch:
        target = adapter.detail_url(result)
        if target and url_key(target) != url_key(snapshot["endpoint"]):
            drec = _probe_detail(target, client, budget, record, snapshot)
            if drec and int(drec.get("text_chars") or 0) >= MIN_USABLE_TEXT:
                record["levels"]["sample_parsed"] = True

    record["requests_used"] = budget.used
    record["request_stats"] = dict(client.stats)
    record["levels"] = evaluate_levels(record)
    if mime_mismatch:
        # 声明与内容不符 → 不得声称"已解析"（否则等于静默接受 html 冒充 json）
        record["levels"]["sample_parsed"] = False
    record["recommended_strategy"] = _recommend(record, declared_kind=snapshot["endpoint_kind"])
    _finalize_record(record, snapshot, t_start, adapter_name=adapter.adapter_name)
    if not record.get("failure") and not record["levels"]["sample_parsed"]:
        record["failure"] = {"stage": "parse", "reason": "PARSE",
                             "detail": "入口可达但字段/正文不足以稳定入库"}

    _apply_outcome(source_id, record, ok=bool(result.ok), error_type=result.error_type,
                   now=now_dt, run_kind=run_kind, probe_id=record["probe_id"])
    run_id = persist_probe(source_id, record, issues, run_kind=run_kind, actor=actor) \
        if store_record else None
    return {"probe_run_id": run_id, "cached": False, "result": record}


def _failure_stage(result) -> str:
    if result.error_type == "DNS":
        return "dns"
    if result.error_type in ("BLOCKED", "ACCESS_RESTRICTED"):
        return "policy"
    if result.error_type in ("AUTH_REQUIRED", "PAID_REQUIRED"):
        return "http"
    if result.error_type in ("TIMEOUT", "NETWORK", "TOO_LARGE"):
        return "transport"
    if result.error_type == "PARSE":
        return "parse"
    if result.error_type in ("ADAPTER", "CONFIG"):
        return "adapter"
    if result.http_status is not None and result.http_status >= 400:
        return "http"
    return "parse"


def _probe_detail(target: str, client, budget: RequestBudget, record: dict,
                  snapshot: dict) -> dict | None:
    """取一篇详情页（唯一的"第 3 次请求"），只用于判定 sample_parsed 与正文长度。"""
    from .fetch import assert_safe_url
    try:
        assert_safe_url(target)
    except UnsafeURLError as exc:
        record["detail"] = {"url": target, "blocked": str(exc)[:200]}
        return None
    out = client.get(target)
    drec: dict = {"url": target, "http_status": out.status,
                  "bytes": out.bytes_received, "elapsed_ms": out.total_ms}
    if not out.ok or not out.content:
        drec["error"] = out.error_message or ("HTTP %s" % out.status)
        record["detail"] = drec
        return None
    det = sniff_format(out.content, out.content_type)
    drec["format"] = det.fmt
    # 详情页这一步有真实 body，可以做 magic-byte 交叉校验（同一函数 guards.check_mime）
    detail_mime = guards.check_mime(out.content_type, body=out.content)
    drec["mime"] = detail_mime.as_dict()
    if not detail_mime.ok:
        # 声明与字节不符：留痕并**不**喂给正文抽取器（不静默解析）
        drec["mime_mismatch"] = True
        drec["text_chars"] = 0
        record["detail"] = drec
        return drec
    if det.fmt == "pdf":
        from .adapters.pdf import extract_pdf_text
        pdf = extract_pdf_text(out.content)
        drec["text_chars"] = pdf.chars
        drec["extractor"] = pdf.extractor
        if pdf.reason_code:
            drec["reason_code"] = pdf.reason_code
    elif det.fmt in ("html", "text"):
        from .adapters.html import extract_content, extract_date
        html = out.content.decode(det.encoding or "utf-8", "replace")
        ext = extract_content(html, target, config=snapshot.get("adapter_config") or {})
        drec["extract_adapter"] = ext["adapter"]
        drec["extract_attempts"] = ext["attempts"]
        drec["text_chars"] = len(ext["text"])
        drec["text_sample"] = ext["text"][:600]
        drec["date"] = extract_date(html, target)
    else:
        drec["text_chars"] = 0
    record["detail"] = drec
    return drec


def _finalize_record(record: dict, snapshot: dict, t_start: float, *, adapter_name) -> None:
    """补齐耗时/能力分/审计字段（所有返回路径都要经过，避免半成品记录）。"""
    record["attempts"] = int((record.get("request_stats") or {}).get("attempts", 0))
    record["requests_used"] = record["attempts"]
    record.setdefault("elapsed_ms", int((time.monotonic() - t_start) * 1000))
    levels = record.get("levels") or {"official_entry_reachable": False,
                                     "endpoint_reachable": False,
                                     "sample_obtained": False, "sample_parsed": False}
    record["levels"] = dict(levels, lts_stable=None)
    score, cls = capability_class(levels, declared_kind=snapshot["endpoint_kind"],
                                  observed_format=record.get("observed_format"))
    record["capability_score"] = score
    record["capability_class"] = cls
    record.setdefault("recommended_strategy",
                      _recommend(record, declared_kind=snapshot["endpoint_kind"]))
    record["kind_format_mismatch"] = bool(cls == "adapter_needed" and adapter_name)
    record.setdefault("reproducible", "POST /api/v1/registry/sources/%s/probe"
                     % snapshot["source_id"])


def _apply_outcome(source_id: str, record: dict, *, ok: bool, error_type: str | None,
                   now: datetime, run_kind: str, probe_id: str | None,
                   policy_blocked: bool = False) -> None:
    """
    把探测事实落到健康层与状态机（唯一写入口）。

    状态目标：
      * 四真          → verified
      * robots/policy → suspended
      * 404/410       → dead
      * 401/403/451   → degraded（连击 2 次才 suspended，由 health 层判）
      * 其余可达      → probed（条目/正文不足）
    """
    levels = record.get("levels") or {}
    failure = record.get("failure") or {}
    http_status = record.get("http_status")
    with session_scope() as session:
        from sqlalchemy import text
        from .admission import configuration_fingerprint
        session.execute(text("BEGIN IMMEDIATE"))
        row = session.get(RegistrySource, source_id)
        if row is None:
            return
        if record.get("configuration_fingerprint") != configuration_fingerprint(row):
            record["failure"] = {"stage": "configuration", "reason": "PROBE_CONFIG_MISMATCH",
                                 "detail": "Source configuration changed while probing"}
            record.setdefault("levels", {})["sample_parsed"] = False
            return
        # ---- 源字段：观测格式 / robots / 增量头（双写 legacy endpoint，不变量 C10）
        if record.get("observed_format"):
            row.observed_format = str(record["observed_format"])[:16]
        legal = dict(row.legal or {})
        if record.get("robots_status"):
            legal["robots_status"] = record["robots_status"]
        legal["last_probe_at"] = record.get("tested_at")
        row.legal = legal
        # Bind the observed robots decision only after checking the probed config
        # under the write lock; never bless a concurrent endpoint/policy edit.
        record["configuration_fingerprint"] = configuration_fingerprint(row)
        # Probe validators remain in ProbeRun.record. A probe does not ingest
        # its sample and must never advance the collection checkpoint.

        # ---- 状态机
        target = None
        if policy_blocked or failure.get("reason") == "ROBOTS_DISALLOW":
            target, reason_code = "suspended", "ROBOTS_DISALLOW"
            reason = "robots.txt 禁止采集，已停采（可人工恢复）"
            health_service.enqueue_review(session, "source", source_id, "ROBOTS_DISALLOW",
                                          severity="error", probe_id=probe_id,
                                          evidence={"robots": record.get("robots")})
        elif http_status in (404, 410):
            target, reason_code = "dead", "GONE"
            reason = "入口返回 HTTP %s，判定下线" % http_status
        elif http_status in (401, 403, 451):
            target, reason_code = "degraded", "AUTH_WALL"
            reason = "入口返回 HTTP %s（需要凭据或已加访问限制）" % http_status
            health_service.enqueue_review(session, "source", source_id, "AUTH_REQUIRED",
                                          severity="warning", probe_id=probe_id,
                                          evidence={"http_status": http_status})
        elif levels.get("sample_parsed"):
            target, reason_code, reason = "verified", "PROBE_OK", "五级判定全部达成"
        elif levels.get("endpoint_reachable"):
            target, reason_code = "probed", "SAMPLE_INSUFFICIENT"
            reason = "入口可达但条目/正文不足（能力档 %s）" % record.get("capability_class")
            health_service.enqueue_review(session, "source", source_id, "ADAPTER_REQUIRED",
                                          severity="warning", probe_id=probe_id,
                                          evidence={"capability_class":
                                                    record.get("capability_class"),
                                                    "observed_format":
                                                    record.get("observed_format")})
        if target:
            health_service.transition_to(session, row, target, reason_code=reason_code,
                                         reason=reason, actor="probe", probe_id=probe_id)
            record["status_after"] = row.status
        session.flush()

    date_cov = 1.0 if record.get("date_available") else 0.0
    health_service.record_outcome(
        source_id, ok=bool(levels.get("sample_parsed")) and not policy_blocked,
        error_type=error_type, http_status=http_status,
        items=int(record.get("sample_count") or 0),
        text_chars=float(record.get("text_chars") or 0),
        date_coverage=date_cov, observed_format=record.get("observed_format"),
        elapsed_ms=int(record.get("elapsed_ms") or 0),
        bytes_received=int(record.get("bytes_received") or 0),
        now=now, probe_id=probe_id, advance_next_run=False)


# ============================================================ 批量
def probe_many(source_ids: list[str], *, concurrency: int = 4, detail: bool = True,
               run_kind: str = "scheduled", global_budget: dict | None = None,
               limit: int | None = None, force: bool = False,
               actor: str = "scheduler") -> dict:
    """
    批量探测（后台任务/CLI/测试共用）。

    `global_budget={"max_requests": n}` 是本轮上限（默认 40 × 每源预算），
    与每日预算一起构成"不会把站点打爆"的双保险。
    """
    ids = list(dict.fromkeys(source_ids or []))
    if limit:
        ids = ids[: int(limit)]
    per_source = int(getattr(settings, "registry_probe_max_requests", 3))
    cap = int((global_budget or {}).get("max_requests", per_source * max(1, len(ids))))
    daily = daily_budget()
    batch_budget = RequestBudget(cap, scope="probe_batch")
    ran = {"attempted": 0, "ok": 0, "failed": 0, "cached": 0, "budget_limited": 0}
    used = {"requests": 0}
    lock = threading.Lock()

    def _one(sid: str) -> dict:
        with lock:
            if used["requests"] >= cap or daily.exhausted():
                ran["budget_limited"] += 1
                return {"source_id": sid, "ok": False,
                        "error": {"code": "PROBE_BUDGET_EXCEEDED", "message": "本轮/每日预算耗尽"}}
        try:
            class BatchDaily:
                def take(self, n=1):
                    with lock:
                        if batch_budget.remaining < n:
                            raise BudgetExhausted("probe_batch", cap)
                        daily.take(n)
                        batch_budget.take(n)
                def exhausted(self): return batch_budget.remaining <= 0 or daily.exhausted()
                @property
                def remaining(self): return min(batch_budget.remaining, daily.remaining)
                def snapshot(self): return daily.snapshot()
            res = probe_source(sid, detail=detail, run_kind=run_kind, actor=actor, force=force, daily=BatchDaily())
        except service.RegistryError as exc:
            return {"source_id": sid, "ok": False,
                    "error": {"code": exc.code, "message": exc.message}}
        with lock:
            ran["attempted"] += 1
            if res.get("cached"):
                ran["cached"] += 1
            level = (res.get("result") or {}).get("levels") or {}
            if res.get("error") or not level.get("sample_parsed"):
                ran["failed"] += 1
            else:
                ran["ok"] += 1
            used["requests"] += int((res.get("result") or {}).get("requests_used") or per_source)
        out = {"source_id": sid, "ok": bool(res.get("probe_run_id")),
               "probe_run_id": res.get("probe_run_id"), "cached": bool(res.get("cached")),
               "levels": ((res.get("result") or {}).get("levels"))}
        if res.get("error"):
            out["error"] = res["error"]
        return out

    if concurrency <= 1:
        results = [_one(sid) for sid in ids]
    else:
        with ThreadPoolExecutor(max_workers=max(1, concurrency)) as ex:
            results = list(ex.map(_one, ids))
    return {"summary": ran, "results": results,
            "budget": {"cap": cap, "used": batch_budget.used, "daily": daily.snapshot()}}
