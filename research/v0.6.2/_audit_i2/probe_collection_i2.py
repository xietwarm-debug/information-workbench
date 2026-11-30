"""
probe_collection_i2.py — 复跑审计 collection_probe.py（COL-01/02/03），路径/DB 指向审计员副本。
审计原脚本用 assert 固化"缺陷行为"；本脚本改为**记录行为**，并显式判定缺陷是否仍复现。
"""
import os
import sys
import json
import sqlite3
from pathlib import Path

ROOT = Path(r"E:\Work\search\iw-v062")
OUT = ROOT / "research/v0.6.2/_audit_i2/evidence"
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT / "backend"))

DB = ROOT / "data/runtime/v062_i2_col.db"
SRC = ROOT / "data/runtime/v062_audit2.db"
if DB.exists():
    DB.unlink()
_s = sqlite3.connect("file:%s?mode=ro" % SRC.as_posix(), uri=True)
_d = sqlite3.connect(str(DB))
_s.backup(_d)
_d.close()
_s.close()
os.environ["IW_DB_PATH"] = str(DB)

from app.registry.ingest_bridge import _prepare_body, ingest_items  # noqa: E402
from app.collectors.base import CollectedItem  # noqa: E402
from app.registry.models import RegistrySource  # noqa: E402
from app.models import Article  # noqa: E402
from app.db import session_scope  # noqa: E402

R = {}
html = ('<html><body><article><h1>Experimental processor design</h1>'
        + ''.join('<p>Researchers measured processor performance under controlled laboratory '
                  'conditions. The new design reduces memory transfers while preserving the '
                  'accuracy of the original algorithm. Independent replication is required '
                  'before deploying this prototype in commercial systems. Experiment number '
                  + str(i) + '.</p>' for i in range(8))
        + '</article></body></html>')

calls = []


def get(url):
    calls.append(url)
    return html


# ---------------- COL-03：任意非空摘要是否阻止原文抓取 ----------------
thin = CollectedItem(url='https://example.com/i2-summary', title='Prototype research summary',
                     summary='Short teaser only.')
budget = [1]
a = _prepare_body(thin, get, budget)
positive = _prepare_body(CollectedItem(url='https://example.com/i2-positive',
                                       title='Experimental processor design'), get, [1])
R["COL_03_summary_short_circuit"] = {
    "teaser_status": a.status, "teaser_grade": a.grade,
    "teaser_body_chars": len(a.content),
    "teaser_detail_fetch_attempted": any('i2-summary' in c for c in calls),
    "teaser_fetched": a.fetched, "teaser_method": a.method,
    "teaser_kept_summary": (a.summary_text or '')[:60],
    "teaser_budget_left": budget[0],
    "positive_status": positive.status, "positive_grade": positive.grade,
    "positive_body_chars": len(positive.content),
    "defect_still_reproduces": not any('i2-summary' in c for c in calls),
}

# ---------------- COL-02：重复旧条目耗尽详情预算 + 成功正文不回填 ----------------
with session_scope() as db:
    org = db.query(RegistrySource).first().organization_id
    if db.get(RegistrySource, 'i2_collection') is None:
        db.add(RegistrySource(source_id='i2_collection', organization_id=org,
                             publisher_key='i2_collect_pub',
                             independence_key='i2_collection_org',
                             display_name='i2 collection',
                             endpoint='https://example.com/i2-feed',
                             endpoint_url_key='https://example.com/i2-feed',
                             endpoint_kind='rss', status='candidate', enabled=False))
items = [CollectedItem(url='https://example.com/i2-collection-%d' % i,
                       title='Independent prototype %d architecture research results' % i)
         for i in range(3)]
R["COL_02_seed"] = ingest_items('i2_collection', items, max_detail_fetches=0, run_id='i2-empty')
cycles = []
for cycle in range(3):
    calls.clear()
    o = ingest_items('i2_collection', items, detail_fetcher=get, max_detail_fetches=1,
                     run_id='i2-cycle-%d' % cycle)
    with session_scope() as db:
        rows = [{'url': x.original_url, 'body_chars': len(x.clean_content or ''),
                 'status': x.extraction_status}
                for x in db.query(Article).filter(
                    Article.original_url.in_([i.url for i in items])).all()]
    cycles.append({'cycle': cycle, 'detail_fetched': list(calls), 'stats': o, 'stored': rows})
R["COL_02_repeat_cycles"] = cycles
R["COL_02_defect_still_reproduces"] = all(
    c['stored'] and all(b['body_chars'] == 0 for b in c['stored']) for c in cycles)

# ---------------- COL-01：RSS content:encoded 是否被丢弃 ----------------
from app.registry.adapters.feed import FeedAdapter  # noqa: E402
from app.registry.adapters.base import AdapterContext  # noqa: E402
from app.registry.fetch import FetchOutcome, RequestBudget  # noqa: E402


class FeedClient:
    def get(self, *a, **kw):
        data = ('<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">'
                '<channel><title>I2</title><item><title>Original research result</title>'
                '<link>https://example.com/full-feed</link>'
                '<pubDate>Mon, 30 Nov 2026 01:00:00 GMT</pubDate>'
                '<description>Actual source summary</description>'
                '<content:encoded><![CDATA[' + html + ']]></content:encoded>'
                '</item></channel></rss>').encode()
        return FetchOutcome(ok=True, status=200, content=data,
                            content_type='application/rss+xml',
                            requested_url='https://example.com/rss',
                            final_url='https://example.com/rss')


fr = FeedAdapter().collect(AdapterContext(source_id='i2', endpoint_url='https://example.com/rss',
                                          http=FeedClient(), budget=RequestBudget(1)))
it = fr.items[0]
R["COL_01_feed_content"] = {
    "input_html_chars": len(html),
    "output_summary_chars": len(it.summary or ''),
    "output_content_html_chars": len(it.content_html or ''),
    "summary_preview": (it.summary or '')[:160],
    "reported_text_chars": fr.text_chars,
    "levels": fr.levels,
    "defect_still_reproduces": (not it.content_html) and (not it.summary),
}

json.dump(R, open(OUT / "collection_probe_i2.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=2, default=str)
print(json.dumps(R, ensure_ascii=False, indent=2, default=str))
