import sqlite3, json, datetime
DB = r'E:\Work\search\iw-v062\data\runtime\v062_i2_ui.db'
c = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
out = {}
out['articles'] = c.execute('select count(*) from articles').fetchone()[0]

now = datetime.datetime.now().isoformat()
out['now'] = now
out['future_published'] = c.execute(
    "select count(*) from articles where published_at is not null and published_at > ?",
    (now,)).fetchone()[0]
out['future_by_time_state'] = c.execute(
    "select time_state, count(*) from articles where time_state is not null "
    "group by time_state order by 2 desc").fetchall()
out['null_published'] = c.execute(
    'select count(*) from articles where published_at is null').fetchone()[0]
out['content_grade_null'] = c.execute(
    'select count(*) from articles where content_grade is null').fetchone()[0]
out['reg_meta_null'] = c.execute(
    "select count(*) from articles where source_metadata is null "
    "or source_metadata not like '%registry_source_id%'").fetchone()[0]
out['double_slash_urls'] = c.execute(
    "select count(*) from articles where original_url like '%//%//%'").fetchone()[0]
out['double_slash_samples'] = c.execute(
    "select article_id, original_url from articles where original_url like '%//%//%' limit 5").fetchall()

tabs = [r[0] for r in c.execute("select name from sqlite_master where type='table'")]
out['has_notes_table'] = [t for t in tabs if 'note' in t.lower()]
out['has_material_links'] = [t for t in tabs if 'material_link' in t]

# 最近 40 条 /latest 默认取样：未来 + 无正文
rows = c.execute("select article_id, published_at, extraction_status, clean_content "
                 "from articles where published_at is not null order by published_at desc limit 40").fetchall()
fut = sum(1 for r in rows if r[1] and r[1] > now)
nobody = sum(1 for r in rows if (r[2] or '') != 'ok')
out['latest40'] = {'n': len(rows), 'future': fut, 'not_ok': nobody,
                   'readable': sum(1 for r in rows if r[1] <= now or True)}
out['latest40_sample'] = [(r[0], r[1], r[2]) for r in rows[:10]]

# 正文正文长度
out['thin_ok'] = c.execute(
    "select count(*) from articles where extraction_status='ok' "
    "and (clean_content is null or length(clean_content) < 200)").fetchone()[0]
print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
