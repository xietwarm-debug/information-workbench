from pathlib import Path

p = Path(r"E:\Work\search\information-workbench\research\v0.6.1\stage_g_extra_checks.py")
s = p.read_text(encoding="utf-8")
s = s.replace("from datetime import datetime, timedelta",
              "from datetime import UTC, datetime, timedelta")
s = s.replace("datetime.utcnow()", "datetime.now(UTC).replace(tzinfo=None)")
s = s.replace("for i in range(int(health_service.breaker_threshold()) + 1):",
              "for i in range(int(health_service._cfg().get('breaker_threshold') or 5) + 1):")
p.write_text(s, encoding="utf-8", newline="\n")
print("patched extra checks")
