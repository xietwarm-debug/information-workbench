# -*- coding: utf-8 -*-
"""验证 360 适配器（移动 UA）解析与跳转解包。"""
import sys
sys.path.insert(0, r"E:\Work\search\information-workbench\backend")
from app.research.providers import SearchRequest, So360Provider  # noqa: E402

p = So360Provider()
for q, lang in (("欧盟 人工智能法案 实施时间", "zh"), ("AI safety institute", "en")):
    hits = p.search(SearchRequest(query=q, language=lang, max_results=8))
    print("== %s -> %d 条 status=%s err=%s" % (q, len(hits), p.last_status, p.last_error))
    for h in hits:
        print("   - %-50s %s" % (h.title[:48], h.url[:95]))
