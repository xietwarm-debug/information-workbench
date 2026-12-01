"""
health_service.py —— 健康层：到期认领 / 退避 / 熔断 / 漂移检测 / 状态迁移 / 复核入队

职责边界（architecture_v06 §5、§6）：
- 只读写 `registry_sources` / `source_health` / `source_status_history` / `review_queue`
  与我自己的漂移事件表 `source_drift_events`（models.py 里没有这张表，且本轮不允许改 models.py，
  因此本模块自己声明并在首次使用时 `CREATE TABLE IF NOT EXISTS` 补齐，见 `_ensure_drift_table`）。
- 不碰网络、不解析内容：所有事实由调用方（probe_service / scheduler）传入。

三条与 v0.5 不同的硬性差异（§5.3）：
1. **绝不自动停用订阅**：连续失败只 `status='degraded'` + `breaker_state='open'`，
   只有 `dead`（404/410 连击 3 次）与 `suspended`（robots/人工）才停采，且都可自动回到 `verified`。
2. 退避只在**同错误类型连续失败**时增长，任何成功清零（v0.5 把不同错误一视同仁）。
3. 429 不算失败（H5）：只设 `backoff_until`，`consecutive_failures` 不变。
"""
from __future__ import annotations

import logging

import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from sqlalchemy import Boolean, DateTime, Index, Integer, JSON, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from ..config import settings
from ..db import Base, engine, session_scope
from ..models import utcnow
from . import identity, service
from .models import ProbeRun, RegistrySource, ReviewQueueItem, SourceHealth


log = logging.getLogger("iw.registry.health")
# ============================================================ 常量 / 阈值
BREAKER_STATES = ("closed", "open", "half_open")
SCHEDULABLE_STATUSES = ("verified", "active", "degraded")

# 漂移权重（§6.1 的加权和，封顶 100）
DRIFT_WEIGHTS: dict[str, int] = {
    "FORMAT_CHANGED": 22, "ITEM_COLLAPSE": 20, "DATE_FIELD_LOST": 16,
    "TEXT_SHORTER": 16, "SELECTOR_ROT": 14, "ENCODING_BROKEN": 12,
}
# 内部 flag → 契约 §5 的 drift kind（前端按 kind 上色）
DRIFT_KIND: dict[str, str] = {
    "FORMAT_CHANGED": "format_change",
    "ITEM_COLLAPSE": "item_count_collapse",
    "DATE_FIELD_LOST": "date_field_lost",
    "TEXT_SHORTER": "body_length_shift",
    "SELECTOR_ROT": "selector_rot",
    "ENCODING_BROKEN": "encoding_broken",
    "HTTP_STREAK": "http_streak",
}
FEED_FORMATS = ("rss", "atom", "rdf")
DEGRADED_FORMATS = ("html", "csv", "binary", "text")

DRIFT_CONFIRM_RUNS = 2          # 同一条漂移连续出现 2 次才确认（§6.1 H6–H9）
DRIFT_EVENT_WINDOW_HOURS = 12   # 只在 12 小时内累计"连续"
DRIFT_REVIEW_SCORE = 60.0
DRIFT_FLAG_CLEAR_SUCCESSES = 10  # 连续 10 次健康运行后清空漂移标记（允许自愈）


# ============================================================ 漂移事件表（自查建表）
class SourceDriftEvent(Base):
    """
    漂移事件（只追加）。契约 §5 `GET /registry/health/drift` 的 `drift_id` 就是本表主键。

    为什么不在 `registry/models.py` 里：该文件由另一位工程师独占，本轮不允许改 schema；
    本表用 `CREATE TABLE IF NOT EXISTS` 在首次使用时补齐（新库由 `create_all()` 建，
    老库由这里兜底），因此**不需要** Alembic 迁移即可工作。若后续统一到 models.py，
    列名与本表一致即可平滑迁移。
    """
    __tablename__ = "source_drift_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[str] = mapped_column(String(28), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)      # 契约 kind
    flag: Mapped[str] = mapped_column(String(32), nullable=False)      # 内部 flag
    severity: Mapped[str] = mapped_column(String(8), nullable=False, server_default="warning")
    before: Mapped[dict | None] = mapped_column(JSON)
    after: Mapped[dict | None] = mapped_column(JSON)
    streak: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    detail: Mapped[dict | None] = mapped_column(JSON)
    detected_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (Index("ix_drift_source_time", "source_id", "detected_at"),
                      Index("ix_drift_kind", "kind", "confirmed"))


_TABLE_READY = False
_TABLE_LOCK = threading.Lock()


def _ensure_drift_table() -> None:
    """幂等建表（老库/测试库都能补齐；失败不抛，由调用方的 SQL 兜底报错）。"""
    global _TABLE_READY
    if _TABLE_READY:
        return
    with _TABLE_LOCK:
        if _TABLE_READY:
            return
        try:
            SourceDriftEvent.__table__.create(engine, checkfirst=True)
            _TABLE_READY = True
        except Exception:  # noqa: BLE001
            _TABLE_READY = False


# ============================================================ 配置 / 时间工具
def _cfg() -> dict:
    """阈值来源：config.py 的 registry_* → DB `settings.registry` 覆盖（§6.1「全部可配」）。"""
    db: dict = {}
    try:
        from ..services.settings_service import get as get_setting
        db = get_setting("registry", {}) or {}
    except Exception:  # noqa: BLE001
        db = {}
    return {
        "breaker_threshold": int(db.get("breaker_threshold",
                                        getattr(settings, "registry_breaker_threshold", 5))),
        "backoff_base_minutes": int(db.get("backoff_base_minutes",
                                           getattr(settings, "registry_backoff_base_minutes", 5))),
        "backoff_max_minutes": int(db.get("backoff_max_minutes",
                                          getattr(settings, "registry_backoff_max_minutes", 720))),
        "breaker_base_minutes": int(db.get("breaker_base_minutes", 15)),
        "breaker_max_minutes": int(db.get("breaker_max_minutes", 240)),
        "stale_claim_minutes": int(db.get("stale_claim_minutes", 15)),
        "default_poll_minutes": int(db.get("default_poll_minutes",
                                           getattr(settings, "registry_default_poll_minutes", 60))),
        "item_collapse_ratio": float(db.get("item_collapse_ratio", 0.4)),
        "text_shorten_ratio": float(db.get("text_shorten_ratio", 0.45)),
        "date_lost_high": float(db.get("date_lost_high", 0.8)),
        "date_lost_low": float(db.get("date_lost_low", 0.2)),
        "drift_degraded_score": float(db.get("drift_degraded_score", DRIFT_REVIEW_SCORE)),
        "min_baseline_samples": int(db.get("min_baseline_samples", 3)),
    }


def _naive(dt: datetime | str | None) -> datetime | None:
    """库内统一存 naive UTC；外部传 aware 或 ISO 字符串时先换算到 UTC 再去掉 tzinfo。"""
    if dt is None:
        return None
    if isinstance(dt, str):
        dt = service.parse_dt(dt)
        if dt is None:
            return None
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _now(now: datetime | None = None) -> datetime:
    return _naive(now) or datetime.now(timezone.utc).replace(tzinfo=None)


def compute_backoff(level: int, *, base_seconds: int | None = None,
                    cap_seconds: int | None = None) -> int:
    """
    指数退避（秒）：base * 2**(level-1)，封顶 cap。

    默认 base=5min、cap=12h（config.py 的 registry_backoff_base_minutes / _max_minutes）。
    返回秒数，方便调用方直接加到 `backoff_until`；单调不减（level 越大越久）。
    """
    cfg = _cfg()
    base = int(base_seconds if base_seconds is not None else cfg["backoff_base_minutes"] * 60)
    cap = int(cap_seconds if cap_seconds is not None else cfg["backoff_max_minutes"] * 60)
    level = max(1, int(level))
    return min(cap, base * (2 ** (level - 1)))


def breaker_cooldown_seconds(level: int) -> int:
    """熔断冷却：15min * 2**(level-1)，上限 4h（§5.3）。"""
    cfg = _cfg()
    lvl = max(1, int(level))
    return min(cfg["breaker_max_minutes"] * 60,
               cfg["breaker_base_minutes"] * 60 * (2 ** (lvl - 1)))


def _ema(prev: float | None, sample: float, alpha: float = 0.4) -> float:
    """基线估计：指数加权移动平均（等价"最近 ~5 次"的重心，但不需要额外历史表）。"""
    if prev is None:
        return float(sample)
    return round(alpha * float(sample) + (1 - alpha) * float(prev), 4)


# ============================================================ 状态迁移（BFS 最短合法路径）
def transition_to(session: Session, row: RegistrySource, target: str, *, reason_code: str,
                  reason: str, actor: str, probe_id: str | None = None) -> dict:
    """
    用状态机白名单走**最短合法路径**（如 candidate→probed→verified、verified→degraded）。

    为什么需要它：`service.STATUS_TRANSITIONS` 是白名单，`candidate→verified`、`candidate→dead`
    都不是一步可达；自动流程必须按白名单一步步走，而不是直接赋 `status`。找不到路径时不硬改状态，
    只记复核项 `MANUAL_STATUS_OVERRIDE`（人工决策永远优先于自动化）。
    """
    if row.status == target:
        return {"from": row.status, "to": target, "changed": False, "path": []}
    path = _shortest_status_path(row.status, target)
    if not path:
        enqueue_review(session, "source", row.source_id, "MANUAL_STATUS_OVERRIDE",
                       severity="warning",
                       evidence={"from": row.status, "to": target, "reason": reason[:300]})
        return {"from": row.status, "to": target, "changed": False, "path": [],
                "error": "INVALID_STATUS_TRANSITION:%s->%s" % (row.status, target)}
    steps: list[dict] = []
    for step in path:
        steps.append(service.transition(session, row, step, reason_code=reason_code,
                                        reason=reason, actor=actor, probe_id=probe_id))
    return {"from": steps[0]["from"] if steps else row.status, "to": row.status,
            "changed": True, "path": path, "steps": steps}


def _shortest_status_path(src: str, dst: str, max_depth: int = 4) -> list[str]:
    if src == dst:
        return []
    frontier: list[list[str]] = [[src]]
    seen = {src}
    for _ in range(max_depth):
        nxt: list[list[str]] = []
        for path in frontier:
            for step in service.STATUS_TRANSITIONS.get(path[-1], set()):
                if step in seen:
                    continue
                if step == dst:
                    return path[1:] + [step]
                seen.add(step)
                nxt.append(path + [step])
        frontier = nxt
    return []


# ============================================================ source_health 读写
def ensure_health(session: Session, source_id: str) -> SourceHealth:
    h = session.get(SourceHealth, source_id)
    if h is None:
        h = SourceHealth(source_id=source_id, consecutive_failures=0, consecutive_successes=0,
                         total_runs=0, total_failures=0, backoff_level=0,
                         breaker_state="closed", breaker_level=0, drift_score=0.0,
                         drift_flags=[], baseline_samples=0)
        session.add(h)
        session.flush()
    return h


def breaker_transition(source_id: str, event: str, *, now: datetime | None = None) -> str:
    """
    熔断状态迁移：event ∈ success / failure / half_open / expire。

    - success   : 任何状态 → closed，level 归零（半开探活成功后必须真正恢复）
    - failure   : closed→open（达阈值）/ half_open→open（探活失败，level+1）
    - half_open : open → half_open（冷却到期，允许 1 次探活请求）
    - expire    : 显式关闭（人工处置）
    """
    now = _now(now)
    with session_scope() as session:
        h = ensure_health(session, source_id)
        state = h.breaker_state or "closed"
        level = int(h.breaker_level or 0)
        if event == "success":
            h.breaker_state = "closed"
            h.breaker_level = 0
            h.breaker_opened_at = None
            h.next_half_open_at = None
        elif event == "failure":
            if state == "half_open":
                level += 1
            h.breaker_level = min(4, level)
            h.breaker_state = "open"
            h.breaker_opened_at = now
            h.next_half_open_at = now + timedelta(seconds=breaker_cooldown_seconds(
                int(h.breaker_level)))
        elif event == "half_open":
            h.breaker_state = "half_open"
        elif event == "expire":
            h.breaker_state = "closed"
            h.breaker_level = 0
            h.next_half_open_at = None
        else:
            raise ValueError("未知的熔断事件：%r（success/failure/half_open/expire）" % event)
        session.flush()
        return h.breaker_state


def enqueue_review(session: Session, subject_type: str, subject_id: str, reason_code: str, *,
                   severity: str = "warning", due_in_days: int = 5,
                   evidence: dict | None = None, probe_id: str | None = None) -> str:
    """
    入复核队列（同一 subject+reason 已有 open 项时**不重复入队**，返回已有 review_id）。

    去重很关键：200 源 × 每轮都可能触发同一条规则，重复入队会把人类淹没。
    """
    exists = session.execute(
        select(ReviewQueueItem).where(ReviewQueueItem.subject_type == subject_type,
                                      ReviewQueueItem.subject_id == subject_id,
                                      ReviewQueueItem.reason_code == reason_code,
                                      ReviewQueueItem.status == "open")).scalars().first()
    if exists is not None:
        return exists.review_id
    row = session.get(RegistrySource, subject_id) if subject_type == "source" else None
    review_id = identity.make_id("review", subject_type, subject_id, reason_code,
                                 str(int(datetime.now(timezone.utc).timestamp())))
    item = ReviewQueueItem(
        review_id=review_id, subject_type=subject_type, subject_id=subject_id,
        display_name=(row.display_name if row is not None else None),
        reason_code=reason_code, severity=severity, priority=100,
        due_at=service.due_at_default(due_in_days), status="open",
        evidence_refs=([str(evidence)[:800]] if evidence else None),
        probe_id=probe_id)
    session.add(item)
    session.flush()
    return review_id


# ============================================================ 漂移检测
def drift_score(flags: Iterable[str]) -> float:
    """§6.1 的加权和（封顶 100）。"""
    total = sum(DRIFT_WEIGHTS.get(f, 0) for f in set(flags or ()))
    return float(min(100, total))


def _baseline(h: SourceHealth) -> dict:
    return {"items": h.item_count_median, "text_chars": h.text_chars_median,
            "date_coverage": h.date_coverage_median, "format": h.observed_format_prev,
            "samples": int(h.baseline_samples or 0)}


def detect_drift_sample(sample: dict, baseline: dict, *, cfg: dict | None = None,
                        kind: str | None = None) -> list[dict]:
    """
    纯函数：一次样本 vs 基线的比，返回命中的漂移候选 [{flag, before, after, detail}]。

    baseline.samples < min_baseline_samples 时**不判定**：没有基线就没有"漂移"，
    否则新源首跑就会被误判成条目塌陷（这正是 v0.5 缺失漂移能力的原因之一）。
    """
    cfg = cfg or _cfg()
    out: list[dict] = []
    if int(baseline.get("samples") or 0) < cfg["min_baseline_samples"]:
        return out

    b_items = baseline.get("items")
    items = sample.get("items")
    if b_items is not None and b_items >= 3 and items is not None:
        if items < max(1, cfg["item_collapse_ratio"] * float(b_items)):
            out.append({"flag": "ITEM_COLLAPSE", "before": {"items": b_items},
                        "after": {"items": items},
                        "detail": "条目数低于基线的 %.0f%%"
                                  % (cfg["item_collapse_ratio"] * 100)})
            if (kind or "").startswith("html"):
                out.append({"flag": "SELECTOR_ROT", "before": {"items": b_items},
                            "after": {"items": items},
                            "detail": "HTML 列表页返回 0/极少条目，选择器可能腐烂"})

    b_fmt = baseline.get("format")
    fmt = sample.get("observed_format")
    if b_fmt and fmt and b_fmt != fmt and b_fmt in FEED_FORMATS and fmt in DEGRADED_FORMATS:
        out.append({"flag": "FORMAT_CHANGED", "before": {"format": b_fmt},
                    "after": {"format": fmt},
                    "detail": "接入形态从 %s 变为 %s（建议改用 html/sitemap 适配器）"
                              % (b_fmt, fmt)})

    b_date = baseline.get("date_coverage")
    date_cov = sample.get("date_coverage")
    if b_date is not None and date_cov is not None:
        if float(b_date) >= cfg["date_lost_high"] and float(date_cov) <= cfg["date_lost_low"]:
            out.append({"flag": "DATE_FIELD_LOST", "before": {"date_coverage": b_date},
                        "after": {"date_coverage": date_cov},
                        "detail": "日期字段覆盖率从 %.2f 掉到 %.2f" % (b_date, date_cov)})

    b_txt = baseline.get("text_chars")
    txt = sample.get("text_chars")
    if b_txt and b_txt >= 300 and txt is not None:
        if float(txt) < cfg["text_shorten_ratio"] * float(b_txt):
            out.append({"flag": "TEXT_SHORTER", "before": {"text_chars": b_txt},
                        "after": {"text_chars": txt},
                        "detail": "正文长度下降超过 %.0f%%"
                                  % ((1 - cfg["text_shorten_ratio"]) * 100)})
    return out


def record_drift(session: Session, source_id: str, hits: list[dict], *,
                 now: datetime | None = None) -> dict:
    """把漂移候选落成事件行，并按"连续 2 次"确认。"""
    _ensure_drift_table()
    now = _now(now)
    confirmed: list[str] = []
    pending: list[str] = []
    for hit in hits:
        flag = hit["flag"]
        kind = DRIFT_KIND.get(flag, flag.lower())
        window = now - timedelta(hours=DRIFT_EVENT_WINDOW_HOURS)
        recent = session.execute(
            select(SourceDriftEvent).where(SourceDriftEvent.source_id == source_id,
                                           SourceDriftEvent.flag == flag,
                                           SourceDriftEvent.detected_at >= window)
            .order_by(SourceDriftEvent.detected_at.desc())).scalars().first()
        streak = int(recent.streak if recent is not None else 0) + 1
        is_confirmed = streak >= DRIFT_CONFIRM_RUNS
        session.add(SourceDriftEvent(
            source_id=source_id, kind=kind, flag=flag,
            severity="error" if is_confirmed else "warning",
            before=hit.get("before"), after=hit.get("after"), streak=streak,
            confirmed=is_confirmed, detail={"note": hit.get("detail")}, detected_at=now))
        (confirmed if is_confirmed else pending).append(flag)
    if confirmed:
        h = ensure_health(session, source_id)
        flags = sorted(set(list(h.drift_flags or []) + confirmed))
        h.drift_flags = flags
        h.drift_score = drift_score(flags)
        h.last_drift_at = now
    session.flush()
    h = ensure_health(session, source_id)
    return {"confirmed": confirmed, "pending": pending,
            "score": float(h.drift_score or 0.0), "flags": list(h.drift_flags or [])}


# ============================================================ 结果记录（唯一写入入口）
def record_outcome(source_id: str, *, ok: bool, error_type: str | None = None,
                   http_status: int | None = None, items: int = 0,
                   text_chars: float | None = None, date_coverage: float | None = None,
                   observed_format: str | None = None, elapsed_ms: int = 0,
                   bytes_received: int = 0, retry_after_s: float | None = None,
                   kind: str | None = None, now: datetime | None = None,
                   probe_id: str | None = None,
                   advance_next_run: bool = True) -> dict:
    """
    记录一次运行结果，并据此更新退避 / 熔断 / 漂移 / 状态（§6.1 H1–H12 的唯一落点）。

    调用方只提供"事实"，这里负责"治理"：
      * 401/403/451 连 2 次 → suspended（H1）
      * 404/410 连 3 次     → dead（H2）
      * 5xx 连 3 次         → degraded + backoff_level≥2（H3）
      * 连续失败 ≥ 阈值     → breaker open（H4）
      * 429                 → 只设 backoff_until（H5），不计失败
      * 漂移                → drift 事件 + drift_flags + review（H6–H11）
    """
    cfg = _cfg()
    now = _now(now)
    result: dict[str, Any] = {"source_id": source_id, "ok": bool(ok),
                              "now": service.iso_z(now)}
    with session_scope() as session:
        row = session.get(RegistrySource, source_id)
        if row is None:
            result["error"] = "SOURCE_NOT_FOUND"
            return result
        h = ensure_health(session, source_id)
        h.total_runs = int(h.total_runs or 0) + 1
        result["breaker_before"] = h.breaker_state

        # ---------------- 429：只退避，不计失败（H5）
        if not ok and http_status == 429:
            wait = float(retry_after_s) if retry_after_s else 1800.0
            h.backoff_until = now + timedelta(seconds=max(30.0, min(wait, 86400.0)))
            h.last_error_type = "ACCESS_RESTRICTED"
            h.last_error_at = now
            result.update({"counted_failure": False, "reason": "RATE_LIMITED",
                           "backoff_until": service.iso_z(h.backoff_until)})
            session.flush()
            return result

        if ok:
            h.consecutive_failures = 0
            h.consecutive_successes = int(h.consecutive_successes or 0) + 1
            h.backoff_level = 0
            h.backoff_until = None
            if (h.breaker_state or "closed") != "closed":
                h.breaker_state = "closed"
                h.breaker_level = 0
                h.breaker_opened_at = None
                h.next_half_open_at = None
                result["breaker_recovered"] = True

            # ---- 漂移判定（本次样本 vs 旧基线）
            sample = {"items": int(items or 0),
                      "text_chars": float(text_chars) if text_chars is not None else None,
                      "date_coverage": float(date_coverage) if date_coverage is not None else None,
                      "observed_format": observed_format}
            hits = detect_drift_sample(sample, _baseline(h), cfg=cfg,
                                       kind=kind or row.endpoint_kind)
            drift = record_drift(session, source_id, hits, now=now) if hits else {
                "confirmed": [], "pending": [], "score": float(h.drift_score or 0.0),
                "flags": list(h.drift_flags or [])}
            result["drift"] = drift
            result["drift_score"] = drift["score"]

            # ---- 基线推进：**只在"没命中漂移"时推进**
            # 否则基线会追着坏数据跑（一次 HTML 化之后 observed_format_prev 就变成 html），
            # 第二次同样的坏样本反而不算漂移 —— 那正是漂移检测最常见的自欺。
            if not hits:
                h.baseline_samples = int(h.baseline_samples or 0) + 1
                if sample["items"]:
                    h.item_count_median = _ema(h.item_count_median, sample["items"])
                if sample["text_chars"]:
                    h.text_chars_median = _ema(h.text_chars_median, sample["text_chars"])
                if sample["date_coverage"] is not None:
                    h.date_coverage_median = _ema(h.date_coverage_median,
                                                  sample["date_coverage"])
                if observed_format:
                    h.observed_format_prev = observed_format
            row.last_run_at = now
            row.last_success_at = now

            # ---- 漂移确认后的状态与复核（H6–H11）
            if drift["confirmed"]:
                score = float(drift["score"])
                enqueue_review(session, "source", source_id, "DRIFT_" + drift["confirmed"][0],
                               severity="warning" if score < 85 else "error",
                               evidence={"flags": drift["confirmed"], "score": score})
                if score >= cfg["drift_degraded_score"] and row.status in ("verified", "active"):
                    transition_to(session, row, "degraded", reason_code="DRIFT_DETECTED",
                                  reason="漂移分 %.1f（%s）"
                                         % (score, ",".join(drift["confirmed"])),
                                  actor="health")
                    result["status_changed"] = "degraded"
            elif list(h.drift_flags or []) and \
                    int(h.consecutive_successes or 0) >= DRIFT_FLAG_CLEAR_SUCCESSES:
                # 连续健康 → 允许自愈，但只清标记、不改人工设置的状态
                h.drift_flags = []
                h.drift_score = 0.0
                result["drift_cleared"] = True
            result["state"] = "ok"
        else:
            h.consecutive_successes = 0
            h.consecutive_failures = int(h.consecutive_failures or 0) + 1
            h.total_failures = int(h.total_failures or 0) + 1
            h.last_error_type = (error_type or "UNKNOWN")[:40]
            h.last_error_at = now
            transient = (error_type in ("TIMEOUT", "NETWORK", "INTERNAL")
                         or (http_status is not None and 500 <= http_status < 600)
                         or http_status is None)
            if transient:
                h.backoff_level = int(h.backoff_level or 0) + 1
                h.backoff_until = now + timedelta(seconds=compute_backoff(h.backoff_level))
            row.last_run_at = now
            result.update({"counted_failure": True, "backoff_level": int(h.backoff_level or 0),
                           "backoff_until": service.iso_z(h.backoff_until)})

            # ---- H1/H2/H3：按状态码连击分级处理
            fails = int(h.consecutive_failures)
            if http_status in (401, 403, 451) and fails >= 2:
                transition_to(session, row, "suspended", reason_code="AUTH_REQUIRED",
                              reason="鉴权墙连击 %d 次（HTTP %s）" % (fails, http_status),
                              actor="health", probe_id=probe_id)
                enqueue_review(session, "source", source_id, "AUTH_WALL_STREAK",
                               evidence={"http_status": http_status, "fails": fails},
                               probe_id=probe_id)
                result["status_changed"] = "suspended"
            elif http_status in (404, 410) and fails >= 3:
                transition_to(session, row, "dead", reason_code="GONE_STREAK",
                              reason="下线连击 %d 次（HTTP %s）" % (fails, http_status),
                              actor="health", probe_id=probe_id)
                result["status_changed"] = "dead"
            elif http_status is not None and 500 <= http_status < 600 and fails >= 3:
                h.backoff_level = max(int(h.backoff_level or 0), 2)
                h.backoff_until = now + timedelta(seconds=compute_backoff(h.backoff_level))
                if row.status in ("verified", "active"):
                    transition_to(session, row, "degraded", reason_code="SERVER_ERROR_STREAK",
                                  reason="5xx 连击 %d 次（HTTP %s）" % (fails, http_status),
                                  actor="health", probe_id=probe_id)
                    result["status_changed"] = "degraded"
                _ensure_drift_table()
                session.add(SourceDriftEvent(
                    source_id=source_id, kind=DRIFT_KIND["HTTP_STREAK"], flag="HTTP_STREAK",
                    severity="error" if fails >= 5 else "warning",
                    before={"consecutive_failures": fails - 1},
                    after={"consecutive_failures": fails, "http_status": http_status},
                    streak=fails, confirmed=fails >= 3,
                    detail={"note": "5xx 连击"}, detected_at=now))

            # ---- H4：熔断
            if fails >= cfg["breaker_threshold"]:
                h.breaker_level = min(4, int(h.breaker_level or 0) + 1)
                h.breaker_state = "open"
                h.breaker_opened_at = now
                h.next_half_open_at = now + timedelta(
                    seconds=breaker_cooldown_seconds(int(h.breaker_level)))
                enqueue_review(session, "source", source_id, "BREAKER_OPEN",
                               evidence={"fails": fails, "error_type": error_type},
                               probe_id=probe_id)
                result["breaker_state"] = "open"
            result["state"] = "failed"

        if advance_next_run:
            row.next_run_at = _advance_next_run(row, now, cfg)
        session.flush()
        result.update({"consecutive_failures": int(h.consecutive_failures or 0),
                       "breaker_state": h.breaker_state,
                       "backoff_level": int(h.backoff_level or 0),
                       "backoff_until": service.iso_z(h.backoff_until),
                       "next_run_at": service.iso_z(row.next_run_at),
                       "drift_flags": list(h.drift_flags or []),
                       "drift_score": float(h.drift_score or 0.0),
                       "status": row.status})
    return result


def _advance_next_run(row: RegistrySource, now: datetime, cfg: dict | None = None) -> datetime:
    """下一次到期：calendar 规则优先，否则 poll_interval_minutes（退避由 backoff_until 另行约束）。"""
    cfg = cfg or _cfg()
    rule = row.schedule_rule or {}
    if isinstance(rule, dict) and rule.get("kind") == "calendar":
        slot = next_slot(rule, now)
        if slot is not None:
            return slot
    minutes = int(row.poll_interval_minutes or cfg["default_poll_minutes"])
    return now + timedelta(minutes=max(1, minutes))


def next_slot(rule: dict, now: datetime) -> datetime | None:
    """
    发布日历：返回下一个槽位（local→UTC）。

    支持 `{"kind":"calendar","timezone":"America/New_York","slots":[{"cron":"30 6 * * 1-5"}]}`。
    用 APScheduler 的 CronTrigger 解析 cron（不自造 cron 解析器），查找窗口由 cron 触发时间决定。
    """
    if not isinstance(rule, dict):
        return None
    slots = rule.get("slots") or []
    tzname = rule.get("timezone") or "UTC"
    try:
        from apscheduler.triggers.cron import CronTrigger
    except Exception:  # noqa: BLE001
        return None
    best: datetime | None = None
    ref = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    for slot in slots:
        expr = (slot or {}).get("cron") if isinstance(slot, dict) else slot
        if not expr:
            continue
        try:
            trig = CronTrigger.from_crontab(str(expr), timezone=tzname)
        except Exception:  # noqa: BLE001
            continue
        fire = trig.get_next_fire_time(None, ref)
        if fire is None:
            continue
        fire_utc = fire.astimezone(timezone.utc).replace(tzinfo=None)
        if best is None or fire_utc < best:
            best = fire_utc
    return best


# ============================================================ 到期认领（调度器契约）
def _claim_connection() -> sqlite3.Connection:
    """认领必须走独立连接 + BEGIN IMMEDIATE（不依赖进程内锁，见 §5.5 风险 C）。"""
    con = sqlite3.connect(str(settings.db_path), timeout=30, isolation_level=None)
    con.execute("PRAGMA busy_timeout=30000")
    return con



def _due_candidates(now: datetime) -> list[RegistrySource]:
    """SQL 只做粗筛（走 ix_regsrc_due）；时间比较放 Python，避免 SQLite 文本时间格式差异。"""
    with session_scope() as session:
        rows = session.execute(
            select(RegistrySource).where(
                RegistrySource.soft_deleted.is_(False),
                RegistrySource.enabled.is_(True),
                RegistrySource.status.in_(SCHEDULABLE_STATUSES),
                RegistrySource.claimed_at.is_(None))).scalars().all()
        health = {h.source_id: h for h in session.execute(select(SourceHealth)).scalars().all()}
        out: list[RegistrySource] = []
        for row in rows:
            from .admission import valid_receipt
            if not valid_receipt(session, row, now=now):
                continue
            nxt = _naive(row.next_run_at)
            if nxt is not None and nxt > now:
                continue                  # 还没到期
            h = health.get(row.source_id)
            if h is not None:
                if h.backoff_until is not None and _naive(h.backoff_until) > now:
                    continue
                if (h.breaker_state or "closed") == "open":
                    nxt = _naive(h.next_half_open_at)
                    if nxt is None or nxt > now:
                        continue          # 熔断打开且未到半开时间：本轮跳过
            out.append(row)
        # 排序：优先级 → 到期时间（NULL 视为最早）→ source_id（稳定第三键，杜绝饥饿）
        # 注意 priority_class=0 是合法取值，不能用 `or 100`（0 会被当成 falsy）
        out.sort(key=lambda r: (int(r.priority_class if r.priority_class is not None else 100),
                                _naive(r.next_run_at) or datetime(1970, 1, 1),
                                r.source_id))
        return out


def claim_due(limit: int = 24, *, now: datetime | None = None,
              global_budget: dict | None = None, worker_id: str = "scheduler") -> list[str]:
    """
    原子认领到期源（与 research/tasks.py 的 `BEGIN IMMEDIATE` 同一协议）。

    global_budget 支持：
      {"max_sources_per_tick": int, "requests_remaining": int,
       "requests_per_source": int, "daily": DailyRequestBudget}
    任一条件不满足即**减少本轮认领数**（绝不"先认领再发现没预算"），
    结果写在 `claim_due.last_result` 供 tick 统计与告警使用。
    """
    cfg = _cfg()
    now = _now(now)
    budget = dict(global_budget or {})
    allowed = int(limit) if limit else int(
        getattr(settings, "registry_max_sources_per_tick", 40))
    if budget.get("max_sources_per_tick"):
        allowed = min(allowed, int(budget["max_sources_per_tick"]))
    per_source = int(budget.get("requests_per_source") or 1)
    remaining = budget.get("requests_remaining")
    if remaining is not None:
        allowed = min(allowed, int(remaining) // max(1, per_source))
    daily = budget.get("daily")
    if daily is not None:
        allowed = min(allowed, int(daily.remaining) // max(1, per_source))

    claim_due.last_result = {"budget_limited": allowed <= 0, "allowed": allowed,
                             "daily": (daily.snapshot() if daily is not None else None)}
    if allowed <= 0:
        return []

    candidates = _due_candidates(now)[: max(allowed * 3, allowed)]
    if not candidates:
        claim_due.last_result.update({"candidates": 0, "claimed": 0})
        return []

    token = "%s:%d" % (worker_id[:24], int(now.timestamp()))
    claimed: list[str] = []
    con = _claim_connection()
    try:
        con.execute("BEGIN IMMEDIATE")
        for row in candidates:
            if len(claimed) >= allowed:
                break
            # BEGIN IMMEDIATE prevents a configuration writer from racing this
            # fresh receipt check and the claim. A stale candidate is not authority.
            from .admission import execution_check, configuration_fingerprint
            if not execution_check(row.source_id, configuration_fingerprint(row)).allowed:
                continue
            cur = con.execute(
                "UPDATE registry_sources SET claimed_at=?, claimed_by=? "
                "WHERE source_id=? AND claimed_at IS NULL AND enabled=1 AND soft_deleted=0",
                (now.strftime("%Y-%m-%d %H:%M:%S.%f"), token, row.source_id))
            if cur.rowcount == 1:
                claimed.append(row.source_id)
        con.execute("COMMIT")
    except sqlite3.Error:
        try:
            con.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        con.close()

    if claimed:
        # 熔断 open 但已到半开时间的源：认领即转 half_open（本轮只允许 1 次请求）
        with session_scope() as session:
            for sid in claimed:
                h = session.get(SourceHealth, sid)
                if h is not None and (h.breaker_state or "closed") == "open":
                    h.breaker_state = "half_open"
    claim_due.last_result.update({"candidates": len(candidates), "claimed": len(claimed)})
    return claimed


claim_due.last_result = {}      # type: ignore[attr-defined]


def release_claim(source_ids: Iterable[str], *, worker_id: str | None = None) -> int:
    """释放认领（正常结束后必须调用，否则该源要等 `reclaim_stale` 才能再跑）。"""
    ids = list(source_ids or [])
    if not ids:
        return 0
    con = _claim_connection()
    try:
        con.execute("BEGIN IMMEDIATE")
        n = 0
        for sid in ids:
            cur = con.execute(
                "UPDATE registry_sources SET claimed_at=NULL, claimed_by=NULL WHERE source_id=?",
                (sid,))
            n += cur.rowcount
        con.execute("COMMIT")
        return n
    finally:
        con.close()


def reclaim_stale(older_than_minutes: int | None = None, *, now: datetime | None = None) -> int:
    """
    回收陈旧认领（进程崩溃遗留）。**崩溃也算一次失败尝试**：`backoff_level += 1`，
    但不写 `collection_jobs`（避免污染成功率分母，A2 §2.2 的口径教训）。
    """
    cfg = _cfg()
    minutes = int(older_than_minutes if older_than_minutes is not None
                  else cfg["stale_claim_minutes"])
    now = _now(now)
    cutoff = now - timedelta(minutes=max(1, minutes))
    recovered = 0
    with session_scope() as session:
        rows = session.execute(select(RegistrySource).where(
            RegistrySource.claimed_at.is_not(None))).scalars().all()
        for row in rows:
            claimed_at = _naive(row.claimed_at)
            if claimed_at is None or claimed_at > cutoff:
                continue
            last_run = _naive(row.last_run_at)
            row.claimed_at = None
            row.claimed_by = None
            if last_run is None or last_run < claimed_at:
                h = ensure_health(session, row.source_id)
                h.backoff_level = int(h.backoff_level or 0) + 1
                h.backoff_until = now + timedelta(seconds=compute_backoff(h.backoff_level))
            recovered += 1
        session.flush()
    return recovered


def advance_next_run(source_id: str, *, now: datetime | None = None,
                     rule: dict | None = None, cleared_claim: bool = True) -> dict:
    """推进 `next_run_at`（正常结束后调用；与 `release_claim` 一起构成一次 tick 的收尾）。"""
    now = _now(now)
    with session_scope() as session:
        row = session.get(RegistrySource, source_id)
        if row is None:
            raise service.RegistryError("SOURCE_NOT_FOUND", "来源不存在：%s" % source_id,
                                       status=404)
        if rule is not None:
            row.schedule_rule = rule
        row.next_run_at = _advance_next_run(row, now)
        if cleared_claim:
            row.claimed_at = None
            row.claimed_by = None
        session.flush()
        return {"source_id": source_id, "next_run_at": service.iso_z(row.next_run_at)}


# ============================================================ 诊断 / 报表
def evaluate_health(source_id: str, *, now: datetime | None = None) -> dict:
    """单源健康快照（不写库）。"""
    now = _now(now)
    with session_scope() as session:
        row = session.get(RegistrySource, source_id)
        if row is None:
            raise service.RegistryError("SOURCE_NOT_FOUND", "来源不存在：%s" % source_id,
                                       status=404)
        h = session.get(SourceHealth, source_id)
        payload = service.health_payload(row, h, now)
        payload.update({
            "source_id": source_id, "status": row.status,
            "drift_score": float(h.drift_score or 0) if h else 0.0,
            "drift_flags": list(h.drift_flags or []) if h else [],
            "baseline": _baseline(h) if h else {},
            "breaker_level": int(h.breaker_level or 0) if h else 0,
            "next_half_open_at": service.iso_z(h.next_half_open_at) if h else None,
            "schedulable": (row.status in SCHEDULABLE_STATUSES and bool(row.enabled)
                            and not row.soft_deleted),
        })
        return payload


def health_overview(*, now: datetime | None = None) -> dict:
    """契约 §5 `/registry/health/overview` 的响应体。"""
    now = _now(now)
    with session_scope() as session:
        rows = session.execute(select(RegistrySource).where(
            RegistrySource.soft_deleted.is_(False))).scalars().all()
        health = {h.source_id: h for h in session.execute(select(SourceHealth)).scalars().all()}
        orgs = {o.organization_id: o for o in _organizations(session)}
        totals = {"sources": len(rows), "healthy": 0, "degraded": 0, "suspended": 0,
                  "dead": 0, "probing": 0}
        by_cat: dict[str, dict] = {}
        by_org: dict[str, dict] = {}
        failures: list[dict] = []
        drift_open = 0
        for row in rows:
            h = health.get(row.source_id)
            state = service.health_payload(row, h, now)["state"]
            if row.claimed_at is not None:
                totals["probing"] += 1
            # 汇总口径：**以来源状态优先、健康态其次**。
            # 只按 health.state 统计会让 status=degraded/probed 的源被算成 healthy
            # （导入后尚无 health 行，state 默认 healthy），概览就会失真。
            if row.status == "suspended":
                totals["suspended"] += 1
                eff = "suspended"
            elif row.status == "dead":
                totals["dead"] += 1
                eff = "dead"
            elif state != "healthy" or row.status in ("degraded", "probed"):
                totals["degraded"] += 1
                eff = "degraded"
            else:
                totals["healthy"] += 1
                eff = "healthy"
            cat = row.domain_category or "other"
            bucket = by_cat.setdefault(cat, {"domain_category": cat, "sources": 0,
                                            "healthy": 0, "degraded": 0})
            bucket["sources"] += 1
            if eff == "healthy":
                bucket["healthy"] += 1
            else:
                bucket["degraded"] += 1
            ob = by_org.setdefault(row.organization_id,
                                   {"organization_id": row.organization_id,
                                    "organization_name": (orgs[row.organization_id].display_name
                                                          if row.organization_id in orgs else None),
                                    "sources": 0, "failing": 0, "_quality": []})
            ob["sources"] += 1
            if eff != "healthy":
                ob["failing"] += 1
            if row.quality_score is not None:
                ob["_quality"].append(float(row.quality_score))
            fails = int(getattr(h, "consecutive_failures", 0) or 0)
            if fails > 0:
                failures.append({"source_id": row.source_id, "display_name": row.display_name,
                                 "consecutive_failures": fails,
                                 "last_error": (getattr(h, "last_error_type", None) or ""),
                                 "backoff_until": service.iso_z(getattr(h, "backoff_until", None)),
                                 "breaker_state": getattr(h, "breaker_state", "closed")})
            if (getattr(h, "drift_score", 0) or 0) > 0:
                drift_open += 1
        for ob in by_org.values():
            q = ob.pop("_quality", [])
            ob["avg_quality"] = round(sum(q) / len(q), 1) if q else None
        failures.sort(key=lambda f: (-f["consecutive_failures"], f["source_id"]))
    return {
        "generated_at": service.iso_z(now),
        "totals": totals,
        "by_domain_category": sorted(by_cat.values(), key=lambda x: -x["sources"]),
        "by_organization": sorted(by_org.values(), key=lambda x: -x["failing"])[:50],
        "top_failures": failures[:20],
        "drift_open": drift_open,
    }


def _organizations(session: Session):
    from .models import Organization
    return session.execute(select(Organization)).scalars().all()


def drift_events(*, since: datetime | None = None, flag: str | None = None,
                 source_id: str | None = None, limit: int = 200,
                 confirmed_only: bool = False) -> dict:
    """契约 §5 `/registry/health/drift`。"""
    _ensure_drift_table()
    since_dt = _naive(since)
    with session_scope() as session:
        q = select(SourceDriftEvent)
        if since_dt is not None:
            q = q.where(SourceDriftEvent.detected_at >= since_dt)
        if flag:
            q = q.where((SourceDriftEvent.kind == flag) | (SourceDriftEvent.flag == flag))
        if source_id:
            q = q.where(SourceDriftEvent.source_id == source_id)
        if confirmed_only:
            q = q.where(SourceDriftEvent.confirmed.is_(True))
        rows = session.execute(q.order_by(SourceDriftEvent.detected_at.desc(),
                                          SourceDriftEvent.id.desc())
                               .limit(max(1, int(limit)))).scalars().all()
        names = {r.source_id: r.display_name for r in session.execute(
            select(RegistrySource).where(
                RegistrySource.source_id.in_([r.source_id for r in rows] or [""]))
        ).scalars().all()}
        items = [{
            "drift_id": r.id, "source_id": r.source_id,
            "display_name": names.get(r.source_id),
            "kind": r.kind, "flag": r.flag, "severity": r.severity,
            "detected_at": service.iso_z(r.detected_at),
            "before": r.before or {}, "after": r.after or {},
            "streak": int(r.streak or 0), "confirmed": bool(r.confirmed),
            "detail": r.detail or {},
        } for r in rows]
    return {"items": items, "total": len(items), "since": service.iso_z(since_dt), "flag": flag}


def latest_probe_run(session: Session, source_id: str) -> ProbeRun | None:
    return session.execute(
        select(ProbeRun).where(ProbeRun.source_id == source_id)
        .order_by(ProbeRun.tested_at.desc(), ProbeRun.id.desc())).scalars().first()
