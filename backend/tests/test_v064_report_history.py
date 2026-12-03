import json

import pytest

from app.analysis.brief import build_brief
from app.db import raw_connect
from app.events.brief import build_event_brief


@pytest.mark.parametrize("rebuild,day", [(build_brief, "2010-02-16"), (build_event_brief, "2010-02-17")])
def test_rebuilt_brief_archives_legacy_version(db, rebuild, day):
    build_brief(day=day, ai=False)
    con = raw_connect()
    try:
        con.execute("UPDATE daily_briefs SET narrative_zh=?, taxonomy_version='pre-v0.6.4', "
                    "review_status='NEEDS_REVIEW', review_note='旧口径', "
                    "generated_at='2010-02-18 00:00:00.000000' WHERE brief_date=?",
                    ("原始简报全文", day))
        con.commit()
        old = dict(con.execute("SELECT * FROM daily_briefs WHERE brief_date=?", (day,)).fetchone())
        rebuild(day=day, ai=False)
        entry = con.execute("SELECT before_json FROM v064_migration_audit WHERE entity_type='daily_briefs' "
                            "AND phase='archive' AND entity_id=? ORDER BY id DESC LIMIT 1",
                            (str(old["id"]),)).fetchone()
        assert json.loads(entry["before_json"]) == old
        current = con.execute("SELECT taxonomy_version,review_status,review_note FROM daily_briefs "
                              "WHERE brief_date=?", (day,)).fetchone()
        assert tuple(current) == ("v0.6.4", "AUTO", None)
        generated_at = con.execute("SELECT generated_at FROM daily_briefs WHERE brief_date=?", (day,)).fetchone()[0]
        assert generated_at > old["generated_at"]
    finally:
        con.close()
