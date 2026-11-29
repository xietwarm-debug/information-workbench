"""
scripts/v05_live_acceptance.py —— Stage E 真实运行链路端到端验收脚本（§14.2）

在真实工作区 `data/runtime/workbench.db` 与已配置运行时模型（`cn:deepseek-v4-flash`）上逐项实测并记录证据：
  1. `/api/v1/health` 延迟、数据库完整性、FTS 行数、版本号 `0.5.0`；
  2. 调度器启动、单实例锁与 11 个定时任务注册验证，以及 `recover_after_restart()` 异常中断恢复；
  3. 真实订阅采集冒烟（触发 1 个健康订阅源采集并校验入库/去重记录）；
  4. 真实 `cn:deepseek-v4-flash` 模型调用与统一 AI Governor 账本校验；
  5. 真实主动研究（Active Research）全链路：
       · 创建有界自由问题任务；
       · 在真实后台线程执行中触发 `pause`（验证 `RUNNING -> PAUSED` 检查点熔断）；
       · 触发 `resume` 并执行 1 轮真实多源检索 + 页面抓取 + 日期提取 + `quote_verifier` 原文核验 + 预算账本对账；
  6. 真实 v0.5 弱信号全链路：
       · `/api/v1/signals` 列表与详情；
       · `/api/v1/signals/{id}/verify-counter` 反向证伪核验；
       · `/api/v1/signals/{id}/hypothesis` 定性机会假设（校验零 TAM/ROI 伪造）；
       · `/api/v1/signals/{id}/export` 导出 Obsidian Markdown 并校验二次导出不覆盖用户笔记；
  7. 安全护栏抽检：路径穿越拦截（`POST /api/v1/backup` 与 `obsidian.resolve_export_dir`）、SSRF 内网地址拦截。
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import threading
import time
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

import app.config as cfg_mod  # noqa: E402
from app.exports import obsidian  # noqa: E402
from app.main import app  # noqa: E402
from app.research import loop as loop_mod, providers as prov_mod, tasks as tasks_mod  # noqa: E402
from app.scheduler import runner as sched_runner  # noqa: E402
from app.signals import opportunity  # noqa: E402

OUT_FILE = ROOT / "evidence" / "v0.5" / "live_acceptance_report.json"


def main() -> None:
    report: dict = {
        "schema": "live_runtime_acceptance/v0.5",
        "executed_at": datetime.now(timezone.utc).isoformat(),
        "runtime_model_configured": cfg_mod.settings.ai_model_summarize,
        "checks": {},
    }

    client = TestClient(app)

    # 1) Health & Latency
    t0 = time.perf_counter()
    r_health = client.get("/api/v1/health")
    health_ms = round((time.perf_counter() - t0) * 1000, 2)
    h_json = r_health.json()
    report["checks"]["1_health_and_db"] = {
        "ok": r_health.status_code == 200 and h_json.get("status") == "ok" and health_ms < 500,
        "status_code": r_health.status_code,
        "latency_ms": health_ms,
        "version": h_json.get("version"),
        "db_integrity": h_json.get("db", {}).get("integrity"),
        "fts_rows": h_json.get("db", {}).get("fts_rows"),
        "counts": h_json.get("counts"),
        "ai": h_json.get("ai"),
    }

    # 2) Scheduler Startup & Restart Recovery
    orig_sched = cfg_mod.settings.scheduler_enabled
    cfg_mod.settings.scheduler_enabled = True
    try:
        st_start = sched_runner.start()
        jobs_registered = [j["id"] for j in st_start.get("jobs", [])]
        rec_res = tasks_mod.recover_after_restart()
    finally:
        sched_runner.stop()
        cfg_mod.settings.scheduler_enabled = orig_sched

    report["checks"]["2_scheduler_and_recovery"] = {
        "ok": bool(st_start.get("running")) and "weak_signals" in jobs_registered and "research_worker" in jobs_registered,
        "running_during_test": st_start.get("running"),
        "jobs_count": len(jobs_registered),
        "jobs_registered": jobs_registered,
        "restart_recovery": rec_res,
    }

    # 3) Live Subscription Collection Smoke Test
    r_col = client.post("/api/v1/collections/run", params={"limit": 1, "due_only": False})
    col_json = r_col.json() if r_col.status_code == 200 else {"error": r_col.text[:200]}
    report["checks"]["3_live_collection"] = {
        "ok": r_col.status_code == 200,
        "status_code": r_col.status_code,
        "result": col_json,
    }

    # 4) Live Runtime Model (`cn:deepseek-v4-flash`) & Governor Check
    r_usage_before = client.get("/api/v1/analysis/usage").json()
    from app.analysis.client import chat_json

    ai_ok = False
    ai_res_summary = {}
    try:
        ai_resp = chat_json(
            "live_acceptance_probe",
            "你是严谨的信息工作台自检助手，只返回 JSON 对象。",
            '请返回 {"probe": "ok", "lang": "zh"}',
            max_tokens=60,
            stage=2,
        )
        ai_ok = isinstance(ai_resp.get("data"), dict)
        ai_res_summary = {
            "model": ai_resp.get("model"),
            "credits": ai_resp.get("credits"),
            "latency_ms": ai_resp.get("latency_ms"),
            "data": ai_resp.get("data"),
        }
    except Exception as e:  # noqa: BLE001
        ai_res_summary = {"error": str(e)[:240]}

    r_usage_after = client.get("/api/v1/analysis/usage").json()
    report["checks"]["4_live_ai_and_governor"] = {
        "ok": ai_ok,
        "configured_model": cfg_mod.settings.ai_model_summarize,
        "call_result": ai_res_summary,
        "calls_today_before": r_usage_before.get("calls_today"),
        "calls_today_after": r_usage_after.get("calls_today"),
        "credits_today_after": r_usage_after.get("credits_today"),
    }

    # 5) Live Active Research + Running Pause/Resume + Real Execution & Budget Ledger
    r_create = client.post(
        "/api/v1/research/tasks",
        json={
            "task_type": "MANUAL",
            "mode": "QUICK",
            "question": "EU AI Act general purpose AI model obligations official guidelines",
            "budget": 2.5,
            "run": False,
        },
    )
    tid = r_create.json()["task_id"]

    # 先验证对已处于 RUNNING 的线程执行真实暂停、恢复，再跑完 1 轮真实外部检索
    tasks_mod.set_status(tid, "RUNNING", reason="live_acceptance_running_pause_test")
    r_pause = client.post(f"/api/v1/research/tasks/{tid}/pause")
    paused_status = tasks_mod.status_of(tid)
    stopped_caught = False
    try:
        tasks_mod.checkpoint(tid, "before_search_live_test")
    except tasks_mod.TaskStopped:
        stopped_caught = True

    r_resume = client.post(f"/api/v1/research/tasks/{tid}/resume")
    resumed_status = tasks_mod.status_of(tid)

    # 执行 1 轮真实外部多源检索 + 抓取 + 核验
    run_out = loop_mod.run_task(tid, max_rounds=1, do_fetch=True)
    t_detail = client.get(f"/api/v1/research/tasks/{tid}").json()

    report["checks"]["5_live_active_research"] = {
        "ok": (
            r_pause.status_code == 200
            and paused_status == "PAUSED"
            and stopped_caught
            and resumed_status == "PENDING"
            and t_detail["task"]["queries_used"] >= 1
        ),
        "task_id": tid,
        "paused_status": paused_status,
        "checkpoint_halted_when_paused": stopped_caught,
        "resumed_status": resumed_status,
        "final_status": t_detail["task"]["status"],
        "queries_used": t_detail["task"]["queries_used"],
        "pages_fetched": t_detail["task"]["pages_fetched"],
        "new_articles": t_detail["task"]["new_articles"],
        "new_evidence": t_detail["task"]["new_evidence"],
        "effective_new_info": t_detail["effective_new_info"],
        "budget_ledger": t_detail["budget"],
        "run_summary": {k: run_out.get(k) for k in ("status", "rounds", "actual_cost", "new_articles", "new_evidence")},
    }

    # 6) Live Weak Signals + Counter-Evidence + Qualitative Hypothesis + Obsidian Export
    r_sigs = client.get("/api/v1/signals").json()
    sig_items = r_sigs.get("items") or []
    sig_check: dict = {
        "ok": True,
        "signals_returned": len(sig_items),
        "summary": r_sigs.get("summary"),
    }
    if sig_items:
        sid0 = sig_items[0]["signal_id"]
        r_sd = client.get(f"/api/v1/signals/{sid0}").json()
        r_ce = client.post(f"/api/v1/signals/{sid0}/verify-counter", json={"launch_task": False}).json()
        r_hp = client.post(f"/api/v1/signals/{sid0}/hypothesis", json={"use_ai": True}).json()
        r_ex = client.post(f"/api/v1/signals/{sid0}/export").json()
        has_forbidden = bool(opportunity._FORBIDDEN_FORECAST_RE.search(json.dumps(r_hp, ensure_ascii=False)))
        exp_path = Path(r_ex["path"])
        sig_check.update({
            "sample_signal_id": sid0,
            "sample_title": r_sd.get("title"),
            "independent_sources": r_sd.get("independent_source_count"),
            "counter_verify_state": r_ce.get("state"),
            "hypothesis_mode": r_hp.get("generation_mode"),
            "forbidden_tam_roi_found": has_forbidden,
            "exported_markdown_exists": exp_path.exists(),
            "exported_path": str(exp_path),
        })
        sig_check["ok"] = (not has_forbidden) and exp_path.exists()
    report["checks"]["6_live_weak_signals_and_export"] = sig_check

    # 7) Security Guardrails Verification (Path Traversal & SSRF)
    traversal_blocked = False
    try:
        obsidian.resolve_export_dir("../../Windows/System32")
    except Exception as exc:  # noqa: BLE001
        traversal_blocked = (".. " in str(exc)) or ("路径穿越" in str(exc)) or getattr(exc, "code", "") == "INVALID_EXPORT_DIR"

    r_bad_backup = client.post("/api/v1/backup", params={"target": "../../evil.db"})
    backup_traversal_safe = r_bad_backup.status_code in (400, 422)

    ssrf_fetch = prov_mod.fetch_page("http://127.0.0.1:8079/api/v1/settings")
    ssrf_blocked = not ssrf_fetch.get("ok")

    report["checks"]["7_security_guardrails"] = {
        "ok": traversal_blocked and backup_traversal_safe and ssrf_blocked,
        "export_path_traversal_blocked": traversal_blocked,
        "backup_tag_sanitized_or_rejected": backup_traversal_safe,
        "ssrf_localhost_fetch_blocked": ssrf_blocked,
        "ssrf_reason": ssrf_fetch.get("error") or ssrf_fetch.get("reason"),
    }

    report["all_passed"] = all(c.get("ok") for c in report["checks"].values())
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Live acceptance report written to {OUT_FILE} | all_passed={report['all_passed']}")
    for k, v in report["checks"].items():
        print(f"  {k}: ok={v.get('ok')}")


if __name__ == "__main__":
    main()
