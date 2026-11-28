# -*- coding: utf-8 -*-
"""构造性验证：CORROBORATED 是否真的要求『不同发布机构』+ claim status 白名单"""
import os, sys, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
TMP = Path(tempfile.mkdtemp(prefix="iw_rev_claim_"))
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
from app.events import dossier as ev_dossier
from app.events import judge as judge_mod
from app.models import Article, Channel, Endpoint, Publisher

PUB = "Pv91000001"; CH = "Cv91000001"; EP = "Ev91000001"

def mk(slug, title, days_ago=1):
    with session_scope() as s:
        if not s.get(Publisher, PUB):
            s.add(Publisher(pub_id=PUB, name="同一家发布机构", type="政府部门", country="美国",
                            region="北美", homepage="https://c.test", domain="政治、政策与法律",
                            tier_top="L1", score=80.0))
            s.add(Channel(ch_id=CH, pub_id=PUB, pub_name="同一家发布机构", channel_name="News",
                          content_type="政策文件", tier="L1", tier_reason="t", domain="政治、政策与法律"))
            s.add(Endpoint(ep_id=EP, ch_id=CH, pub_id=PUB, pub_name="同一家发布机构",
                           channel_name="News", kind="rss", url="https://c.test/f",
                           status="VERIFIED_ACTIVE", status_reason="t", tier="L1",
                           domain="政治、政策与法律"))
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        a = Article(pub_id=PUB, ch_id=CH, ep_id=EP,
                    original_url="https://c.test/%s" % slug, canonical_url="https://c.test/%s" % slug,
                    original_title=title, title_zh=title, summary_zh="摘要",
                    clean_content="正文。" * 200, content_hash="h-" + slug,
                    source_tier="L1", primary_domain="政治、政策与法律", content_kind="POLICY",
                    value_tier="A", global_importance=60.0, domain_importance=40.0,
                    completeness=70.0, rule_confidence=0.7, original_language="en",
                    lang_method="stopwords", lang_confidence=0.9,
                    published_at=now - timedelta(days=days_ago), collected_at=now,
                    discovered_at=now, extraction_status="ok", processing_status="NEW",
                    time_state="NEW", domain_method="content", ai_level=0)
        s.add(a); s.flush()
        return a.article_id

a1 = mk("c1", "某部门发布重大政策文件")
a2 = mk("c2", "某部门发布重大政策文件补充说明")
eid = ev_cluster.create_event(ev_cluster.seed_from_article(a1), confidence=0.8)
ev_cluster._link_article_ok = True
with session_scope() as s:
    from app.events.cluster import _link_article
    _link_article(s, eid, a2, relation_type="SUPPORTING", confidence=0.8,
                  reason="测试", contribution="CORROBORATION")

# 伪造模型输出：两篇"支持"文章都来自同一发布机构；另一条主张给出非法状态
fake = {"ok": True, "credits": 0.0, "model": "fake", "claims": [
    {"claim_text": "该政策将于 2027 年 1 月 1 日生效", "claim_kind": "DATE",
     "support_article_ids": [a1, a2], "status_hint": "CORROBORATED", "confidence": 0.9},
    {"claim_text": "该政策预计影响 100 万家企业", "claim_kind": "FACT",
     "support_article_ids": [a1], "status_hint": "TOTALLY_BOGUS_STATUS", "confidence": 0.9},
]}
judge_mod.extract_claims = lambda *a, **k: fake

with session_scope() as s:
    print("两篇文章的 pub_id:", [s.get(Article, x).pub_id for x in (a1, a2)])

r = ev_dossier.extract_claims_for_event(eid)
print("extract_claims_for_event ->", r)
with session_scope() as s:
    for c in s.execute(__import__("sqlalchemy").select(EventClaim).where(
            EventClaim.event_id == eid)).scalars().all():
        print("  主张=%r\n    status=%s  independent_support_count=%s  support=%s"
              % (c.claim_text, c.status, c.independent_support_count, c.support_article_ids))
print()
print("结论1：CORROBORATED 是否只按『支持文章数>=2』而不检查发布机构是否不同 →",
      "见上（两篇同 pub_id=%s）" % PUB)
print("结论2：非法状态 TOTALLY_BOGUS_STATUS 是否被原样写入 →",
      "见上（无白名单校验则为 True）")
