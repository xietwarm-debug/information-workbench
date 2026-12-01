"""
admission.py —— v0.6.2 唯一**生产准入服务**（修复 AUD-ADM-01 / AUD-SCH-02 的闸门侧）。

为什么需要这个模块（审计原话）：
  "`assert_signal_safety` 仅在 guards 定义与 service 只读包装中出现；生产启用/transition
   未调用。研究准入脚本不是生产 API 的安全边界。"
  v0.6.1 因此可以：新建候选 → PATCH `probed` → `verified` → `active` + `enabled=true` 全部 200，
  并且这条**零证据**的源立刻进入 `_due_candidates` 开始对外请求。

本模块提供两组能力，**所有启用路径都必须经过它们**：

1) 证据准入 `admit()` / `enable_source()`
   十三项检查（缺一项即拒绝，返回结构化 `checks`；`body_available` 为按需启用的第 14 项）：
     ① 最近真实 probe：存在 + 新鲜度（默认 7 天）+ `sample_parsed`
     ② 质量分/档（默认 ≥ 50 且 tier ≠ E）
     ③ 身份：`publisher_role=primary`，且不是"索引库伪装成一手来源"
     ④ 访问/许可：robots 未禁止、`access_mode` 属于可自动采集集合、未要求凭据
     ⑤ `guards.assert_signal_safety()` 的独立信号风险不得为 blocking
     ⑥ 正文可用性（`require_text=True` 时要求 probe.text_chars ≥ 阈值）
   调用点：普通 API PATCH、`research/v0.6.2/scripts/enable_batch.py`（人工批量启用）、
   数据导入 commit（只做"默认关闭"证明）、迁移初始化、调度执行前的一致性复核。

2) 暂停/取消闸门 `pause_state()` / `note_pause()`（AUD-SCH-02 的"每次请求前"检查点）
   - 轻量查询（单列 SELECT，1s 内复用缓存，`note_pause()` 立刻失效同进程缓存）；
   - `cancel_check` 供 `registry_runner.execute_source()` 传给 `HttpClient`，
     每次真实请求前调用：True → 不再发新请求；
   - 认领后暂停的源由调度器 `release_claim` 释放，并留痕 `source_status_history`。

设计边界（写死在代码里，避免"为了能启用而放宽"）：
  * 本模块**不修改**状态图（`service.transition` 仍是唯一状态写入口）；
  * 拒绝时**不静默**：写 `review_queue`（`ADMISSION_DENIED`）并返回 `checks` 明细；
  * 默认值一律保守（缺证据 = 不放行），任何放宽都必须是显式的 settings/参数。
"""
from __future__ import annotations

import logging
import hashlib
import json
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from sqlalchemy import select

from ..config import settings
from ..models import utcnow
from . import guards, service
from .health_service import SCHEDULABLE_STATUSES
from .models import ProbeRun, RegistrySource

log = logging.getLogger("iw.registry.admission")

# ---- 策略默认值（都可用 settings 覆盖；缺证据一律不放行）
DEFAULT_PROBE_MAX_AGE_HOURS = 24 * 7          # 7 天：超过即视为"过期 probe"
DEFAULT_MIN_QUALITY = 50.0                    # tier C 的下界（identity.quality_score）
DEFAULT_MIN_TEXT_CHARS = 0                    # require_text=True 时的正文下限
DEFAULT_ALLOWED_ACCESS_MODES = ("open", "free_key", "public", "rss", "api_public")
BLOCKED_ROBOTS = ("disallowed", "blocked", "denied")
# 可被启用/保持启用的状态（suspended / dead / retired / candidate / probed 一律不许）
ADMITTABLE_STATUSES = ("verified", "active", "degraded")

RECEIPT_KIND = "admission"
RULE_VERSION = "v0.6.3/1"


def configuration_fingerprint(row: RegistrySource) -> str:
    fields = ("endpoint", "endpoint_kind", "adapter", "adapter_config", "publisher_key",
              "publisher_name", "organization_id", "publisher_role", "role",
              "independence_key", "source_group_id", "legal", "access_mode", "auth_notes")
    data = {k: getattr(row, k, None) for k in fields}
    # Probe timestamps are observations, not access-policy configuration.
    data["legal"] = {k: v for k, v in (row.legal or {}).items() if k != "last_probe_at"}
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":"), default=str).encode()).hexdigest()
RECEIPT_KEEP = 20                              # evidence 里最多留 20 条准入回执

ADMITTED = "ADMITTED"


def _cfg_float(name: str, default: float) -> float:
    try:
        return float(getattr(settings, name, default))
    except (TypeError, ValueError):
        return float(default)


def _naive(dt: datetime | None) -> datetime | None:
    """库内统一存 **naive UTC**（与 health_service._naive 同口径，不能转本地时区）。"""
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


# ============================================================ 数据类
@dataclass
class Check:
    """单项准入检查结论（结构化：机器可读 code + 人可读 message + 证据）。"""
    name: str
    ok: bool
    code: str
    message: str
    detail: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"name": self.name, "ok": bool(self.ok), "code": self.code,
                "message": self.message, "detail": dict(self.detail or {})}


@dataclass
class AdmissionDecision:
    """准入结论：`ok=False` 时 `code` 是**第一个**失败原因，`checks` 给出全部十三项。"""
    source_id: str
    ok: bool
    code: str
    actor: str
    reason: str
    at: str
    checks: list[Check] = field(default_factory=list)
    probe_id: str | None = None
    applied: dict | None = None

    @property
    def failed(self) -> list[Check]:
        return [c for c in self.checks if not c.ok]

    def as_dict(self) -> dict:
        return {"source_id": self.source_id, "ok": bool(self.ok), "code": self.code,
                "decision_code": self.code,
                "actor": self.actor, "reason": self.reason, "at": self.at,
                "probe_id": self.probe_id,
                "checks": [c.as_dict() for c in self.checks],
                "failed_codes": [c.code for c in self.failed],
                "applied": dict(self.applied) if self.applied else None}

    def summary(self) -> str:
        if self.ok:
            return "admitted"
        return "; ".join("%s: %s" % (c.code, c.message) for c in self.failed[:4])


@dataclass
class PauseState:
    """暂停/取消闸门的判定结果（调度器每次请求前读它，不读整行）。"""
    source_id: str
    allowed: bool
    enabled: bool | None = None
    status: str | None = None
    soft_deleted: bool | None = None
    reason_code: str | None = None
    version: int = 0
    cached: bool = False
    checked_at: float = 0.0

    def as_dict(self) -> dict:
        return {"source_id": self.source_id, "allowed": bool(self.allowed),
                "enabled": self.enabled, "status": self.status,
                "soft_deleted": self.soft_deleted, "reason_code": self.reason_code,
                "version": int(self.version), "cached": bool(self.cached)}


# ============================================================ 证据读取
def latest_probe(session, source_id: str) -> ProbeRun | None:
    """最近一次**真实** probe（按 tested_at 倒序；`service.latest_probe` 的同口径实现）。"""
    return session.execute(
        select(ProbeRun).where(ProbeRun.source_id == source_id)
        .order_by(ProbeRun.tested_at.desc(), ProbeRun.id.desc()).limit(1)).scalars().first()


def _probe_age_hours(probe: ProbeRun, now: datetime) -> float | None:
    tested = _naive(probe.tested_at)
    if tested is None:
        return None
    return round((now - tested).total_seconds() / 3600.0, 3)


def _record_of(row: RegistrySource, probe: ProbeRun | None) -> dict:
    """把 DB 行 + probe 事实转成 `guards.assert_signal_safety()` 需要的纯记录。"""
    return {"source_id": row.source_id, "candidate_id": row.source_id,
            "endpoint": row.endpoint, "publisher_role": service.role_of(row),
            "organization_id": row.organization_id,
            "independence_key": row.independence_key,
            "source_group_id": row.source_group_id,
            "observed_format": (probe.observed_format if probe is not None else None)
                               or row.observed_format}


def _enabled_keys(session, *, exclude: str) -> set[str]:
    rows = session.execute(
        select(RegistrySource.independence_key).where(
            RegistrySource.enabled.is_(True),
            RegistrySource.soft_deleted.is_(False))).scalars().all()
    keys = {str(k) for k in rows if k}
    keys.discard(exclude)
    return keys


# ============================================================ 准入（唯一启用入口）
def admit(session, source_id: str, *, actor: str, reason: str,
          target_enabled: bool = True, require_text: bool | None = None,
          now: datetime | None = None,
          probe_max_age_hours: float | None = None,
          min_quality: float | None = None,
          min_text_chars: int | None = None,
          allowed_access_modes: Iterable[str] | None = None) -> AdmissionDecision:
    """
    对单个来源做完整证据准入，**只判定不改库**（改库见 `apply_admission` / `enable_source`）。

    `target_enabled=True` 表示调用方想把它变成"可被调度器认领"的源：
    此时要求 status ∈ {verified, active, degraded}，且十三项证据齐备。
    `target_enabled=False` 只做诊断（用于 `/admission` 预检、导入/迁移的自检）。
    """
    now_n = _naive(now) or _naive(utcnow())
    max_age = float(_cfg_float("registry_admission_probe_max_age_hours",
                               DEFAULT_PROBE_MAX_AGE_HOURS)
                    if probe_max_age_hours is None else probe_max_age_hours)
    min_q = float(_cfg_float("registry_admission_min_quality", DEFAULT_MIN_QUALITY)
                  if min_quality is None else min_quality)
    min_text = int(_cfg_float("registry_admission_min_text_chars", DEFAULT_MIN_TEXT_CHARS)
                   if min_text_chars is None else min_text_chars)
    modes = tuple(allowed_access_modes
                  or getattr(settings, "registry_admission_access_modes",
                             DEFAULT_ALLOWED_ACCESS_MODES))
    need_text = bool(getattr(settings, "registry_admission_require_text", False)
                     if require_text is None else require_text)

    checks: list[Check] = []
    row = session.get(RegistrySource, source_id)
    if row is None:
        checks.append(Check("source_exists", False, "SOURCE_NOT_FOUND",
                            "来源不存在：%s" % source_id, {"source_id": source_id}))
        return AdmissionDecision(source_id=source_id, ok=False, code="SOURCE_NOT_FOUND",
                                 actor=actor, reason=reason, at=service.iso_z(now_n),
                                 checks=checks)
    checks.append(Check("source_exists", True, "OK", "来源存在于注册表"))

    # ① 软删除
    deleted = bool(row.soft_deleted)
    checks.append(Check("not_deleted", not deleted,
                        "SOURCE_DELETED" if deleted else "OK",
                        "来源已软删除，不得启用" if deleted else "未软删除"))

    # ② 状态图：只有 verified / active / degraded 才可能被启用
    status_ok = row.status in ADMITTABLE_STATUSES
    checks.append(Check("status_admittable", status_ok,
                        "OK" if status_ok else "STATUS_NOT_ADMITTABLE",
                        "status=%s 可启用" % row.status if status_ok else
                        "status=%s 不可启用（需 %s）" % (row.status,
                                                        "/".join(ADMITTABLE_STATUSES)),
                        {"status": row.status, "allowed": list(ADMITTABLE_STATUSES)}))

    # ③ 最近真实 probe + 新鲜度 + 可解析样本
    probe = latest_probe(session, source_id)
    checks.append(Check("probe_present", probe is not None,
                        "OK" if probe is not None else "NO_PROBE",
                        "存在 probe 记录" if probe is not None else
                        "从未做过真实 probe：无证据不得启用",
                        {"probe_id": getattr(probe, "probe_id", None)}))
    age_h: float | None = None
    if probe is not None:
        bound = (probe.record or {}).get("configuration_fingerprint")
        checks.append(Check("probe_configuration", bound == configuration_fingerprint(row),
                            "OK" if bound == configuration_fingerprint(row) else "PROBE_CONFIG_MISMATCH",
                            "探测必须绑定当前来源配置"))
        age_h = _probe_age_hours(probe, now_n)
        fresh = age_h is not None and 0 <= age_h <= max_age
        checks.append(Check("probe_fresh", fresh, "OK" if fresh else "PROBE_STALE",
                            "probe %.1f 小时前（≤%.0fh）" % (age_h, max_age) if fresh else
                            "probe 已过期：%.1f 小时前（上限 %.0fh）" % (age_h or -1, max_age),
                            {"age_hours": age_h, "max_age_hours": max_age,
                             "tested_at": service.iso_z(_naive(probe.tested_at))}))
        parsed = bool(probe.sample_parsed) and not probe.failure_reason
        checks.append(Check("sample_parsed", parsed,
                            "OK" if parsed else "NO_PARSED_SAMPLE",
                            "样本可取回且可解析" if parsed else
                            "没有可解析样本（sample_parsed=%s, failure=%s）"
                            % (bool(probe.sample_parsed), probe.failure_reason),
                            {"sample_obtained": bool(probe.sample_obtained),
                             "sample_parsed": bool(probe.sample_parsed),
                             "observed_format": probe.observed_format,
                             "failure_reason": probe.failure_reason}))
    else:
        checks.append(Check("probe_fresh", False, "PROBE_STALE", "无 probe 可判新鲜度",
                            {"age_hours": None, "max_age_hours": max_age}))
        checks.append(Check("sample_parsed", False, "NO_PARSED_SAMPLE", "无 probe 可判样本",
                            {"sample_obtained": False, "sample_parsed": False}))

    # ④ 质量分/档
    score = float(row.quality_score or 0.0)
    tier = (row.quality_tier or "").upper()
    quality_ok = score >= min_q and tier != "E"
    checks.append(Check("quality", quality_ok, "OK" if quality_ok else "QUALITY_TOO_LOW",
                        "质量 %.1f/%s 达标" % (score, tier or "-") if quality_ok else
                        "质量不达标：score=%.1f tier=%s（下限 %.1f 且不得为 E）"
                        % (score, tier or "-", min_q),
                        {"score": score, "tier": tier, "min_score": min_q}))

    # ⑤ 身份：primary 且不是"索引库伪装成一手来源"
    role = service.role_of(row)
    role_ok = role == "primary"
    checks.append(Check("role_primary", role_ok, "OK" if role_ok else "NON_PRIMARY_ROLE",
                        "publisher_role=primary" if role_ok else
                        "publisher_role=%s：非一手来源不得计入独立信号，也不能自动启用" % role,
                        {"publisher_role": role}))
    index_hit = guards.index_domain_of(row.endpoint or "")
    pseudo = bool(index_hit) and role == "primary"
    checks.append(Check("not_index_pseudo_primary", not pseudo,
                        "INDEX_PSEUDO_PRIMARY" if pseudo else "OK",
                        "声明 primary 但入口是索引库（%s），需人工改判角色后才可启用"
                        % index_hit if pseudo else "入口不是已知索引库",
                        {"matched_index_domain": index_hit, "endpoint": row.endpoint}))
    has_org = bool(row.organization_id)
    checks.append(Check("organization", has_org, "OK" if has_org else "NO_ORGANIZATION",
                        "已归属机构" if has_org else "缺少 organization_id（身份六层不完整）",
                        {"organization_id": row.organization_id}))

    # ⑥ 访问/许可：robots + access_mode + 凭据
    robots = ((getattr(probe, "robots_status", None) if probe is not None else None)
              or (row.legal or {}).get("robots_status"))
    robots_blocked = str(robots or "").lower() in BLOCKED_ROBOTS
    checks.append(Check("robots_allowed", not robots_blocked,
                        "ROBOTS_DISALLOWED" if robots_blocked else "OK",
                        "robots.txt 禁止采集，已停采" if robots_blocked else
                        "robots=%s" % (robots or "unknown（按允许处理，已在 probe 记录）"),
                        {"robots_status": robots}))
    mode = str(row.access_mode or "unknown")
    access_ok = mode in modes
    checks.append(Check("access_mode", access_ok,
                        "OK" if access_ok else "ACCESS_MODE_NOT_COLLECTABLE",
                        "access_mode=%s 可自动采集" % mode if access_ok else
                        "access_mode=%s 不在可自动采集集合 %s 内（需凭据/人工/被封）"
                        % (mode, list(modes)),
                        {"access_mode": mode, "allowed": list(modes),
                         "auth_ref": bool(row.auth_ref)}))

    # ⑦ 弱信号安全门：唯一生产调用点（guards.assert_signal_safety）
    report = guards.assert_signal_safety([_record_of(row, probe)],
                                         existing_keys=_enabled_keys(
                                             session, exclude=row.independence_key or ""))
    checks.append(Check("signal_safety", not report.get("blocking"),
                        "SIGNAL_SAFETY_BLOCKED" if report.get("blocking") else "OK",
                        "弱信号独立性风险=%s" % report.get("risk_level") if not
                        report.get("reasons") else
                        "弱信号独立性风险=%s：%s" % (report.get("risk_level"),
                                                "；".join(report.get("reasons") or [])[:300]),
                        {"risk_level": report.get("risk_level"),
                         "blocking": bool(report.get("blocking")),
                         "projected_independent_gain": report.get(
                             "projected_independent_gain"),
                         "index_as_publisher": report.get("index_as_publisher"),
                         "reasons": report.get("reasons")}))

    # ⑧ 正文可用性（按策略要求）
    if need_text:
        text_chars = int(getattr(probe, "text_chars", 0) or 0) if probe is not None else 0
        text_ok = text_chars >= min_text and text_chars > 0
        checks.append(Check("body_available", text_ok,
                            "OK" if text_ok else "NO_BODY_TEXT",
                            "正文可用 %d 字符" % text_chars if text_ok else
                            "正文不可用（text_chars=%d，下限 %d）" % (text_chars, min_text),
                            {"text_chars": text_chars, "min_text_chars": min_text}))

    failed = [c for c in checks if not c.ok]
    ok = not failed
    decision = AdmissionDecision(
        source_id=source_id, ok=ok, code=ADMITTED if ok else failed[0].code,
        actor=actor, reason=reason, at=service.iso_z(now_n), checks=checks,
        probe_id=(probe.probe_id if probe is not None else None))
    log.info("admission %s: %s (%s)", source_id, "ADMITTED" if ok else decision.code,
             "actor=%s" % actor)
    return decision


def apply_admission(session, row: RegistrySource, decision: AdmissionDecision, *,
                    actor: str, reason: str, target_status: str = "active",
                    now: datetime | None = None) -> AdmissionDecision:
    """把"通过"的准入结论落库：enabled=True + 状态转 active + 到期/轮询 + 审计回执。"""
    now_n = _naive(now) or _naive(utcnow())
    if not decision.ok:
        return decision
    decision = admit(session, row.source_id, actor=actor, reason=reason, now=now)
    if not decision.ok:
        raise service.RegistryError("ADMISSION_DENIED", decision.summary(), status=422)
    changes: dict[str, Any] = {}
    if not row.enabled:
        row.enabled = True
        changes["enabled"] = True
    if target_status and row.status != target_status and service.can_transition(
            row.status, target_status):
        moved = service.transition(session, row, target_status, reason_code="admission",
                                   reason="准入通过：%s" % reason[:200], actor=actor,
                                   probe_id=decision.probe_id)
        changes["status"] = moved
    if row.next_run_at is None or (_naive(row.next_run_at) or now_n) <= now_n:
        row.next_run_at = now_n
        changes["next_run_at"] = service.iso_z(now_n)
    _write_receipt(row, decision)
    decision.applied = changes
    return decision


def enable_source(session, source_id: str, *, actor: str, reason: str,
                  target_status: str = "active", **kwargs) -> AdmissionDecision:
    """一步到位的人工启用：`admit()` → 通过才 `apply_admission()`；不通过则原样返回。"""
    decision = admit(session, source_id, actor=actor, reason=reason, target_enabled=True,
                     **kwargs)
    row = session.get(RegistrySource, source_id)
    if row is None:
        return decision
    return apply_admission(session, row, decision, actor=actor, reason=reason,
                           target_status=target_status, now=kwargs.get("now"))


def _write_receipt(row: RegistrySource, decision: AdmissionDecision) -> None:
    """准入回执写进 `registry_sources.evidence`（谁、何时、依据哪次 probe、结论）。"""
    receipts = [e for e in (row.evidence or []) if isinstance(e, dict)]
    receipts.append({"kind": RECEIPT_KIND, "code": decision.code, "ok": bool(decision.ok),
                     "configuration_fingerprint": configuration_fingerprint(row),
                     "rule_version": RULE_VERSION,
                     "at": decision.at, "actor": decision.actor,
                     "reason": (decision.reason or "")[:300],
                     "probe_id": decision.probe_id,
                     "checks": [c.as_dict() for c in decision.checks]})
    row.evidence = receipts[-RECEIPT_KEEP:]


def valid_receipt(session, row: RegistrySource, *, now=None) -> bool:
    if not row.enabled or row.soft_deleted or row.status not in SCHEDULABLE_STATUSES:
        return False
    fp = configuration_fingerprint(row)
    decision = admit(session, row.source_id, actor="scheduler", reason="execution", now=now)
    return decision.ok and any(
        isinstance(e, dict) and e.get("kind") == RECEIPT_KIND and e.get("ok") is True
        and e.get("rule_version") == RULE_VERSION and e.get("configuration_fingerprint") == fp
        and e.get("probe_id") == decision.probe_id for e in (row.evidence or []))


def execution_check(source_id: str, expected_fingerprint: str | None = None) -> PauseState:
    from ..db import session_scope
    try:
        with session_scope() as s:
            row = s.get(RegistrySource, source_id)
            ok = row is not None and valid_receipt(s, row)
            if row is not None and expected_fingerprint is not None:
                ok = ok and configuration_fingerprint(row) == expected_fingerprint
            return PauseState(source_id, bool(ok), reason_code=None if ok else "ADMISSION_INVALID")
    except Exception:
        log.exception("execution admission check failed: %s", source_id)
        return PauseState(source_id, False, reason_code="ADMISSION_CHECK_FAILED")


def probe_execution_check(source_id: str, expected_fingerprint: str,
                          initially_enabled: bool = False) -> PauseState:
    from ..db import session_scope
    try:
        with session_scope() as s:
            row = s.get(RegistrySource, source_id)
            ok = bool(row is not None and not row.soft_deleted
                      and row.status not in ("suspended", "dead", "retired")
                      and (not initially_enabled or row.enabled)
                      and configuration_fingerprint(row) == expected_fingerprint)
            return PauseState(source_id, ok, reason_code=None if ok else "PROBE_CANCELLED")
    except Exception:
        return PauseState(source_id, False, reason_code="PROBE_CHECK_FAILED")


def enqueue_denial(session, decision: AdmissionDecision, *, source_id: str | None = None,
                   batch_id: str | None = None) -> bool:
    """拒绝启用必须留痕（复核队列 `ADMISSION_DENIED`），不允许静默失败。"""
    from . import review_service
    if decision.ok:
        return False
    sid = source_id or decision.source_id
    codes = ",".join(c.code for c in decision.failed[:6])
    return bool(review_service.enqueue(
        session, subject_type="source", subject_id=sid, code="ADMISSION_DENIED",
        severity="warning",
        message="启用被准入服务拒绝（%s）：%s" % (decision.code, decision.summary()[:300]),
        batch_id=batch_id, priority=120,
        evidence_refs=[codes, str(decision.at)]))


# ============================================================ 暂停 / 取消闸门
_CANCEL_LOCK = threading.Lock()
_CANCEL_VERSION: dict[str, int] = {}
_CANCEL_CACHE: dict[str, tuple[float, PauseState]] = {}


def _pause_ttl() -> float:
    """缓存 TTL（秒）：默认 0.5s，允许 0..1s（审计要求"缓存 ≤1s 避免每请求打库"）。"""
    ms = _cfg_float("registry_pause_check_cache_ms", 500.0)
    return max(0.0, min(1.0, ms / 1000.0))


def note_pause(source_id: str | None = None) -> None:
    """
    同进程内"刚刚停用/暂停"的即时通知：版本号 +1 并让缓存失效。

    为什么需要它：缓存 TTL 内暂停必须立刻生效（用户的"停止"不能等 0.5s），
    而跨进程的调度器仍由 TTL 兜底 ≤1s。
    """
    with _CANCEL_LOCK:
        if source_id is None:
            _CANCEL_CACHE.clear()
            for key in list(_CANCEL_VERSION):
                _CANCEL_VERSION[key] += 1
            return
        _CANCEL_VERSION[source_id] = _CANCEL_VERSION.get(source_id, 0) + 1
        _CANCEL_CACHE.pop(source_id, None)


def pause_version(source_id: str) -> int:
    with _CANCEL_LOCK:
        return int(_CANCEL_VERSION.get(source_id, 0))


def _read_pause_row(source_id: str) -> tuple[bool | None, str | None, bool | None]:
    """一次单列查询（不建 ORM、不写库）；库不可用时返回 (None, None, None)。"""
    try:
        from ..db import raw_connect
        con = raw_connect()
        try:
            row = con.execute("SELECT enabled, status, soft_deleted FROM registry_sources "
                              "WHERE source_id=?", (source_id,)).fetchone()
        finally:
            con.close()
    except Exception:  # noqa: BLE001 —— 读失败不能假装"允许"，由调用方保守处理
        log.warning("pause_state: 读取失败 %s", source_id, exc_info=True)
        return None, None, None
    if row is None:
        return False, None, None
    return bool(row[0]), str(row[1] or ""), bool(row[2])


def pause_state(source_id: str, *, refresh: bool = False,
                now: float | None = None) -> PauseState:
    """该源现在是否允许**发起新的外部请求**（enabled + 可调度状态 + 未软删）。"""
    t0 = time.monotonic() if now is None else now
    ttl = _pause_ttl()
    version = pause_version(source_id)
    if not refresh and ttl > 0:
        with _CANCEL_LOCK:
            hit = _CANCEL_CACHE.get(source_id)
        if hit is not None and hit[0] + ttl > t0 and hit[1].version == version:
            return replace(hit[1], cached=True)
    enabled, status, deleted = _read_pause_row(source_id)
    if enabled is None:
        state = PauseState(source_id=source_id, allowed=False, version=version,
                           reason_code="PAUSE_CHECK_FAILED", checked_at=t0)
        return state
    allowed = bool(enabled) and status in SCHEDULABLE_STATUSES and not bool(deleted)
    reason = None
    if not allowed:
        if deleted:
            reason = "SOURCE_DELETED"
        elif not enabled:
            reason = "SOURCE_DISABLED"
        elif status and status not in SCHEDULABLE_STATUSES:
            reason = "STATUS_NOT_SCHEDULABLE"
        else:
            reason = "NOT_ALLOWED"
    state = PauseState(source_id=source_id, allowed=allowed, enabled=enabled, status=status,
                       soft_deleted=bool(deleted), reason_code=reason, version=version,
                       cached=False, checked_at=t0)
    if ttl > 0:
        with _CANCEL_LOCK:
            _CANCEL_CACHE[source_id] = (t0, state)
    return state


def is_paused(source_id: str, *, refresh: bool = False) -> bool:
    return not pause_state(source_id, refresh=refresh).allowed


def cancel_check(source_id: str, *, on_cancel=None):
    """
    造一个给 `fetch.HttpClient(cancel_check=...)` 用的闭包（每次真实请求前调用）。

    返回 True = 已暂停/取消 → `HttpClient` 记 `error_type/reason_code=CANCELLED` 并且
    **不再发新请求**。`on_cancel(state)` 用于让调用方记账（审计留痕）。
    """
    def _check() -> bool:
        state = pause_state(source_id)
        if state.allowed:
            return False
        if on_cancel is not None:
            try:
                on_cancel(state)
            except Exception:  # noqa: BLE001
                pass
        return True
    return _check


def record_pause_trace(session, source_id: str, *, reason_code: str, reason: str,
                       actor: str = "scheduler") -> None:
    """暂停导致"已认领未执行/中途取消"的留痕（复用 status_history 的纯属性行）。"""
    row = session.get(RegistrySource, source_id)
    if row is None:
        return
    # from=to=当前状态的一行"纯属性变更"：既不伪造状态迁移，也留下"谁/何时/为什么"。
    service.record_governance_change(session, row,
                                     {"cancelled_run": (None, "%s（%s）" % (reason_code,
                                                                            reason[:160]))},
                                     actor=actor, reason_code="PAUSED_CANCEL")
