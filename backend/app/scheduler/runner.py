"""
runner.py —— 调度器（APScheduler）

为什么需要单实例锁（任务书 §6）：
  如果同时跑 uvicorn --reload、CLI 和 Docker 里的进程，每个进程都启动调度器，
  同一个入口就会被并发采集多次。这里用「锁文件 + PID 存活检查」保证同一数据目录下
  只有一个调度器在跑；拿不到锁的进程只提供 API，不调度。

任务：
  collect_due   每 5 分钟：采集到期订阅（可配置）
  topic_match   每 60 分钟：跑一次主题匹配
  daily_brief   每天 08:10（本地时区）：生成当日简报
  ai_batch      每 15 分钟：若有模型配置，则批量分析少量待处理条目
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from ..config import settings

LOCK_FILE = settings.data_dir / "scheduler.lock"
_scheduler: BackgroundScheduler | None = None
_owner_pid: int | None = None
_state = {"running": False, "paused": False, "last_run": None, "last_result": None,
          "owner": None, "jobs": []}
_mutex = threading.Lock()


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def acquire_lock() -> bool:
    global _owner_pid
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        if LOCK_FILE.exists():
            data = json.loads(LOCK_FILE.read_text(encoding="utf-8") or "{}")
            pid = int(data.get("pid") or 0)
            if pid and pid != os.getpid() and _pid_alive(pid):
                _state["owner"] = data
                return False
        LOCK_FILE.write_text(json.dumps({"pid": os.getpid(),
                                         "started_at": datetime.now(timezone.utc).isoformat(),
                                         "port": settings.port}), encoding="utf-8")
        _owner_pid = os.getpid()
        return True
    except (OSError, ValueError, json.JSONDecodeError):
        return False


def release_lock() -> None:
    try:
        if _owner_pid == os.getpid() and LOCK_FILE.exists():
            LOCK_FILE.unlink()
    except OSError:
        pass


def _job_collect() -> None:
    from ..services import collector_runner
    if _state["paused"]:
        return
    due = collector_runner.due_subscriptions()
    if not due:
        _state["last_result"] = {"collect": "no_due", "at": datetime.now(timezone.utc).isoformat()}
        return
    limit = 12
    res = collector_runner.run_many(due[:limit], trigger="scheduler")
    _state["last_run"] = datetime.now(timezone.utc).isoformat()
    _state["last_result"] = {"collect": {"due": len(due), "ran": len(res),
                                         "ok": sum(1 for r in res if r.get("ok")),
                                         "new": sum(r.get("new", 0) for r in res)}}


def _job_topics() -> None:
    if _state["paused"]:
        return
    from ..services.topics_service import run_topic_matching
    try:
        r = run_topic_matching(days=7)
        _state["last_result"] = dict(_state["last_result"] or {}, topics=r)
    except Exception as e:  # noqa: BLE001
        _state["last_result"] = dict(_state["last_result"] or {},
                                     topics_error=str(e)[:200])


def _ai_interval() -> int:
    """分析调度间隔（分钟）—— 用户可配置（任务书 4.1）"""
    try:
        from ..services.settings_service import ai_runtime_config
        return max(2, int(ai_runtime_config().get("schedule_minutes", 10)))
    except Exception:  # noqa: BLE001
        return 10


def _job_ai() -> None:
    if _state["paused"]:
        return
    from ..analysis.client import usage_snapshot
    from ..analysis.pipeline import auto_run
    from ..analysis import governor
    if not usage_snapshot()["configured"]:
        return
    try:
        # v0.3：批次大小与并发由"积压 / 健康度 / 预算余量"动态决定（任务书 4.1）
        from ..analysis import pipeline as _pl
        status = _pl.queue_status(include_history=False)
        u = usage_snapshot() or {}
        plan = governor.adaptive_plan(
            l2_queue=status.get("l2_queue", 0), l3_queue=status.get("l3_queue", 0),
            credits_left=float(u.get("remaining_credits") or 1e9))
        _state["last_plan"] = plan
        if plan.get("health") == "PAUSED":
            _state["last_result"] = dict(_state["last_result"] or {},
                                         ai={"ok": True, "skipped": "AI_BREAKER_OPEN",
                                             "plan": plan})
            return
        r = auto_run(limit_l2=plan["l2"], limit_l3=plan["l3"])
        _state["last_result"] = dict(_state["last_result"] or {}, ai=r)
    except Exception as e:  # noqa: BLE001
        _state["last_result"] = dict(_state["last_result"] or {}, ai_error=str(e)[:200])


def _job_brief() -> None:
    if _state["paused"]:
        return
    from ..analysis.brief import build_brief
    try:
        b = build_brief()
        _state["last_result"] = dict(_state["last_result"] or {},
                                     brief={"date": b["brief_date"],
                                            "top": len(b["top_changes"])})
    except Exception as e:  # noqa: BLE001
        _state["last_result"] = dict(_state["last_result"] or {}, brief_error=str(e)[:200])


def start(interval_minutes: int | None = None) -> dict:
    global _scheduler
    with _mutex:
        if _scheduler is not None and _scheduler.running:
            return get_state()
        if not settings.scheduler_enabled:
            _state.update({"running": False, "reason": "IW_SCHEDULER=false"})
            return get_state()
        if not acquire_lock():
            _state.update({"running": False,
                           "reason": "另一个进程已持有调度器锁（%s）" % _state.get("owner")})
            return get_state()
        sch = BackgroundScheduler(timezone="Asia/Shanghai", job_defaults={
            "coalesce": True, "max_instances": 1, "misfire_grace_time": 120})
        every = int(interval_minutes or 5)
        sch.add_job(_job_collect, IntervalTrigger(minutes=every), id="collect_due",
                    replace_existing=True)
        sch.add_job(_job_topics, IntervalTrigger(minutes=60), id="topic_match",
                    replace_existing=True)
        sch.add_job(_job_ai, IntervalTrigger(minutes=_ai_interval()), id="ai_batch",
                    replace_existing=True)
        sch.add_job(_job_brief, CronTrigger(hour=8, minute=10), id="daily_brief",
                    replace_existing=True)
        sch.start()
        _scheduler = sch
        _state["running"] = True
        _state["paused"] = False
        _state["jobs"] = [{"id": j.id, "next_run": str(j.next_run_time)}
                          for j in sch.get_jobs()]
        _state["owner"] = {"pid": os.getpid(), "port": settings.port}
        return get_state()


def stop() -> dict:
    global _scheduler
    with _mutex:
        if _scheduler is not None:
            try:
                _scheduler.shutdown(wait=False)
            except Exception:  # noqa: BLE001
                pass
            _scheduler = None
        release_lock()
        _state.update({"running": False, "jobs": []})
        return get_state()


def pause() -> dict:
    _state["paused"] = True
    return get_state()


def resume() -> dict:
    _state["paused"] = False
    return get_state()


def get_state() -> dict:
    st = dict(_state)
    if _scheduler is not None and _scheduler.running:
        st["jobs"] = [{"id": j.id, "next_run": str(j.next_run_time)}
                      for j in _scheduler.get_jobs()]
        st["running"] = True
    return st
