# -*- coding: utf-8 -*-
"""构造性验证：锁定事件是否真的不被自动流程覆盖
使用独立临时库，不碰真实运行时库。
"""
import os, sys, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
TMP = Path(tempfile.mkdtemp(prefix="iw_rev_lock_"))
os.environ["IW_DB_PATH"] = str(TMP / "test.db")
os.environ["IW_DATA_DIR"] = str(TMP)
os.environ["IW_SCHEDULER"] = "false"
os.environ["IW_AI_ENABLED"] = "false"
sys.path.insert(0, str(ROOT / "backend"))
# 避免 _work 目录里的 select.py 等脚本影子模块污染 stdlib
sys.path[:] = [p for p in sys.path if "_work" not in p]

from app.internal.schema import create_all, ensure_defaults
create_all(); ensure_defaults()

from app.db import session_scope
from app.event_models import Event, EventArticle, EventUpdate, EventHistory
from app.events import cluster as ev_cluster
from app.events import service as ev_service
from app.models import Article, Channel, Endpoint, Publisher

PUB = "Pv90000001"; CH = "Cv90000001"; EP = "Ev90000001"

def mkarticle(slug, title, days_ago=1):
    with session_scope() as s:
        if not s.get(Publisher, PUB):
            s.add(Publisher(pub_id=PUB, name="锁定测试机构", type="政府部门", country="美国",
                            region="北美", homepage="https://lock.test",
                            domain="政治、政策与法律", tier_top="L1", score=80.0))
            s.add(Channel(ch_id=CH, pub_id=PUB, pub_name="锁定测试机构", channel_name="News",
                          content_type="政策文件", tier="L1", tier_reason="t",
                          domain="政治、政策与法律"))
            s.add(Endpoint(ep_id=EP, ch_id=CH, pub_id=PUB, pub_name="锁定测试机构",
                           channel_name="News", kind="rss", url="https://lock.test/feed",
                           status="VERIFIED_ACTIVE", status_reason="t", tier="L1",
                           domain="政治、政策与法律"))
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        a = Article(pub_id=PUB, ch_id=CH, ep_id=EP,
                    original_url="https://lock.test/%s" % slug,
                    canonical_url="https://lock.test/%s" % slug,
                    original_title=title, title_zh=title, summary_zh="摘要：" + title,
                    clean_content="正文内容与细节说明。" * 60, content_hash="h-" + slug,
                    source_tier="L1", primary_domain="政治、政策与法律", content_kind="POLICY",
                    value_tier="A", global_importance=60.0, domain_importance=40.0,
                    completeness=70.0, rule_confidence=0.7, original_language="en",
                    lang_method="stopwords", lang_confidence=0.9,
                    published_at=now - timedelta(days=days_ago), collected_at=now,
                    discovered_at=now, extraction_status="ok", processing_status="NEW",
                    time_state="NEW", domain_method="content", ai_level=0)
        s.add(a); s.flush()
        return a.article_id

def _hist(eid):
    with session_scope() as s:
        return [(h.field, h.old_value, h.new_value, h.actor, h.reason)
                for h in s.execute(__import__("sqlalchemy").select(EventHistory).where(
                    EventHistory.event_id == eid)).scalars().all()]

def _ev(eid):
    with session_scope() as s:
        return s.execute(__import__("sqlalchemy").select(Event).where(
            Event.event_id == eid)).scalars().first()

print("=" * 90)
print("实验 A：锁定事件是否会被【自动聚类】新增文章")
print("=" * 90)
a1 = mkarticle("lock-a1", "某部门发布重磅数据安全管理办法（正式版）")
r1 = ev_cluster.cluster_one(a1, use_ai=False)
eid = r1["event_id"]
print("创建事件:", eid, " 初始文章数:", _ev(eid).article_count)
ev_service.update_event(eid, title_zh="【我锁定并改过的标题】", lock=True)
print("用户锁定 + 改标题后: locked=%s title=%s" % (_ev(eid).locked_by_user, _ev(eid).title_zh))

a2 = mkarticle("lock-a2", "某部门发布重磅数据安全管理办法（正式版）问答", days_ago=0.2)
events, by_id = ev_cluster.load_event_index()
r2 = ev_cluster.cluster_one(a2, events=events, by_id=by_id, use_ai=False)
e = _ev(eid)
print("第二篇文章自动聚类结果: decision=%s event_id=%s" % (r2.get("decision"), r2.get("event_id")))
print("→ 是否挂到了被锁定的事件:", r2.get("event_id") == eid)
print("→ 锁定事件 article_count: %d（锁定前 1）" % e.article_count)
print("→ 锁定事件 global_importance: %s" % e.global_importance)
print("→ 锁定事件 title 仍然: %s" % e.title_zh)
print("→ 锁定事件 update_count: %s / material_update_count: %s" % (e.update_count, e.material_update_count))

print()
print("=" * 90)
print("实验 B：锁定 + DORMANT 事件，收到实质进展后状态是否被自动改写")
print("=" * 90)
a3 = mkarticle("lock-b1", "某机构宣布启动新一期跨区域基础设施建设项目")
rb = ev_cluster.cluster_one(a3, use_ai=False)
eid2 = rb["event_id"]
ev_service.update_event(eid2, title_zh="【我锁定的事件】", lock=True, event_status="DORMANT")
print("锁定前/后: locked=%s status=%s" % (_ev(eid2).locked_by_user, _ev(eid2).event_status))
ev_cluster.add_update(eid2, title="官方确认项目开工", content="确认开工",
                      update_type="NEW_FACT", occurred_at=None, precision="UNKNOWN",
                      reported_at=None, article_id=None, is_material=True, is_backfill=False)
e2 = _ev(eid2)
print("加入实质进展后 status =", e2.event_status, " (锁定前是 DORMANT)")
print("→ 锁定事件的状态被自动改写:", e2.event_status != "DORMANT")
print("→ 相关 history 记录:")
for h in _hist(eid2):
    print("   ", h)

print()
print("=" * 90)
print("实验 C：refresh_lifecycle 在未锁定事件上会不会改 title？（检验测试是否空洞）")
print("=" * 90)
a4 = mkarticle("lock-c1", "另一件完全无关的事情：地震救援行动")
rc = ev_cluster.cluster_one(a4, use_ai=False)
eid3 = rc["event_id"]
before = _ev(eid3).title_zh
ev_cluster.refresh_lifecycle(eid3)
print("未锁定事件: title 前后一致 =", before == _ev(eid3).title_zh)
print("→ 说明 refresh_lifecycle 根本不写 title，因此测试 test_manual_edit_locks_event")
print("  里 '锁定后 refresh_lifecycle() 不改标题' 的断言在任何实现下都成立（空洞断言）")

print()
print("=" * 90)
print("实验 D：锁定的目标事件参与 merge 之外，是否挡住 EVENT_UPDATE 的新进展写入")
print("=" * 90)
a5 = mkarticle("lock-d1", "某公司发布新款芯片并公布量产计划")
rd = ev_cluster.cluster_one(a5, use_ai=False)
eid4 = rd["event_id"]
ev_service.update_event(eid4, title_zh="【锁定的芯片事件】", lock=True)
n_before = _ev(eid4).update_count
ev_cluster.add_update(eid4, title="公司改口：量产推迟到明年", content="推迟",
                      update_type="CORRECTION", occurred_at=None, precision="UNKNOWN",
                      reported_at=None, article_id=None, is_material=True, is_backfill=False)
print("锁定事件 update_count: %d → %d（锁定并未阻止自动写入新进展）" % (n_before, _ev(eid4).update_count))
print("\n临时库:", TMP)
