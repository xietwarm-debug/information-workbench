# -*- coding: utf-8 -*-
"""验证：PLAN/单一来源主张是否被放进『已确认事实』；parse_occurred 的精度枚举"""
import os, sys, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
TMP = Path(tempfile.mkdtemp(prefix="iw_rev_fact_"))
os.environ["IW_DB_PATH"] = str(TMP / "t.db")
os.environ["IW_DATA_DIR"] = str(TMP)
os.environ["IW_SCHEDULER"] = "false"
os.environ["IW_AI_ENABLED"] = "false"
sys.path.insert(0, str(ROOT / "backend"))
sys.path[:] = [p for p in sys.path if "_work" not in p]

from app.internal.schema import create_all, ensure_defaults
create_all(); ensure_defaults()

from app.db import session_scope
from app.event_models import EventClaim
from app.events import cluster as ev_cluster
from app.events import core as ev_core
from app.events import dossier as ev_dossier
from app.models import Article, Channel, Endpoint, Publisher

PUB = "Pv92000001"; CH = "Cv92000001"; EP = "Ev92000001"

def mk(slug, title):
    with session_scope() as s:
        if not s.get(Publisher, PUB):
            s.add(Publisher(pub_id=PUB, name="事实测试机构", type="企业", country="美国",
                            region="北美", homepage="https://f.test", domain="信息技术与人工智能",
                            tier_top="L1", score=80.0))
            s.add(Channel(ch_id=CH, pub_id=PUB, pub_name="事实测试机构", channel_name="Blog",
                          content_type="技术博客", tier="L1", tier_reason="t", domain="信息技术与人工智能"))
            s.add(Endpoint(ep_id=EP, ch_id=CH, pub_id=PUB, pub_name="事实测试机构",
                           channel_name="Blog", kind="rss", url="https://f.test/f",
                           status="VERIFIED_ACTIVE", status_reason="t", tier="L1",
                           domain="信息技术与人工智能"))
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        a = Article(pub_id=PUB, ch_id=CH, ep_id=EP,
                    original_url="https://f.test/%s" % slug, canonical_url="https://f.test/%s" % slug,
                    original_title=title, title_zh=title, summary_zh="摘要",
                    clean_content="正文。" * 200, content_hash="h-" + slug,
                    source_tier="L1", primary_domain="信息技术与人工智能", content_kind="TECH_RELEASE",
                    value_tier="A", global_importance=60.0, domain_importance=40.0,
                    completeness=70.0, rule_confidence=0.7, original_language="en",
                    lang_method="stopwords", lang_confidence=0.9,
                    published_at=now - timedelta(hours=5), collected_at=now, discovered_at=now,
                    extraction_status="ok", processing_status="NEW", time_state="NEW",
                    domain_method="content", ai_level=0)
        s.add(a); s.flush()
        return a.article_id

aid = mk("f1", "某公司宣布下一代芯片路线图")
eid = ev_cluster.create_event(ev_cluster.seed_from_article(aid), confidence=0.8)
with session_scope() as s:
    s.add(EventClaim(event_id=eid, claim_text="公司承诺 2028 年量产 2nm 芯片",
                     claim_kind="PLAN", claimant="某公司", status="SOURCE_CLAIM",
                     support_article_ids=[aid], independent_support_count=1))
    s.add(EventClaim(event_id=eid, claim_text="据称性能提升 40%（仅一家小站说法）",
                     claim_kind="OPINION", claimant="某小站", status="SOURCE_CLAIM",
                     support_article_ids=[aid], independent_support_count=1))
    s.commit()
d = ev_dossier.build_dossier(eid)
print("== build_dossier()['facts']（文档称『已确认事实』只放 DIRECTLY_SUPPORTED/CORROBORATED）==")
for f in d["facts"]:
    print("   kind=%-8s status=%-14s text=%s" % (f["kind"], f["status"], f["text"]))
print("   → facts 条数:", len(d["facts"]), " 其中 PLAN/OPINION 条数:",
      sum(1 for f in d["facts"] if f["kind"] in ("PLAN", "OPINION")))
print("   → 同时出现在 watch_next/potential 里:",
      len(d["watch_next"]), "条 watch_next /", len(d["impact"]["potential"]), "条潜在影响")

print("\n== parse_occurred 能产出的精度取值 ==")
cases = ["2026年3月14日", "2026-03-14", "14 March 2026", "2026年3月",
         "2026年3月14日至3月16日", "2026年3月14日 14:30", "计划在 2027 年 6 月推出"]
vals = set()
for c in cases:
    a, b, p = ev_core.parse_occurred(c)
    vals.add(p)
    print("   %-26s -> %s / %s / %s" % (c, a, b, p))
print("   实际出现过的精度:", sorted(vals), " 文档枚举含 EXACT/RANGE →",
      ("EXACT" in vals), ("RANGE" in vals))
