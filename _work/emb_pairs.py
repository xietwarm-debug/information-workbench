# -*- coding: utf-8 -*-
"""手工抽检：打印 20 对弱标注样本的标题，供人工判定"""
import sys, json
sys.path.insert(0, r"E:\Work\search\information-workbench")
sys.stdout.reconfigure(encoding="utf-8")

from backend.app.events import embedding as E

print("db:", E._db_path())
pool = E._load_pool()
print("pool:", len(pool))
pairs = E._weak_pairs(pool)
print("weak pairs:", len(pairs))
manual = E._manual_check_pairs(pairs, pool)
print("manual pairs:", len(manual))
by_id = {a["article_id"]: a for a in pool}
for i, m in enumerate(manual, 1):
    a, b = by_id[m["a"]], by_id[m["b"]]
    print("=" * 100)
    print("[%02d] key=%s pub=%s(%s) domain=%s gap=%.1fd lang=%s/%s" % (
        i, m["key"], m["pub_id"], a["pub_id"], m["domain"], m["day_gap"], a["lang"], b["lang"]))
    print("  A id=%d date=%s" % (a["article_id"], a["published_at"]))
    print("    T: %s" % (a["title_zh"] or "")[:180])
    print("    O: %s" % (a["original_title"] or "")[:180])
    print("    S: %s" % (a["summary_zh"] or "")[:200].replace("\n", " "))
    print("  B id=%d date=%s" % (b["article_id"], b["published_at"]))
    print("    T: %s" % (b["title_zh"] or "")[:180])
    print("    O: %s" % (b["original_title"] or "")[:180])
    print("    S: %s" % (b["summary_zh"] or "")[:200].replace("\n", " "))
