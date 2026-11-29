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
import logging
import os
import threading
from datetime import datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from ..config import settings

# v0.6：补上模块级 logger。此前 `_job_research_worker` 等四个异常分支调用 `log.exception`
# 而本模块从未定义 `log`，一旦走到就抛 NameError 把异常路径变成二次故障（A3 §0-6）。
# 加日志器不改变任何 job 的行为与间隔。
log = logging.getLogger("iw.scheduler")

LOCK_FILE = settings.data_dir / "scheduler.lock"
_scheduler: BackgroundScheduler | None = None
_owner_pid: int | None = None
_state = {"running": False, "paused": False, "last_run": None, "last_result": None,
          "owner": None, "jobs": []}
_mutex = threading.Lock()


def _pid_alive(pid: int) -> bool:
    """判断进程是否存活。

    Windows 上 `os.kill(pid, 0)` 对"非本会话/无权限"的 PID 会抛
    OSError(WinError 87 参数错误)，被当成"不存在"→ 单实例锁失效（实测：
    两个进程同时启动调度器，日志各打印 10 条 Added job）。
    因此 Windows 走 OpenProcess + GetExitCodeProcess。
    """
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not h:
                return False
            try:
                code = wintypes.DWORD()
                if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                    return False
                return code.value == STILL_ACTIVE
            finally:
                k32.CloseHandle(h)
        os.kill(int(pid), 0)
        return True
    except Exception:  # noqa: BLE001
        # 权限不足时保守认为"存活"，避免两个调度器同时跑
        return bool(pid)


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




def _job_event_cluster() -> None:
    """v0.4 4.1：把事件识别/匹配真正接入调度（增量、幂等、预算内）"""
    if _state["paused"]:
        return
    try:
        from ..analysis import governor
        from ..analysis.client import usage_snapshot
        from ..analysis.pipeline import queue_status
        from ..events import cluster as ev_cluster
        from ..services.settings_service import ai_runtime_config

        cfg = ai_runtime_config()
        st = governor.state_dict()
        if st.get("paused"):
            _state["last_result"] = dict(_state["last_result"] or {},
                                         event={"ok": True, "skipped": "AI_BREAKER_OPEN"})
            return
        u = usage_snapshot() or {}
        left = float(u.get("remaining_credits") or 0)
        if left < 1.0:
            _state["last_result"] = dict(_state["last_result"] or {},
                                         event={"ok": True, "skipped": "BUDGET_LOW"})
            return
        batch = int(cfg.get("event_cluster_batch", 8))
        qs = queue_status(include_history=False)
        # 积压越多越可以多做一些，但受配置上限约束
        if qs.get("l2_queue", 0) > 300:
            batch = int(batch * 0.5)      # 文章分析积压时让路（防饥饿）
        r = ev_cluster.cluster_batch(limit=max(1, batch), use_ai=True)
        _state["last_result"] = dict(_state["last_result"] or {}, event=r)
    except Exception as e:  # noqa: BLE001
        _state["last_result"] = dict(_state["last_result"] or {},
                                     event={"ok": False, "error": str(e)[:200]})


def _job_event_facts() -> None:
    """v0.4 4.2：事实提取自动化（只做高价值事件，带预算）"""
    if _state["paused"]:
        return
    try:
        from ..events import facts_job
        from ..services.settings_service import ai_runtime_config

        cfg = ai_runtime_config()
        r = facts_job.run_batch(limit=int(cfg.get("event_facts_batch", 4)),
                                budget_credits=float(cfg.get("event_facts_budget", 3.0)),
                                min_importance=25.0)
        _state["last_result"] = dict(_state["last_result"] or {}, facts=r)
    except Exception as e:  # noqa: BLE001
        _state["last_result"] = dict(_state["last_result"] or {},
                                     facts={"ok": False, "error": str(e)[:200]})


def _job_fts_sync() -> None:
    """v0.4 4.3：FTS 增量同步（中文标题/摘要写回后补索引）"""
    try:
        from ..search import fts_service
        r = fts_service.sync_pending(limit=800)
        _state["last_result"] = dict(_state["last_result"] or {}, fts=r)
    except Exception as e:  # noqa: BLE001
        _state["last_result"] = dict(_state["last_result"] or {},
                                     fts={"ok": False, "error": str(e)[:200]})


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



# ============================================================ v0.4.1 新增 job
def _job_research_worker() -> None:
    """主动研究任务消费者：由调度器自动消费 QUEUED 任务（不依赖专项脚本）"""
    if _state["paused"]:
        return
    from ..research import tasks as research_tasks

    try:
        r = research_tasks.consume_queue(max_tasks=_cfg_int("research_batch", 2))
        _state["last_result"] = dict(_state["last_result"] or {}, research=r)
    except Exception as e:  # noqa: BLE001
        log.exception("research_worker failed")
        _state["last_result"] = dict(_state["last_result"] or {},
                                     research={"ok": False, "error": str(e)[:300]})


def _job_watched_search() -> None:
    """关注事件/主题的定期主动搜索：只为"到期"的关注对象建任务，不重复建"""
    if _state["paused"]:
        return
    from ..research import tasks as research_tasks

    try:
        r = research_tasks.schedule_watched(days=_cfg_int("watch_days", 1),
                                            limit=_cfg_int("watch_batch", 2))
        _state["last_result"] = dict(_state["last_result"] or {}, watched=r)
    except Exception as e:  # noqa: BLE001
        log.exception("watched_search failed")
        _state["last_result"] = dict(_state["last_result"] or {},
                                     watched={"ok": False, "error": str(e)[:300]})


def _job_source_verify() -> None:
    """候选信源验证：定期验证 DISCOVERED 候选，发现真实采集入口"""
    if _state["paused"]:
        return
    try:
        from ..research import sources as src_mod

        r = src_mod.verify_pending(limit=_cfg_int("verify_batch", 3))
        _state["last_result"] = dict(_state["last_result"] or {}, verify=r)
    except Exception as e:  # noqa: BLE001
        log.exception("source_verify failed")
        _state["last_result"] = dict(_state["last_result"] or {},
                                     verify={"ok": False, "error": str(e)[:300]})


def _job_weak_signals() -> None:
    """v0.5 去偏置弱信号扫描与本地反例核查（零额外 LLM 成本，幂等更新）"""
    if _state["paused"]:
        return
    try:
        from ..signals import service as sig_service

        r = sig_service.scan_and_persist(discovery_mode="LIVE", verify_counter=True, limit=20)
        _state["last_result"] = dict(
            _state["last_result"] or {},
            signals={"ok": True, "detected": r.get("detected", 0), "abstained": r.get("abstained", False)},
        )
    except Exception as e:  # noqa: BLE001
        log.exception("weak_signals scan failed")
        _state["last_result"] = dict(
            _state["last_result"] or {},
            signals={"ok": False, "error": str(e)[:200]},
        )


def _cfg_int(key: str, default: int) -> int:
    """运行时整型配置（DB 覆盖 > 环境变量 > 默认值）"""
    try:
        from ..services.settings_service import ai_runtime_config
        return max(1, int(ai_runtime_config().get(key, default)))
    except Exception:  # noqa: BLE001
        return default


# ============================================================ v0.6：注册中心采集 job
def _job_registry_collect() -> None:
    """
    v0.6 调度器 v2：`registry_sources.next_run_at` 优先级认领 → 并发受限采集 → 退避/熔断/漂移。

    与 `_job_collect` 并存而不是替换它：v0.5 的 `Subscription` 采集链路（`collection_jobs`
    契约、前端面板）必须保持可用，注册中心是**在它之上**的治理层（architecture §1.2）。
    真正的逻辑在 `scheduler/registry_runner.py`，这里只做"暂停开关 + 结果上报"。
    """
    if _state["paused"]:
        return
    from . import registry_runner
    result = registry_runner.job()
    _state["last_result"] = dict(_state["last_result"] or {},
                                 registry={k: v for k, v in result.items()
                                           if k in ("claimed", "ran", "ok", "failed",
                                                    "deadline_hit", "budget_limited",
                                                    "reclaimed_stale", "reason", "error",
                                                    "skipped")})
    if result.get("ran"):
        _state["last_run"] = datetime.now(timezone.utc).isoformat()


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
        plan = [
            # id, 函数, 触发器, 说明
            ("collect_due", _job_collect, IntervalTrigger(minutes=every), "信息采集"),
            ("ai_batch", _job_ai, IntervalTrigger(minutes=_ai_interval()),
             "L2/L3 文章分析"),
            ("event_cluster", _job_event_cluster,
             IntervalTrigger(minutes=_cfg_int("event_interval_minutes", 20)),
             "事件识别+候选召回+聚类"),
            ("event_facts", _job_event_facts,
             IntervalTrigger(minutes=_cfg_int("facts_interval_minutes", 30)),
             "事实提取+增量更新"),
            ("research_worker", _job_research_worker,
             IntervalTrigger(minutes=_cfg_int("research_interval_minutes", 10)),
             "主动搜索任务消费"),
            ("watched_search", _job_watched_search,
             IntervalTrigger(minutes=_cfg_int("watch_interval_minutes", 180)),
             "关注事件/主题定期搜索"),
            ("source_verify", _job_source_verify,
             IntervalTrigger(minutes=_cfg_int("verify_interval_minutes", 120)),
             "候选信源验证"),
            ("weak_signals", _job_weak_signals,
             IntervalTrigger(minutes=_cfg_int("signals_interval_minutes", 180)),
             "v0.5 弱信号扫描与反例核查"),
            ("fts_sync", _job_fts_sync,
             IntervalTrigger(minutes=_cfg_int("fts_sync_interval_minutes", 60)),
             "全文索引同步"),
            ("topic_match", _job_topics, IntervalTrigger(minutes=60), "主题匹配"),
            ("daily_brief", _job_brief, CronTrigger(hour=8, minute=10), "每日简报"),
            # ---- v0.6 追加（只新增，既有 job 的 id / 触发器 / 间隔一字未动）
            ("registry_collect", _job_registry_collect,
             IntervalTrigger(minutes=max(1, int(getattr(settings, "registry_tick_minutes", 5)))),
             "v0.6 信源注册中心采集（next_run_at 优先级认领）"),
        ]
        for jid, fn, trig, desc in plan:
            sch.add_job(fn, trig, id=jid, replace_existing=True, max_instances=1,
                        coalesce=True, misfire_grace_time=300, name=desc)
        sch.start()
        _scheduler = sch
        _state["running"] = True
        _state["paused"] = False
        _state["jobs"] = [{"id": j.id, "name": j.name,
                           "next_run": str(j.next_run_time),
                           "trigger": str(j.trigger)}
                          for j in sch.get_jobs()]
        _state["owner"] = {"pid": os.getpid(), "port": settings.port}
        # v0.6：把审计发现的"从未被调用"的 recover_after_restart() 接上。
        # 安全理由：此时本进程已持有单实例调度器锁（acquire_lock 成功），是**唯一**的调度者；
        # 该函数只做两件幂等的事（释放陈旧认领、把残留 RUNNING 研究任务转 RETRY_WAIT/FAILED），
        # 不删除任何业务数据，失败也只记录不抛出，绝不会让调度器起不来。
        try:
            from ..research import tasks as research_tasks
            if hasattr(research_tasks, "recover_after_restart"):
                _state["recovered_after_restart"] = research_tasks.recover_after_restart()
        except Exception as exc:  # noqa: BLE001 —— 恢复失败不影响调度器启动
            log.exception("recover_after_restart failed")
            _state["recovered_after_restart"] = {"error": "%s: %s"
                                                 % (type(exc).__name__, str(exc)[:200])}
        try:
            from .registry_runner import recover_after_restart as recover_registry
            _state["registry_recovery"] = {
                "stale_claims_reclaimed": recover_registry().get("stale_claims_reclaimed")}
        except Exception as exc:  # noqa: BLE001
            log.exception("registry recover_after_restart failed")
            _state["registry_recovery"] = {"error": str(exc)[:200]}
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
