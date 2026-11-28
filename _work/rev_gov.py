# -*- coding: utf-8 -*-
"""验证 governor.acquire_slot 的并发预留是否真能防越界（TOCTOU 竞态）"""
import os, sys, tempfile, threading, time
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
TMP = Path(tempfile.mkdtemp(prefix="iw_rev_gov_"))
os.environ["IW_DB_PATH"] = str(TMP / "t.db")
os.environ["IW_DATA_DIR"] = str(TMP)
os.environ["IW_SCHEDULER"] = "false"
os.environ["IW_AI_ENABLED"] = "false"
sys.path.insert(0, str(ROOT / "backend"))
sys.path[:] = [p for p in sys.path if "_work" not in p]

from app.internal.schema import create_all, ensure_defaults
create_all(); ensure_defaults()

from app.analysis import client, governor

LIMIT = 1.0
EXPECT = 0.3
client._today_usage_full = lambda: (0, 0.0, 0.0)   # 已花费=0
governor._today_usage_full = lambda: (0, 0.0, 0.0)
governor.ai_runtime_config = lambda: {"daily_credit_limit": LIMIT,
                                      "breaker_threshold": 6,
                                      "breaker_cooldown_minutes": 15}
# 让 acquire_slot 内部的延迟导入拿到被替换后的函数
import app.analysis.client as cl
cl._today_usage_full = lambda: (0, 0.0, 0.0)
governor.__dict__  # noqa

sys.setswitchinterval(1e-6)

results = []
lock = threading.Lock()

def worker(i):
    ok, why = governor.acquire_slot(expected_credits=EXPECT)
    with lock:
        results.append((i, ok, why))

for trial in range(5):
    # 重置预留
    with governor._reserve_lock:
        governor._reserved_credits = 0.0
    results.clear()
    threads = [threading.Thread(target=worker, args=(i,)) for i in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ok_n = sum(1 for r in results if r[1])
    reserved = governor.reserved_credits()
    print("第 %d 轮：上限=%.1f 单次预估=%.1f → 批准 %d 次，累计在途预留=%.2f，应为 %d 次 / %.1f"
          % (trial + 1, LIMIT, EXPECT, ok_n, reserved, int(LIMIT // EXPECT), LIMIT))
    print("       越界：", reserved > LIMIT + 1e-9)
