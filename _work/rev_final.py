# -*- coding: utf-8 -*-
"""最终一致性快照（报告中引用的所有数字）"""
import sqlite3, json
DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(DB); cur = c.cursor()

def q(sql, *p):
    return cur.execute(sql, p).fetchone()[0]

print("快照 UTC:", q("select datetime('now')"))
print()
pairs = [
    ("articles", "select count(*) from articles"),
    ("events", "select count(*) from events"),
    ("events(未合并)", "select count(*) from events where coalesce(merged_into,'')=''"),
    ("event_articles", "select count(*) from event_articles"),
    ("event_updates", "select count(*) from event_updates"),
    ("event_claims", "select count(*) from event_claims"),
    ("entities", "select count(*) from entities"),
    ("event_relations", "select count(*) from event_relations"),
    ("clustering_jobs", "select count(*) from clustering_jobs"),
    ("ai_usage_logs", "select count(*) from ai_usage_logs"),
]
for name, sql in pairs:
    print("  %-18s %s" % (name, q(sql)))

print("\n== 口径对比 ==")
print("  event_updates 中 is_material=1:", q("select count(*) from event_updates where is_material=1"))
print("  event_updates 中 is_material=1 AND is_backfill=0:", q("select count(*) from event_updates where is_material=1 and is_backfill=0"))
print("  event_updates 中 is_backfill=1:", q("select count(*) from event_updates where is_backfill=1"))
print("  events.material_update_count>0:", q("select count(*) from events where material_update_count>0"))
print("  stats() 的 updates_material 口径 =", "count(is_material=1) =", q("select count(*) from event_updates where is_material=1"))

print("\n== ECHO / DUPLICATE ==")
print("  relation_type=ECHO:", q("select count(*) from event_articles where relation_type='ECHO'"))
print("  contribution_type=DUPLICATE:", q("select count(*) from event_articles where contribution_type='DUPLICATE'"))
print("  articles.duplicate_of 非空:", q("select count(*) from articles where duplicate_of is not null"))

print("\n== 生命周期 / 复核 ==")
print("  event_status:", cur.execute("select event_status,count(*) from events group by 1").fetchall())
print("  review_status:", cur.execute("select review_status,count(*) from events group by 1").fetchall())
print("  last_material_update_at 非空:", q("select count(*) from events where last_material_update_at is not null"))
print("  last_material_update_at==created_at:", q("select count(*) from events where last_material_update_at=created_at"))

print("\n== occurred_at ==")
print("  非空:", q("select count(*) from events where occurred_at is not null"),
      " 精度:", cur.execute("select occurred_precision,count(*) from events group by 1").fetchall())
print("  未来时间(>今天):", q("select count(*) from events where occurred_at > datetime('now')"))

print("\n== 多文章事件 ==")
print("  >=2 篇的事件数:", q("select count(*) from (select event_id from event_articles group by event_id having count(*)>=2)"))
print("  独立来源>=2 的事件:", q("select count(*) from events where independent_source_count>=2"))

print("\n== claims status ==")
print(" ", cur.execute("select status,count(*) from event_claims group by 1").fetchall())
print("  claim_kind:", cur.execute("select claim_kind,count(*) from event_claims group by 1").fetchall())
print("  CORROBORATED 且 indep<2:", q("select count(*) from event_claims where status='CORROBORATED' and independent_support_count<2"))

print("\n== 预算 (UTC 当日) ==")
print("  credits:", q("select round(coalesce(sum(credits),0),3) from ai_usage_logs where called_at>=date('now')"))
print("  cost_usd:", q("select round(coalesce(sum(cost_usd),0),4) from ai_usage_logs where called_at>=date('now')"))
print("  tokens:", q("select coalesce(sum(tokens_in+tokens_out),0) from ai_usage_logs where called_at>=date('now')"))
print("  调用数/失败数:", q("select count(*) from ai_usage_logs where called_at>=date('now')"),
      q("select count(*) from ai_usage_logs where called_at>=date('now') and ok=0"))
print("  设置上限:", cur.execute("select value from app_settings where key='ai'").fetchone()[0])

print("\n== articles_fts ===")
try:
    print("  fts 行数:", q("select count(*) from articles_fts"))
    print("  title_zh 非空:", q("select count(*) from articles_fts where title_zh is not null and title_zh<>''"))
except Exception as e:
    print("  ERR", e)
print("  articles 有中文标题:", q("select count(*) from articles where title_zh is not null and title_zh<>''"))
