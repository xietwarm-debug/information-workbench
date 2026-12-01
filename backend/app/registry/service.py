"""
registry/service.py —— 注册中心业务层（CRUD / 状态机 / 质量分 / 分组与独立性 / 导出）

为什么这一层要做“策略集中”：
- 状态机、质量权重、枚举白名单是 v0.6 与 07/08 交付物可比的前提（architecture_v06 附录 B），
  常量只放在这里，任何其它模块**不得**自己写一遍取值；
- 状态写入的唯一入口是本文件的 `transition()`：04 文档 §7 的不变量 I5 要求
  “未验证源不得进入生产”，绕过这里直接给 `row.status` 赋值就是绕过治理；
- 独立性计数必须能同时给出 org 级（信号）与 group 级（事件）两个口径，
  所以查询都从 `registry_sources.independence_key / source_group_id` 反范式列出发，避免实时 join。

DB 会话由调用方（API 层）用 `session_scope()` 提供，本层不自己开事务边界。
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import utcnow
from . import identity
from .models import (ImportBatch, Organization, ProbeRun, RegistryChannel, RegistrySource,
                     ReviewQueueItem, SourceGroup, SourceGroupMember, SourceHealth,
                     SourceStatusHistory)

# ============================================================ 常量（逐值对齐 se_v06.registry）
SOURCE_KINDS = (
    "rss", "atom", "json_api", "xml_api", "open_data", "html_list", "html_detail",
    "pdf_doc", "sitemap", "js_render", "calendar", "email", "manual_only",
    # ---- v0.6.1 新增接入方式（Stage D）----
    "sdmx", "github_releases", "changelog_diff",
)
ACCESS_MODES = ("open", "free_key", "institutional", "manual", "blocked", "unknown")
STATUSES = ("candidate", "probed", "verified", "active", "degraded", "suspended", "dead",
            "retired")
DOMAIN_CATEGORIES = ("ai_compute", "research", "macro_econ", "gov_policy", "listed_filings",
                     "jobs_demand", "engineering", "energy_env", "social_pop", "health", "other")
OBSERVED_FORMATS = ("rss", "atom", "rdf", "xml_other", "json", "html", "pdf", "csv", "text",
                    "binary", "empty", "unknown", "not_probed")
PUBLISHER_ROLES = ("primary", "index", "aggregator", "mirror", "syndication", "republisher",
                   "manual")
GROUP_REASONS = ("single", "same_org_multi_channel", "same_research_multiple_indexes",
                 "mirror_site", "syndication", "translation", "parent_subsidiary",
                 "html_and_pdf_same_notice", "code_repo_and_project_site")
QUALITY_TIERS = ("A", "B", "C", "D", "E")
ADAPTER_NAMES = ("feed_default", "json_generic", "sitemap_default", "html_trafilatura",
                 "html_readability", "html_selector", "pdf_pymupdf", "playwright_render", "manual",
                 # v0.6.1：SDMX 统计、GitHub Releases、更新日志差分
                 "sdmx", "github_releases", "changelog_diff")
REVIEW_STATES = ("open", "in_progress", "resolved", "rejected", "expired")
SORT_OPTIONS = ("quality_desc", "quality_asc", "name_asc", "updated_desc", "status_asc",
                "probe_desc")

# 错误类型：与既有 collection_jobs.error_type 的 16 个取值一一对应（不得增删）
ERROR_TYPES = ("DNS", "BLOCKED", "TIMEOUT", "NETWORK", "TOO_LARGE", "HTTP", "PARSE", "CONFIG",
               "AUTH", "ACCESS_RESTRICTED", "AUTH_REQUIRED", "PAID_REQUIRED", "ADAPTER",
               "PAUSED", "INTERNAL", "UNKNOWN")

# 状态迁移白名单：逐字移植 se_v06.registry.STATUS_TRANSITIONS。
# 不在表内的迁移一律 409 INVALID_STATUS_TRANSITION，并且**自动**入复核队列
# （架构 §6.2：自动化不得绕过人工判断）。
STATUS_TRANSITIONS: dict[str, set[str]] = {
    "candidate": {"probed", "retired"},
    "probed": {"verified", "likely_dead", "retired", "candidate"},
    "verified": {"active", "degraded", "suspended", "dead", "retired"},
    "active": {"degraded", "suspended", "dead", "retired"},
    "degraded": {"active", "suspended", "dead", "retired"},
    "suspended": {"active", "dead", "retired"},
    "dead": {"retired", "verified"},
    "retired": set(),
    "likely_dead": {"dead", "verified", "retired"},
}

QUALITY_WEIGHTS = identity.QUALITY_WEIGHTS

# 导出/导入共用的列序列（= se_v06.gemini_validate.CSV_COLUMNS + channel_id/group_reason），
# 目的是让 export → 修改 → import 能闭环，不再产生第二套列名。
CSV_COLUMNS = [
    "source_id", "organization_id", "publisher_id", "channel_id", "source_group_id",
    "independence_key", "group_reason", "display_name", "organization_name", "publisher_name",
    "publisher_role", "country", "languages", "domain_category", "endpoint", "endpoint_kind",
    "observed_format", "access_mode", "status", "probe_http_status", "probe_sample_obtained",
    "probe_sample_parsed", "probe_text_chars", "probe_date_available", "quality_score",
    "quality_tier", "needs_manual_review", "evidence_urls", "notes",
]

# 导入时用于判定的“可变字段”（其余字段（如 created_at）不参与 diff）
TRACKED_FIELDS = (
    "display_name", "organization_id", "publisher_key", "publisher_name", "source_group_id",
    "independence_key", "publisher_role", "role", "endpoint", "endpoint_kind", "observed_format",
    "access_mode", "languages", "country", "domain_category", "status", "quality_score",
    "quality_tier", "quality_dims", "adapter", "adapter_config", "legal", "rate_policy",
    "evidence", "notes", "auth_notes", "alt_endpoints",
)


def role_of(row: RegistrySource) -> str:
    """
    发布者角色的读取口径：`publisher_role` 优先，退回早期草稿列 `role`。
    独立性计数只认 primary（书目索引/聚合器不是一手来源），因此读取口径必须统一。
    """
    return (getattr(row, "publisher_role", None) or getattr(row, "role", None) or "primary")


# ============================================================ 开关 / 时间
class RegistryError(Exception):
    """业务异常：API 层统一翻译成 {"error": {"code","message","detail"}} 信封。"""

    def __init__(self, code: str, message: str, detail: Any = None, status: int = 422):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail
        self.status = status


def registry_enabled() -> bool:
    """
    settings.registry.enabled 的读取点。

    config.py 是共享文件（由 lead 负责），所以这里**防御式**读进程级属性：
    `IW_REGISTRY_ENABLED`/`settings.registry_enabled` 尚未加进 config.py 时默认开启，
    加上之后无需再改本模块。契约 §10 要求关闭时返回 503 REGISTRY_DISABLED。
    """
    return bool(getattr(settings, "registry_enabled", True))


def iso_z(dt: datetime | None) -> str | None:
    """契约 §0：时间一律 ISO8601 UTC 字符串（带 Z）。"""
    if dt is None:
        return None
    return (dt.isoformat() + ("" if dt.tzinfo else "Z")) if dt.tzinfo is None else dt.isoformat()


def _as_naive(dt: datetime | None) -> datetime | None:
    """统一成 naive UTC，专门用于"库内 naive 值 vs 代码里 aware 值"的比较。

    典型场景：`source_health.backoff_until` 从 SQLite 读出来是 naive，
    而 `utcnow()` 在部分调用点返回 aware——直接 `>` 会抛 TypeError（P0 缺陷来源）。
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def parse_dt(value: Any) -> datetime | None:
    """把导入文件里的时间字符串解析成 naive UTC（库里统一存 naive）。"""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value
    try:
        txt = str(value).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(txt)
    except ValueError:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


# ============================================================ 状态机
def can_transition(from_status: str | None, to_status: str) -> bool:
    if not to_status:
        return False
    if from_status == to_status:
        return True
    return to_status in STATUS_TRANSITIONS.get(from_status or "", set())


def transition(session: Session, row: RegistrySource, to_status: str, *,
               reason_code: str, reason: str, actor: str,
               probe_id: str | None = None) -> dict:
    """
    唯一允许的状态写入口：白名单校验 + `source_status_history` 留痕。
    返回 {from, to, changed}；非法迁移抛 ValueError（由 API 层翻译成 409）。
    """
    frm = row.status
    if frm == to_status:
        return {"from": frm, "to": to_status, "changed": False}
    if not can_transition(frm, to_status):
        raise ValueError("INVALID_STATUS_TRANSITION:%s->%s" % (frm, to_status))
    row.status = to_status
    row.status_changed_at = utcnow()
    session.add(SourceStatusHistory(source_id=row.source_id, from_status=frm, to_status=to_status,
                                   reason_code=reason_code, reason=reason, actor=actor,
                                   probe_id=probe_id))
    return {"from": frm, "to": to_status, "changed": True}


def record_initial_status(session: Session, source_id: str, to_status: str, *,
                          actor: str = "import", reason_code: str = "initial_import",
                          reason: str = "首次导入") -> None:
    """首次建行时的状态留痕（from_status=None），保证详情页的 history 不为空。"""
    session.add(SourceStatusHistory(source_id=source_id, from_status=None, to_status=to_status,
                                   reason_code=reason_code, reason=reason, actor=actor))


def record_governance_change(session: Session, row: RegistrySource,
                             changed: dict[str, tuple[Any, Any]], *, actor: str = "user",
                             reason_code: str = "MANUAL_PATCH") -> None:
    """
    非状态类治理动作（改 publisher_role / access_mode / 质量覆盖…）的留痕。

    为什么复用 `source_status_history` 而不新建 audit 表：v0.6 的审计要求是“谁、何时、
    依据什么”，这张表已有 actor/reason_code/reason/时间戳四要素；用 from=to=当前状态的
    一行表示“纯属性变更”，既不改表结构，也不会被误读成状态迁移。
    """
    if not changed:
        return
    detail = "; ".join("%s: %s → %s" % (k, v[0], v[1]) for k, v in changed.items())
    session.add(SourceStatusHistory(source_id=row.source_id, from_status=row.status,
                                    to_status=row.status, reason_code=reason_code,
                                    reason=detail[:2000], actor=actor))


# ============================================================ 质量分
def quality_payload(row: RegistrySource) -> dict:
    dims = identity.normalized_dims(row.quality_dims or {})
    out = {"score": row.quality_score, "tier": row.quality_tier}
    out.update(dims)
    return out


def recompute_quality(row: RegistrySource, overrides: dict | None = None) -> tuple[float, str]:
    """按六维重算质量分；overrides 覆盖单维（治理动作 quality_overrides）。"""
    dims = dict(row.quality_dims or {})
    for k, v in (overrides or {}).items():
        if k in identity.QUALITY_WEIGHTS and v is not None:
            dims[k] = v
    dims = identity.normalized_dims(dims)
    score, tier = identity.quality_score(dims)
    row.quality_dims = dims
    row.quality_score = score
    row.quality_tier = tier
    return score, tier


def quality_from_probe(probe: dict | None, *, authority: float = 0.5, legal: float = 0.5) -> dict:
    """
    用探测事实推导六维（导入时没有人工分数、只有 probe 时使用）。
    stability 走单次探测上限（identity.normalized_dims 里统一裁剪）。
    """
    p = probe or {}
    access = 0.0
    if p.get("endpoint_reachable"):
        access += 0.6
    if not p.get("failure_reason"):
        access += 0.2
    if p.get("sample_obtained"):
        access += 0.2
    metadata = 0.0
    if p.get("sample_parsed"):
        metadata += 0.5
    if p.get("date_available"):
        metadata += 0.3
    if (p.get("text_chars") or 0) >= 300:
        metadata += 0.2
    return {"access": round(min(1.0, access), 3), "metadata": round(min(1.0, metadata), 3),
            "freshness": 0.5 if p.get("date_available") else 0.2,
            "authority": authority, "stability": 0.5 if p.get("sample_parsed") else 0.0,
            "legal": legal}


# ============================================================ 健康
def health_payload(row: RegistrySource, health: SourceHealth | None,
                   now: datetime | None = None) -> dict:
    now = _as_naive(now or utcnow())
    h = health
    breaker = (h.breaker_state if h is not None else None) or "closed"
    # 库内 DateTime 是 naive（SQLite 不存时区），而 utcnow() 可能是 aware：
    # 直接比较会抛 TypeError（实测：一次探测失败后列表页必然 500）。统一转 naive 再比。
    backoff_until = _as_naive(h.backoff_until if h is not None else None)
    failures = (h.consecutive_failures if h is not None else 0) or 0
    if breaker == "open":
        state = "breaker_open"
    elif backoff_until and backoff_until > now:
        state = "backoff"
    elif failures > 0:
        state = "failing"
    elif row.status in ("suspended", "dead", "retired"):
        state = row.status
    else:
        state = "healthy"
    return {
        "state": state,
        "consecutive_failures": failures,
        "breaker_state": breaker,
        "next_run_at": iso_z(row.next_run_at),
        "backoff_until": iso_z(backoff_until),
        "drift_score": (h.drift_score if h is not None else 0.0) or 0.0,
        "drift_flags": (h.drift_flags if h is not None else None) or [],
        "last_error": (h.last_error_type if h is not None else None),
    }


def probe_payload(run: ProbeRun | None) -> dict:
    if run is None:
        return {"tested_at": None, "http_status": None, "sample_obtained": False,
                "sample_parsed": False, "sample_count": None, "text_chars": None,
                "date_available": False, "elapsed_ms": None, "bytes": None,
                "failure_stage": None, "failure_reason": None, "lts_stable": None}
    return {
        "tested_at": iso_z(run.tested_at), "http_status": run.http_status,
        "dns_ok": bool(run.endpoint_reachable), "sample_obtained": bool(run.sample_obtained),
        "sample_parsed": bool(run.sample_parsed), "sample_count": run.sample_count,
        "text_chars": run.text_chars, "date_available": bool(run.date_available),
        "elapsed_ms": run.elapsed_ms, "bytes": run.bytes_received,
        "failure_stage": run.failure_stage, "failure_reason": run.failure_reason,
        "lts_stable": run.lts_stable, "capability_score": run.capability_score,
        "capability_class": run.capability_class, "observed_format": run.observed_format,
    }


# ============================================================ 序列化
def source_card(row: RegistrySource, *, org: Organization | None = None,
                group: SourceGroup | None = None, probe: ProbeRun | None = None,
                health: SourceHealth | None = None, needs_review: bool = False) -> dict:
    """契约 §1 的列表项形状（详情页在此之上追加 identity/probes 等块）。"""
    return {
        "source_id": row.source_id,
        "display_name": row.display_name,
        "organization_id": row.organization_id,
        "organization_name": (org.display_name if org is not None else None),
        "publisher_id": row.publisher_key,
        "publisher_name": row.publisher_name,
        "publisher_role": role_of(row),
        "source_group_id": row.source_group_id,
        "group_reason": (group.group_reason if group is not None else None),
        "independence_key": row.independence_key,
        "country": row.country,
        "languages": row.languages or [],
        "domain_category": row.domain_category,
        "endpoint": row.endpoint,
        "endpoint_kind": row.endpoint_kind,
        "observed_format": row.observed_format,
        "access_mode": row.access_mode,
        "status": row.status,
        "quality": quality_payload(row),
        "probe": probe_payload(probe),
        "health": health_payload(row, health),
        "needs_manual_review": bool(needs_review),
        "updated_at": iso_z(row.updated_at),
    }


def source_detail_extra(row: RegistrySource) -> dict:
    """契约 §2 中 `source` 块额外要求的字段。"""
    adapter = {"name": row.adapter, "config": row.adapter_config or {},
               "degradation_path": (row.schedule_rule or {}).get("degradation_path")}
    return {
        "alt_endpoints": row.alt_endpoints or [],
        "auth_notes": row.auth_notes or "",
        "rate_policy": row.rate_policy or {},
        "legal": row.legal or {},
        "adapter": adapter,
        "evidence": row.evidence or [],
        "notes": row.notes,
        "legacy_ep_id": row.legacy_ep_id,
        "legacy_pub_id": row.legacy_pub_id,
        "auth_ref": row.auth_ref,
        "enabled": bool(row.enabled),
        "priority_class": row.priority_class,
        "poll_interval_minutes": row.poll_interval_minutes,
        "next_run_at": iso_z(row.next_run_at),
        "created_at": iso_z(row.created_at),
        "status_changed_at": iso_z(row.status_changed_at),
        "soft_deleted": bool(row.soft_deleted),
    }


def export_record(row: RegistrySource, *, org: Organization | None = None,
                 group: SourceGroup | None = None, probe: ProbeRun | None = None,
                 needs_review: bool = False) -> dict:
    """导出为 06_SOURCE_REGISTRY_SCHEMA.json 的 source 形状（schema 必填项齐全）。"""
    rec = {
        "source_id": row.source_id,
        "organization_id": row.organization_id,
        "publisher_id": row.publisher_key,
        "source_group_id": row.source_group_id or row.source_id,
        "independence_key": row.independence_key,
        "display_name": row.display_name,
        "organization_name": (org.display_name if org is not None else row.display_name),
        "publisher_name": row.publisher_name or row.display_name,
        "publisher_role": role_of(row),
        "country": row.country or "GLOBAL",
        "languages": row.languages or ["en"],
        "domain_category": row.domain_category or "other",
        "endpoint": row.endpoint,
        "endpoint_kind": row.endpoint_kind,
        "access_mode": row.access_mode,
        "status": row.status,
        "evidence": row.evidence or [],
        "observed_format": row.observed_format or "not_probed",
        "group_reason": (group.group_reason if group is not None else "single"),
        "quality": quality_payload(row),
        "probe": probe_payload(probe),
        "legal": row.legal or {},
        "rate_policy": row.rate_policy or {},
        "adapter": {"name": row.adapter, "config": row.adapter_config or {}},
        "verification": {"method": "live_probe" if (probe is not None and probe.sample_parsed)
                         else "unverified",
                         "needs_manual_review": bool(needs_review)},
        "notes": row.notes or "",
    }
    if row.alt_endpoints:
        rec["alt_endpoints"] = row.alt_endpoints
    if row.auth_notes:
        rec["auth_notes"] = row.auth_notes
    return rec


def csv_row(rec: dict) -> dict:
    """把导出记录压成 CSV 行（列 = service.CSV_COLUMNS，可被 import 直接读回）。"""
    quality = rec.get("quality") or {}
    probe = rec.get("probe") or {}
    return {
        "source_id": rec.get("source_id"),
        "organization_id": rec.get("organization_id"),
        "publisher_id": rec.get("publisher_id"),
        "channel_id": rec.get("channel_id") or "",
        "source_group_id": rec.get("source_group_id"),
        "independence_key": rec.get("independence_key"),
        "group_reason": rec.get("group_reason") or "",
        "display_name": rec.get("display_name"),
        "organization_name": rec.get("organization_name"),
        "publisher_name": rec.get("publisher_name"),
        "publisher_role": rec.get("publisher_role") or "primary",
        "country": rec.get("country"),
        "languages": ";".join(rec.get("languages") or []),
        "domain_category": rec.get("domain_category"),
        "endpoint": rec.get("endpoint"),
        "endpoint_kind": rec.get("endpoint_kind"),
        "observed_format": rec.get("observed_format") or "",
        "access_mode": rec.get("access_mode"),
        "status": rec.get("status"),
        "probe_http_status": probe.get("http_status") if probe.get("http_status") is not None else "",
        "probe_sample_obtained": probe.get("sample_obtained"),
        "probe_sample_parsed": probe.get("sample_parsed"),
        "probe_text_chars": probe.get("text_chars") if probe.get("text_chars") is not None else "",
        "probe_date_available": probe.get("date_available"),
        "quality_score": quality.get("score"),
        "quality_tier": quality.get("tier"),
        "needs_manual_review": rec.get("verification", {}).get("needs_manual_review", False),
        "evidence_urls": ";".join(rec.get("evidence") or []),
        "notes": rec.get("notes") or "",
    }


def export_csv(records: Iterable[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for rec in records:
        w.writerow(csv_row(rec))
    return buf.getvalue()


# ============================================================ 查询 / 快照
def fetch_probe_map(session: Session, source_ids: list[str]) -> dict[str, ProbeRun]:
    """每个源最近一次探测（SQLite 无窗口函数依赖，用 id 降序取第一条即可）。"""
    if not source_ids:
        return {}
    rows = session.execute(
        select(ProbeRun).where(ProbeRun.source_id.in_(source_ids))
        .order_by(ProbeRun.source_id, ProbeRun.tested_at.desc(), ProbeRun.id.desc())).scalars().all()
    out: dict[str, ProbeRun] = {}
    for r in rows:
        out.setdefault(r.source_id, r)
    return out


def fetch_health_map(session: Session, source_ids: list[str]) -> dict[str, SourceHealth]:
    if not source_ids:
        return {}
    return {h.source_id: h for h in session.execute(
        select(SourceHealth).where(SourceHealth.source_id.in_(source_ids))).scalars().all()}


def open_review_source_ids(session: Session, source_ids: list[str]) -> set[str]:
    if not source_ids:
        return set()
    rows = session.execute(
        select(ReviewQueueItem.subject_id).where(
            ReviewQueueItem.subject_type == "source",
            ReviewQueueItem.status == "open",
            ReviewQueueItem.subject_id.in_(source_ids))).scalars().all()
    return set(rows)


def snapshot(session: Session, rows: list[RegistrySource]) -> list[dict]:
    """批量组装列表卡片（一次查 org/group/probe/health/review，避免 N+1）。"""
    ids = [r.source_id for r in rows]
    if not ids:
        return []
    org_ids = {r.organization_id for r in rows}
    grp_ids = {r.source_group_id for r in rows if r.source_group_id}
    orgs = {o.organization_id: o for o in session.execute(
        select(Organization).where(Organization.organization_id.in_(org_ids))).scalars().all()}
    groups = {g.group_id: g for g in session.execute(
        select(SourceGroup).where(SourceGroup.group_id.in_(grp_ids))).scalars().all()} \
        if grp_ids else {}
    probes = fetch_probe_map(session, ids)
    healths = fetch_health_map(session, ids)
    review = open_review_source_ids(session, ids)
    return [source_card(r, org=orgs.get(r.organization_id),
                        group=groups.get(r.source_group_id or ""),
                        probe=probes.get(r.source_id), health=healths.get(r.source_id),
                        needs_review=r.source_id in review) for r in rows]


def detail_payload(session: Session, row: RegistrySource) -> dict:
    org = session.get(Organization, row.organization_id)
    group = session.get(SourceGroup, row.source_group_id) if row.source_group_id else None
    probes = session.execute(select(ProbeRun).where(ProbeRun.source_id == row.source_id)
                             .order_by(ProbeRun.tested_at.desc(), ProbeRun.id.desc()).limit(20)
                             ).scalars().all()
    health = session.get(SourceHealth, row.source_id)
    card = source_card(row, org=org, group=group, probe=probes[0] if probes else None,
                       health=health, needs_review=False)
    card.update(source_detail_extra(row))

    members: list[dict] = []
    if group is not None:
        member_rows = session.execute(
            select(RegistrySource.source_id, RegistrySource.display_name)
            .join(SourceGroupMember, SourceGroupMember.source_id == RegistrySource.source_id)
            .where(SourceGroupMember.group_id == group.group_id)).all()
        members = [{"source_id": sid, "display_name": name} for sid, name in member_rows]
    history = session.execute(
        select(SourceStatusHistory).where(SourceStatusHistory.source_id == row.source_id)
        .order_by(SourceStatusHistory.id.desc()).limit(50)).scalars().all()
    reviews = session.execute(
        select(ReviewQueueItem).where(ReviewQueueItem.subject_type == "source",
                                      ReviewQueueItem.subject_id == row.source_id)
        .order_by(ReviewQueueItem.id.desc()).limit(20)).scalars().all()
    org_sources = session.execute(select(func.count()).select_from(RegistrySource)
                                  .where(RegistrySource.organization_id == row.organization_id)
                                  ).scalar_one()
    org_publishers = session.execute(
        select(func.count(func.distinct(RegistrySource.publisher_key)))
        .where(RegistrySource.organization_id == row.organization_id)).scalar_one()
    return {
        "source": card,
        "identity": {
            "organization": {
                "organization_id": row.organization_id,
                "display_name": (org.display_name if org is not None else None),
                "homepage": (org.homepage if org is not None else None),
                "independence_key": (org.independence_key if org is not None else None),
                "source_count": int(org_sources or 0),
                "publisher_count": int(org_publishers or 0),
            },
            "publisher": {"publisher_id": row.publisher_key,
                          "display_name": row.publisher_name, "role": row.role},
            "group": {
                "source_group_id": row.source_group_id,
                "reason": (group.group_reason if group is not None else None),
                "members": members,
            },
        },
        "probes": [probe_payload(p) | {"probe_id": p.probe_id, "run_kind": p.run_kind}
                   for p in probes],
        "status_history": [{"from": h.from_status, "to": h.to_status, "at": iso_z(h.changed_at),
                            "by": h.actor, "reason": h.reason or h.reason_code,
                            "reason_code": h.reason_code} for h in history],
        "review_items": [{"item_id": r.id, "review_id": r.review_id,
                          "severity": r.severity, "code": r.reason_code,
                          "message": r.review_note, "state": r.status,
                          "created_at": iso_z(r.created_at)} for r in reviews],
        # 漂移事件由 health/drift 的 owner 提供，这里先给出契约要求的空数组（不伪造数据）
        "drift_events": [],
    }


# ============================================================ 组织 / 分组
def ensure_organization(session: Session, *, organization_id: str, display_name: str,
                        country: str | None = None, endpoint: str = "",
                        homepage: str | None = None) -> Organization:
    """按需建机构行；同一机构多域名收进 extra_domains（机构归并不改 pub_id）。"""
    org = session.get(Organization, organization_id)
    domain = identity.registrable_domain(identity.host_of(endpoint)) if endpoint else ""
    if org is None:
        org = Organization(
            organization_id=organization_id,
            display_name=display_name or organization_id,
            country=country,
            homepage=homepage,
            canonical_domain=domain or identity.slugify(display_name or organization_id),
            extra_domains=[],
            independence_key=organization_id,
        )
        session.add(org)
        session.flush()
        return org
    if display_name and org.display_name != display_name and org.display_name == organization_id:
        org.display_name = display_name
    if country and not org.country:
        org.country = country
    if homepage and not org.homepage:
        org.homepage = homepage
    if domain and domain != org.canonical_domain:
        extra = list(org.extra_domains or [])
        if domain not in extra:
            extra.append(domain)
            org.extra_domains = extra
    return org


def ensure_group(session: Session, *, group_id: str, display_name: str, group_reason: str,
                 organization_id: str | None, member_source_id: str | None = None,
                 evidence_refs: list | None = None, added_by: str = "import") -> SourceGroup:
    grp = session.get(SourceGroup, group_id)
    if grp is None:
        grp = SourceGroup(group_id=group_id, independence_key=group_id,
                          display_name=display_name or group_id,
                          group_reason=group_reason or "single",
                          organization_id=organization_id,
                          evidence_refs=evidence_refs or [])
        session.add(grp)
        session.flush()
        grp.created_at = grp.created_at or utcnow()
    if member_source_id:
        exists = session.execute(
            select(SourceGroupMember).where(SourceGroupMember.group_id == group_id,
                                            SourceGroupMember.source_id == member_source_id)
        ).scalars().first()
        if exists is None:
            session.add(SourceGroupMember(group_id=group_id, source_id=member_source_id,
                                          member_role="anchor" if group_id == member_source_id
                                          else "member",
                                          added_by=added_by, confidence=1.0))
    return grp


def ensure_health(session: Session, source_id: str) -> SourceHealth:
    h = session.get(SourceHealth, source_id)
    if h is None:
        h = SourceHealth(source_id=source_id)
        session.add(h)
        session.flush()
    return h


def ensure_channel(session: Session, *, source_id: str, channel_id: str | None,
                   display_name: str, endpoint: str, status: str) -> RegistryChannel:
    slug = identity.slugify(display_name)
    cid = channel_id or identity.channel_id_for(source_id, slug)
    chn = session.get(RegistryChannel, cid)
    if chn is None:
        chn = RegistryChannel(channel_id=cid, source_id=source_id, slug=slug,
                              display_name=display_name, endpoint=endpoint,
                              status="derived")
        session.add(chn)
        session.flush()
    return chn


# ============================================================ 汇总
def _independence_breakdown(recs: list[dict]) -> dict:
    """
    单批记录的口径计算（列表级与域级共用同一份实现，避免出现第二套算法）。

    分母为什么用 primary-only 机构数：`naive_source_count` 把 Crossref、OpenAlex、PubMed、
    DOI 索引这类**书目索引**也当成了来源，它们共享的是别人的材料，不提供独立一手信号。
    所以膨胀比 = 入口数 / 只拥有 primary 入口的机构数；索引/转载/人工角色单独计数、
    参与“总量”但不进入分母。
    """
    report = identity.inflation_report(recs)
    by_role: dict[str, int] = {r: 0 for r in PUBLISHER_ROLES}
    for rec in recs:
        role = rec.get("publisher_role") or "primary"
        by_role[role] = by_role.get(role, 0) + 1
    primary = [r for r in recs if (r.get("publisher_role") or "primary") == "primary"]
    primary_orgs = {r.get("organization_id") for r in primary if r.get("organization_id")}
    return {
        "naive_source_count": report["source_count"],
        "publisher_count": report["publisher_count"],
        "organization_count": report["organization_count"],
        "group_count": report["group_count"],
        "primary_source_count": by_role.get("primary", 0),
        "primary_only_organization_count": len(primary_orgs),
        "index_role_sources": by_role.get("index", 0) + by_role.get("aggregator", 0),
        "republisher_role_sources": by_role.get("republisher", 0)
        + by_role.get("syndication", 0) + by_role.get("mirror", 0),
        "manual_role_sources": by_role.get("manual", 0),
        "naive_inflation_ratio": report["naive_inflation_ratio"],
        "inflation_ratio": round(report["source_count"] / max(1, len(primary_orgs)), 2),
        "by_role": by_role,
    }


def independence_summary(session: Session, domain_category: str | None = None) -> dict:
    """
    六行表口径（04 文档 §11）+ 角色感知：
    入口数 / publisher 数 / 机构数 / 分组数 / 仅 primary 机构数 / 膨胀比。

    `publisher_role` 在 v0.6 是第一类字段（06 schema 必填）：只有 primary 才算独立一手来源。
    实测：141 条种子里 20 条是书目索引，若不加角色判断，`primary_only_organization_count`
    会从 89 虚高到 109（+20 个假独立机构），弱信号独立性门禁因此被系统性击穿。

    v0.6.1 口径守护（本函数是**唯一**口径出口）：
      * 独立机构数只由 `publisher_role='primary'` 的行贡献（`_independence_breakdown`），
        index/aggregator/mirror/syndication/republisher/manual 只进"总量"不进分母；
      * 新增两项**只读**守卫结论（不改任何计数，只把"账本有问题"暴露出来）：
        `index_as_publisher_suspects`（声明 primary 但入口是书目索引库）、
        `crowded_independence_keys`（同一 independence_key 源数超过阈值）。
    """
    base = select(RegistrySource.source_id, RegistrySource.organization_id,
                  RegistrySource.source_group_id, RegistrySource.publisher_key,
                  RegistrySource.publisher_role, RegistrySource.role,
                  RegistrySource.domain_category)
    if domain_category:
        base = base.where(RegistrySource.domain_category == domain_category)
    rows = session.execute(base).all()
    recs = [{"source_id": r[0], "organization_id": r[1], "source_group_id": r[2],
             "publisher_id": r[3], "publisher_role": (r[4] or r[5] or "primary"),
             "domain_category": r[6]} for r in rows]
    out = _independence_breakdown(recs)
    # 口径自证：分母里的机构必须全部来自 primary 行（防止将来有人把角色过滤写丢）
    primary_orgs = {r["organization_id"] for r in recs
                    if (r.get("publisher_role") or "primary") == "primary"
                    and r.get("organization_id")}
    assert out["primary_only_organization_count"] == len(primary_orgs), \
        "独立性口径被破坏：独立机构数只能由 publisher_role='primary' 贡献"
    by_cat: dict[str, list[dict]] = {}
    for r in recs:
        by_cat.setdefault(r["domain_category"] or "other", []).append(r)
    out["by_domain_category"] = []
    for cat, items in sorted(by_cat.items()):
        bd = _independence_breakdown(items)
        out["by_domain_category"].append({
            "domain_category": cat,
            "sources": bd["naive_source_count"],
            "primary_sources": bd["primary_source_count"],
            "organizations": bd["organization_count"],
            "primary_only_organizations": bd["primary_only_organization_count"],
            "groups": bd["group_count"],
            "inflation_ratio": bd["inflation_ratio"],
        })
    # ---- v0.6.1 守卫结论（只读）
    suspects = index_as_publisher_suspects(session, domain_category=domain_category)
    crowded = independence_key_crowding(session)
    out["index_as_publisher_suspects"] = suspects
    out["index_as_publisher_suspect_count"] = len(suspects)
    out["crowded_independence_keys"] = crowded
    out["crowded_independence_key_count"] = len(crowded)
    out["independence_threshold_source_count"] = guards_independence_threshold()
    return out


# ============================================================ 独立性守卫（v0.6.1）
def guards_independence_threshold() -> int:
    """同一 independence_key 允许的源数上限（默认 3，见 guards 的旋钮说明）。"""
    from . import guards
    return guards.independence_crowd_threshold()


def index_as_publisher_suspects(session: Session, *, domain_category: str | None = None,
                                limit: int = 500) -> list[dict]:
    """
    "索引被误当原始发布者"检测（work item 7 第 2 条）。

    判据：`publisher_role='primary'` **且** endpoint 主机命中已知书目索引库
    （crossref / openalex / pubmed / doaj / dblp / europepmc / semantic scholar /
    zenodo / figshare / hal / openaire / dataverse …，名单在 `guards.INDEX_DOMAINS`）。
    这些入口提供的是**别人的材料**，把它们算作 primary 会直接抬高
    `independent_source_count`，因此只报告、不自动改库（结论进
    `INDEX_AS_PUBLISHER_SUSPECT` 复核项，由人决定 index/aggregator 归类）。
    """
    from . import guards
    q = select(RegistrySource.source_id, RegistrySource.display_name,
               RegistrySource.endpoint, RegistrySource.publisher_role,
               RegistrySource.role, RegistrySource.organization_id,
               RegistrySource.domain_category)
    if domain_category:
        q = q.where(RegistrySource.domain_category == domain_category)
    out: list[dict] = []
    for sid, name, endpoint, role_p, role, org_id, cat in session.execute(q).all():
        if (role_p or role or "primary") != "primary":
            continue
        hit = guards.index_domain_of(endpoint or "")
        if not hit:
            continue
        out.append({"source_id": sid, "display_name": name, "endpoint": endpoint,
                    "matched_index_domain": hit, "organization_id": org_id,
                    "domain_category": cat,
                    "reason": "publisher_role=primary 但入口是索引库（%s），可能虚抬独立机构数"
                              % hit})
        if len(out) >= limit:
            break
    return out


def independence_key_crowding(session: Session, *, threshold: int | None = None) -> list[dict]:
    """
    "来源扩充导致独立性膨胀"检测（work item 7 第 3 条）。

    同一 `independence_key` 下源数 > threshold（默认 3）说明"多入口 ≠ 多独立信号"：
    可能是同机构多栏目、镜像站或同域子站。只报告，是否合并由人决定。
    """
    thr = guards_independence_threshold() if threshold is None else int(threshold)
    rows = session.execute(
        select(RegistrySource.independence_key, func.count(),
               func.count(func.distinct(RegistrySource.organization_id)),
               func.count(func.distinct(RegistrySource.publisher_role)))
        .where(RegistrySource.soft_deleted.is_(False))
        .group_by(RegistrySource.independence_key)).all()
    out = [{"independence_key": key, "sources": int(n), "organizations": int(orgs or 0),
            "publisher_roles": int(roles or 0), "threshold": thr,
            "reason": "同一 independence_key 已有 %d 个源（>%d），新增源不等于新增独立信号"
                      % (int(n), thr)}
           for key, n, orgs, roles in rows if int(n) > thr and key]
    out.sort(key=lambda r: (-r["sources"], r["independence_key"]))
    return out


def enqueue_independence_reviews(session: Session, *, batch_id: str | None = None,
                                threshold: int | None = None) -> dict:
    """
    把两类独立性守卫结论写进复核队列（幂等：`uq_rvw_open` 部分唯一索引天然去重）。

    * `INDEX_AS_PUBLISHER_SUSPECT`：主体是**源**（人能直接看到是哪个入口）；
    * `INDEPENDENCE_KEY_CROWDED`：主体是**分组键**（subject_type='group'），
      一个拥挤的 key 只产出一条，避免 20 个源刷 20 条重复复核。
    """
    from . import guards, review_service
    queued_index = 0
    for item in index_as_publisher_suspects(session):
        if review_service.enqueue(session, subject_type="source",
                                  subject_id=item["source_id"],
                                  code=guards.INDEX_AS_PUBLISHER_SUSPECT,
                                  severity="warning", message=item["reason"],
                                  batch_id=batch_id, priority=110,
                                  evidence_refs=[str(item.get("endpoint"))[:800]]):
            queued_index += 1
    queued_crowd = 0
    for item in independence_key_crowding(session, threshold=threshold):
        if review_service.enqueue(session, subject_type="group",
                                  subject_id=item["independence_key"],
                                  code=guards.INDEPENDENCE_KEY_CROWDED,
                                  severity="warning", message=item["reason"],
                                  batch_id=batch_id, priority=150,
                                  evidence_refs=[str(item["independence_key"])]):
            queued_crowd += 1
    return {"index_as_publisher_suspect": queued_index,
            "independence_key_crowded": queued_crowd,
            "total": queued_index + queued_crowd}


def signal_safety_report(records: Iterable[dict], *,
                         existing_keys: Iterable[str] | None = None) -> dict:
    """
    弱信号污染前置报告的 service 侧入口（只读；实现见 `guards.assert_signal_safety`）。

    为什么包一层：Stage F 准入可能只有 DB 里的源列表（没有原始导入记录），
    这里负责"从库读 → 转成纯记录 → 交给 guards 判定"，保证两条调用路径同一口径。
    """
    from . import guards
    return guards.assert_signal_safety(records, existing_keys=existing_keys)


def groups_summary(session: Session, *, organization_id: str | None = None,
                   reason: str | None = None) -> list[dict]:
    q = select(SourceGroup).where(SourceGroup.soft_deleted.is_(False))
    if organization_id:
        q = q.where(SourceGroup.organization_id == organization_id)
    if reason:
        q = q.where(SourceGroup.group_reason == reason)
    groups = session.execute(q.order_by(SourceGroup.group_id)).scalars().all()
    ids = [g.group_id for g in groups]
    members = session.execute(
        select(SourceGroupMember.group_id, RegistrySource.source_id,
               RegistrySource.organization_id, RegistrySource.quality_score)
        .join(RegistrySource, RegistrySource.source_id == SourceGroupMember.source_id)
        .where(SourceGroupMember.group_id.in_(ids))).all() if ids else []
    by_group: dict[str, list] = {}
    for gid, sid, org_id, score in members:
        by_group.setdefault(gid, []).append((sid, org_id, score))
    out = []
    for g in groups:
        rows = by_group.get(g.group_id, [])
        scores = [s for _, _, s in rows if s is not None]
        out.append({
            "source_group_id": g.group_id,
            "display_name": g.display_name,
            "reason": g.group_reason,
            "independence_key": g.independence_key,
            "organization_id": g.organization_id,
            "member_count": len(rows),
            "organizations": sorted({o for _, o, _ in rows if o}),
            "source_ids": [s for s, _, _ in rows],
            "avg_quality": round(sum(scores) / len(scores), 2) if scores else None,
        })
    return out


def organizations_summary(session: Session) -> list[dict]:
    orgs = session.execute(select(Organization).where(Organization.soft_deleted.is_(False))
                           .order_by(Organization.organization_id)).scalars().all()
    stats = session.execute(
        select(RegistrySource.organization_id, func.count(),
               func.count(func.distinct(RegistrySource.publisher_key)),
               func.avg(RegistrySource.quality_score))
        .group_by(RegistrySource.organization_id)).all()
    by_org = {oid: (int(n), int(p or 0), (round(float(q), 2) if q is not None else None))
              for oid, n, p, q in stats}
    out = []
    for o in orgs:
        n, p, q = by_org.get(o.organization_id, (0, 0, None))
        domains = [o.canonical_domain] + [d for d in (o.extra_domains or [])
                                          if d != o.canonical_domain]
        out.append({
            "organization_id": o.organization_id,
            "display_name": o.display_name,
            "country": o.country,
            "canonical_domain": o.canonical_domain,
            "homepage": o.homepage,
            "independence_key": o.independence_key,
            "source_count": n,
            "publisher_count": p,
            "avg_quality": q,
            "domains": [d for d in domains if d],
        })
    return out


def latest_probe(session: Session, source_id: str) -> ProbeRun | None:
    return session.execute(select(ProbeRun).where(ProbeRun.source_id == source_id)
                           .order_by(ProbeRun.tested_at.desc(), ProbeRun.id.desc())
                           .limit(1)).scalars().first()


def batch_row(b: ImportBatch) -> dict:
    return {
        "batch_id": b.batch_id,
        "id": b.id,
        "filename": b.input_filename or b.input_ref,
        "mode": b.mode,
        "source_kind": b.source_kind,
        "status": b.status,
        "summary": b.diff_summary or {},
        "total_records": b.total_records,
        "accepted": b.accepted,
        "rejected": b.rejected,
        "warnings": b.warnings,
        "created_at": iso_z(b.started_at),
        "committed_at": iso_z(b.committed_at),
    }


def register_review_exists(session: Session, subject_type: str, subject_id: str,
                           code: str) -> bool:
    return session.execute(
        select(ReviewQueueItem.id).where(
            ReviewQueueItem.subject_type == subject_type,
            ReviewQueueItem.subject_id == subject_id,
            ReviewQueueItem.reason_code == code,
            ReviewQueueItem.status == "open")).scalars().first() is not None


def search_clause(q: str):
    """列表搜索：名称 / 机构 / URL 模糊（契约 §1）。"""
    like = "%%%s%%" % q
    return or_(RegistrySource.display_name.like(like), RegistrySource.publisher_name.like(like),
               RegistrySource.endpoint.like(like), RegistrySource.organization_id.like(like),
               RegistrySource.source_id.like(like))


def split_multi(value: str | None) -> list[str]:
    """契约 §0：多个取值用逗号分隔表示 OR。"""
    if not value:
        return []
    return [v.strip() for v in str(value).split(",") if v.strip()]


def due_at_default(days: int = 5) -> datetime:
    return utcnow() + timedelta(days=days)
