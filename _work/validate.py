# -*- coding: utf-8 -*-
import json, itertools
ev = json.load(open('evidence/v0.3/eval_set.json', encoding='utf-8'))
rf = json.load(open('evidence/v0.3/reference_events.json', encoding='utf-8'))
print('eval records', len(ev))
print('keys', sorted(ev[0].keys()))
print('sample:', json.dumps(ev[0], ensure_ascii=False)[:400])
print('empty title_zh', sum(1 for e in ev if not e['title_zh']))
print('excerpt len set', sorted(set(len(e['excerpt']) for e in ev))[-5:], 'min', min(len(e['excerpt']) for e in ev))
m = rf['meta']; print('meta', json.dumps(m, ensure_ascii=False, indent=1)[:900])
ids_eval = {e['article_id'] for e in ev}
gids = [i for g in rf['groups'] for i in g['article_ids']]
print('group ids unique', len(set(gids)) == len(gids))
print('group ids in eval', set(gids) <= ids_eval)
print('singletons in eval', set(rf['singletons']) <= ids_eval)
print('singletons disjoint groups', not (set(rf['singletons']) & set(gids)))
print('cover check', len(set(gids) | set(rf['singletons'])) == len(ids_eval))
print('HN ids in eval', all(set(h['article_ids']) <= ids_eval for h in rf['hard_negatives']))
print('HN entries', len(rf['hard_negatives']), 'HN pairs', sum(len(list(itertools.combinations(h['article_ids'],2))) for h in rf['hard_negatives']))
print('pos pairs', sum(len(list(itertools.combinations(g['article_ids'],2))) for g in rf['groups']))
print('confidence', [g['confidence'] for g in rf['groups']])
