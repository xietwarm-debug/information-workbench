import sqlite3

con = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
con.row_factory = sqlite3.Row
q = """
SELECT COUNT(*) n,
       SUM(CASE WHEN length(COALESCE(clean_content,''))>0 THEN 1 ELSE 0 END) with_body,
       SUM(CASE WHEN COALESCE(value_tier,'U') IN ('S','A','B','C') THEN 1 ELSE 0 END) eligible_tier,
       SUM(CASE WHEN published_at IS NULL THEN 1 ELSE 0 END) no_date,
       SUM(CASE WHEN COALESCE(time_state,'')='BACKFILL' THEN 1 ELSE 0 END) backfill
FROM articles WHERE article_id > 2571
"""
r = con.execute(q).fetchone()
print("new articles:", dict(r))
print("\nby value_tier:", [tuple(x) for x in con.execute(
    "SELECT COALESCE(value_tier,'NULL'), COUNT(*) FROM articles WHERE article_id>2571 GROUP BY 1")])
print("\nby source:", [tuple(x) for x in con.execute("""
SELECT json_extract(source_metadata,'$.registry_source_id') sid, COUNT(*) c,
       ROUND(AVG(length(COALESCE(clean_content,'')))) avg_body
FROM articles WHERE article_id>2571 GROUP BY 1 ORDER BY c DESC LIMIT 12""")])
print("\nsample with body:", [dict(x) for x in con.execute("""
SELECT article_id, substr(original_title,1,40) t, length(clean_content) n,
       substr(COALESCE(published_at,'NULL'),1,19) p, value_tier, time_state, extraction_status
FROM articles WHERE article_id>2571 AND length(COALESCE(clean_content,''))>200 LIMIT 5""")])
print("\nevents:", con.execute("SELECT COUNT(*) FROM events").fetchone()[0])
print("events new:", con.execute("SELECT COUNT(*) FROM event_articles").fetchone()[0])
print("signals:", con.execute("SELECT COUNT(*) FROM weak_signals").fetchone()[0])
print("material_links:", con.execute("SELECT COUNT(*) FROM material_links").fetchone()[0])
