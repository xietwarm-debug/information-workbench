# -*- coding: utf-8 -*-
"""只读：真实库首页 dashboard 各板块实际条数"""
import os, sys
from datetime import datetime
from pathlib import Path
ROOT = Path(r"E:\Work\search\information-workbench")
sys.path.insert(0, str(ROOT / "backend"))
sys.path[:] = [p for p in sys.path if "_work" not in p]
os.environ["IW_SCHEDULER"] = "false"

from app.events import brief as ev_brief
from app.events import service as ev_service

day = datetime.now().strftime("%Y-%m-%d")
print("day =", day)
sec = ev_brief.collect_sections(day, window_hours=24)
for k in ("new_events", "updates", "domains", "personal", "unconfirmed", "watch_next"):
    v = sec[k]
    print("  %-12s %d 条" % (k, len(v)))
st = ev_service.stats()
print("\nstats():")
for k, v in st.items():
    print("   %-26s %s" % (k, v))
