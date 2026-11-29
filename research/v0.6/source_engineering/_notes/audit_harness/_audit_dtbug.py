"""Minimal repro: service.health_payload() crashes when backoff_until is set (naive) and
`now` defaults to the aware models.utcnow()."""
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, ".")
TMP = tempfile.mkdtemp(prefix="iw_audit8_")
os.environ["IW_DB_PATH"] = os.path.join(TMP, "a.db")
os.environ["IW_DATA_DIR"] = TMP

from app.internal.schema import create_all, ensure_defaults  # noqa: E402
create_all()
ensure_defaults()
from app.models import utcnow  # noqa: E402
from app.registry import service  # noqa: E402
from app.registry.models import RegistrySource, SourceHealth  # noqa: E402

print("models.utcnow() ->", utcnow(), "tzinfo=", utcnow().tzinfo)
row = RegistrySource(source_id="src_cccccccccccccccc", display_name="t",
                     organization_id="org_cccccccccccccccc", publisher_key="pub_cccccccccccccccc",
                     publisher_name="p", endpoint="https://x.example.com/f",
                     endpoint_kind="rss", endpoint_url_key="x.example.com/f", access_mode="open", status="probed",
                     publisher_role="primary", role="primary",
                     independence_key="org_cccccccccccccccc", soft_deleted=False,
                     enabled=True)
health = SourceHealth(source_id="src_cccccccccccccccc", consecutive_failures=0,
                      breaker_state="closed", backoff_level=0, breaker_level=0,
                      drift_score=0.0, drift_flags=[], baseline_samples=0,
                      backoff_until=datetime.now(timezone.utc).replace(tzinfo=None)
                      + timedelta(minutes=10))
print("naive backoff_until ->", health.backoff_until)
try:
    out = service.health_payload(row, health)          # exactly what source_card does
    print("health_payload OK:", out["state"])
except TypeError as exc:
    print("health_payload RAISES TypeError:", exc)

# what the scheduler path does (passes an explicit naive now) - works fine
print("with explicit naive now:", service.health_payload(row, health, now=utcnow().replace(tzinfo=None))["state"])

# and what a *round-tripped* value looks like
from app.db import session_scope  # noqa: E402
with session_scope() as s:
    s.add(row)
    s.add(health)
with session_scope() as s:
    h2 = s.get(SourceHealth, "src_cccccccccccccccc")
    print("after DB round-trip:", h2.backoff_until, "tzinfo=", h2.backoff_until.tzinfo)
    r2 = s.get(RegistrySource, "src_cccccccccccccccc")
    try:
        print("source_card ->", service.source_card(r2, health=h2)["health"]["state"])
    except TypeError as exc:
        print("source_card RAISES TypeError:", exc)
    try:
        print("snapshot ->", service.snapshot(s, [r2])[0]["health"]["state"])
    except TypeError as exc:
        print("snapshot RAISES TypeError:", exc)
    try:
        print("detail_payload ->", service.detail_payload(s, r2)["source"]["health"]["state"])
    except TypeError as exc:
        print("detail_payload RAISES TypeError:", exc)
    try:
        rec = service.export_record(r2)
        print("export_record ->", rec.get("health", {}) if isinstance(rec, dict) else "?")
    except TypeError as exc:
        print("export_record RAISES TypeError:", exc)
