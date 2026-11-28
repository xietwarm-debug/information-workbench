# -*- coding: utf-8 -*-
"""预算账目 + claims 路径 + 最新变化口径"""
import sqlite3

DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(DB)
cur = c.cursor()

print("== ai_usage_logs 列 ==")
print([r[1] for r in cur.execute("PRAGMA table_info(ai_usage_logs)")])

print("\n== 全部时间范围 ==")
print(cur.execute("select min(called_at), max(called_at), count(*) from ai_usage_logs").fetchone())

print("\n== 按 UTC 日期聚合（最近 5 天）==")
for r in cur.execute("""select date(called_at) d, count(*) n, round(sum(credits),3) cr,
       sum(ok) okn, sum(1-ok) failn from ai_usage_logs group by 1 order by 1 desc limit 5"""):
    print("  ", r)

print("\n== 按本地日（UTC+8）聚合（最近 5 天）==")
for r in cur.execute("""select date(datetime(called_at,'+8 hours')) d, count(*) n,
       round(sum(credits),3) cr from ai_usage_logs group by 1 order by 1 desc limit 5"""):
    print("  ", r)

print("\n== 今日（UTC 2026-11-28）明细 ==")
print(cur.execute("""select count(*), round(sum(credits),4), round(sum(cost_usd),6),
       sum(tokens_in+tokens_out), sum(ok), sum(1-ok)
       from ai_usage_logs where called_at >= '2026-11-28 00:00:00'""").fetchone())

print("\n== 按 task 统计（今日）==")
for r in cur.execute("""select task, count(*), round(sum(credits),3),
       sum(case when ok=1 then 0 else 1 end) from ai_usage_logs
       where called_at >= '2026-11-28 00:00:00' group by 1 order by 2 desc"""):
    print("  ", r)

print("\n== ai_service_state ==")
cols = [r[1] for r in cur.execute("PRAGMA table_info(ai_service_state)")]
row = cur.execute("select * from ai_service_state").fetchone()
for k, v in zip(cols, row):
    print("   %-24s %s" % (k, v))

print("\n== 应用设置里的 ai 配置 ==")
for r in cur.execute("select key, value from app_settings where key='ai'"):
    print("  ", r)

print("\n== event_updates 按事件查看最新变化口径 ==")
for r in cur.execute("""select u.event_id, u.title, u.is_material, u.is_backfill,
       e.material_update_count, e.update_count
       from event_updates u join events e on e.event_id=u.event_id"""):
    print("  ", r)

print("\n== events 中 last_material_update_at 与 last_updated_at 是否相等 ==")
print(cur.execute("""select count(*) from events where last_material_update_at is not null
      and last_material_update_at = last_updated_at""").fetchone()[0], "个事件两者相等")
print(cur.execute("select count(*) from events").fetchone()[0], "个事件总数")
print("last_material_update_at = created_at 的数量:",
      cur.execute("select count(*) from events where last_material_update_at=created_at").fetchone()[0])
