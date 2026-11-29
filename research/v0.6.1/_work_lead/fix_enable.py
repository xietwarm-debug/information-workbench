import re
from pathlib import Path

p = Path(r"E:\Work\search\information-workbench\research\v0.6.1\enable_batch.py")
s = p.read_text(encoding="utf-8")

s = s.replace('from app.registry.models import RegistrySource, SourceStatusEvent',
              'from app.registry.models import RegistrySource')

s = s.replace("""            probe = s.execute(
                select(RegistrySource).where(RegistrySource.source_id == sid)).scalar_one()
""", "")

s = s.replace("""            last = s.execute(
                select(SourceStatusEvent).where(SourceStatusEvent.source_id == sid)
                .order_by(SourceStatusEvent.event_id.desc()).limit(1)).scalar_one_or_none()
""", "")

s = s.replace('rsvc.transition(s, sid, "active"', 'rsvc.transition(s, row, "active"')
s = s.replace("rsvc.transition(s, sid, 'active'", "rsvc.transition(s, row, 'active'")

p.write_text(s, encoding="utf-8", newline="\n")
for i, line in enumerate(s.splitlines(), 1):
    if "transition" in line or "SourceStatusEvent" in line:
        print(i, line.strip())
