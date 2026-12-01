"""API acceptance of the same newly collected batch; not browser evidence."""
import json,time,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
E=ROOT/'docs/v0.6.3/evidence'
batch=json.loads((E/'personal-trial-3-collection.json').read_text(encoding='utf8'))
def request(path,payload=None):
    data=None if payload is None else json.dumps(payload,ensure_ascii=False).encode()
    req=urllib.request.Request('http://127.0.0.1:8099/api/v1'+path,data=data,
        headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=20) as r:return json.load(r)
out={'scope':'API only; browser read/save/reload remains separate','articles':[]}
for a in batch['new_articles']:
    start=time.monotonic();aid=a['article_id']
    detail=request('/articles/'+str(aid))
    assert detail['clean_content'] and detail['content_grade']==a['content_grade']
    note='v0.6.3 同批新增材料验收：'+a['title']+'\n原始出处：'+a['url']+'\n核验范围：保存并重新读取；具体结论仍需阅读原文核对。'
    saved=request('/notes',{'article_id':aid,'content':note})
    reloaded=request('/notes/'+str(aid))
    assert reloaded['content']==note and reloaded['exists']
    out['articles'].append({'article_id':aid,'url':a['url'],'content_grade':detail['content_grade'],
        'note_id':saved['id'],'reload_equal':True,'elapsed_seconds':time.monotonic()-start})
out['unknown_total']=request('/articles?domain=__UNKNOWN__&material_view=all&size=1')['total']
(E/'trial-api-acceptance.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(out,ensure_ascii=False))
