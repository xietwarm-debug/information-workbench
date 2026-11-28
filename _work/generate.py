# -*- coding: utf-8 -*-
import sqlite3, os, json, re, sys, datetime
from collections import Counter
sys.path.insert(0, '_work')
from labels_final import GROUPS, HN

db = os.path.join('data','runtime','workbench.db')
con = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row
Q = """select a.article_id,a.pub_id,p.name pn,a.original_title,a.title_zh,a.published_at,
a.primary_domain pd,a.content_kind ck,a.original_language lang,a.clean_content,a.original_url
from articles a left join publisher p on p.pub_id=a.pub_id
where length(a.clean_content)>=400 and a.duplicate_of is null and a.value_tier in ('S','A','B','C')"""
rows = {r['article_id']: dict(r) for r in con.execute(Q)}

sel = set(json.load(open('_work/selected_ids.json')))
sel.discard(139)   # 1953 record: 与"近两年"跨度无关的极端离群样本
sel.discard(131)   # 正文规范化后仅 50 字，摘要不可用
sel.add(1458)      # 补一篇 UN DESA 人口议题样本，维持领域/发布方多样性
gids = [i for g in GROUPS for i in g['ids']]
hids = [i for h in HN for i in h['ids']]
missing = [i for i in gids + hids if i not in sel]
add = [i for i in missing if i in rows]
print('added to selection to cover labels:', add)
sel |= set(add)
bad = [i for i in gids + hids if i not in rows]
assert not bad, bad
# integrity: each article in exactly one group; HN ids may overlap groups
seen = {}
for g in GROUPS:
    for i in g['ids']:
        assert i not in seen, (i, g['gid'], seen.get(i))
        seen[i] = g['gid']
singletons = sorted(i for i in sel if i not in seen)
dup = [h for h in HN if len(set(h['ids'])) != len(h['ids'])]
assert not dup

def excerpt(txt, n=300):
    t = re.sub(r'\s+', ' ', txt or '').strip()
    return t[:n]

os.makedirs('evidence/v0.3', exist_ok=True)
evalrecs = []
for i in sorted(sel):
    r = rows[i]
    evalrecs.append({
        'article_id': i,
        'title': r['original_title'] or '',
        'title_zh': r['title_zh'] or '',
        'publisher': r['pn'] or '',
        'domain': r['pd'] or '',
        'content_kind': r['ck'] or '',
        'language': r['lang'] or '',
        'published_at': (r['published_at'] or '')[:19] or None,
        'excerpt': excerpt(r['clean_content']),
    })
json.dump(evalrecs, open('evidence/v0.3/eval_set.json','w',encoding='utf-8'),
          ensure_ascii=False, indent=1)

groups = []
for n, g in enumerate(GROUPS, 1):
    groups.append({'group_id': g['gid'], 'event_label': g['label'],
                   'article_ids': list(g['ids']), 'relation': 'SAME_EVENT',
                   'reason': g['reason'], 'confidence': g['conf']})
ref = {
 'meta': {
   'n_articles': len(evalrecs),
   'n_groups': len(GROUPS),
   'n_multi_article_groups': sum(1 for g in GROUPS if len(g['ids']) >= 2),
   'n_grouped_articles': sum(len(g['ids']) for g in GROUPS),
   'n_singletons': len(singletons),
   'n_hard_negatives': len(HN),
   'labeled_by': 'independent-labeler',
   'labeled_at': datetime.datetime.now().replace(microsecond=0).isoformat(),
   'db': 'data/runtime/workbench.db (read-only)',
   'target_groups': 100,
   'note': ('语料以一手/官方信源为主（arXiv、bioRxiv/medRxiv、Zenodo/DataCite、OpenAI、NVIDIA、GOV.UK、BoE、BEA 等），'
            '既无通讯社转载链也无跨媒体复述，跨信源同一事件的样本在全部 1003 篇候选文章中仅 3 对（已全部收为 G006–G008 类组）。'
            '因此 100 个多篇文章组在该语料上不可达；实际给出 9 组（覆盖 41 篇），并如实标注 54 组困难负样本。'),
 },
 'groups': groups,
 'singletons': singletons,
 'hard_negatives': [{'article_ids': h['ids'], 'why_not_same': h['why']} for h in HN],
}
json.dump(ref, open('evidence/v0.3/reference_events.json','w',encoding='utf-8'),
          ensure_ascii=False, indent=1)

# stats for notes
d = Counter(rows[i]['pd'] for i in sel); l = Counter(rows[i]['lang'] for i in sel)
k = Counter(rows[i]['ck'] for i in sel); y = Counter((rows[i]['published_at'] or '')[:4] or 'UNKNOWN' for i in sel)
m = Counter((rows[i]['published_at'] or '')[:7] or 'UNKNOWN' for i in sel)
print('n_articles', len(evalrecs), 'groups', len(GROUPS), 'grouped', sum(len(g['ids']) for g in GROUPS), 'singletons', len(singletons), 'HN', len(HN))
print('domains', json.dumps(dict(d), ensure_ascii=False, indent=0))
print('langs', dict(l)); print('kinds', dict(k))
print('years', dict(sorted(y.items())))
print('months2025', {a:b for a,b in sorted(m.items()) if a.startswith('2025')})
print('publishers', len(set(rows[i]['pub_id'] for i in sel)))
json.dump({'domains':dict(d),'langs':dict(l),'kinds':dict(k),'years':dict(sorted(y.items())),'months':dict(sorted(m.items()))},
          open('_work/stats_out.json','w',encoding='utf-8'), ensure_ascii=False, indent=1)
