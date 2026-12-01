import os,json,time,re
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
R=Path('E:\\Work\\Knowledge-OS\\information-workbench-final-audit');E=R/'docs/audit/v0.6.3-final/evidence/browser-closeout'; E.mkdir(parents=True,exist_ok=True); (R/'.audit-runtime/browser-temp').mkdir(parents=True,exist_ok=True)
os.environ['TEMP']=os.environ['TMP']=str(R/'.audit-runtime/browser-temp')
BASE='http://127.0.0.1:5173'
report={'checks':[],'research':[],'errors':[]}
def record(name,**kw):
 report['checks'].append({'name':name,**kw});(E/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
with sync_playwright() as p:
 b=p.chromium.launch(headless=True);ctx=b.new_context();ctx.tracing.start(screenshots=True,snapshots=True,sources=True);page=ctx.new_page()
 try:
  for width,height in [(1366,768),(1920,1080)]:
   page.set_viewport_size({'width':width,'height':height})
   for theme in ['light','dark']:
    page.goto(BASE);page.wait_for_load_state('networkidle')
    label='深色' if theme=='dark' else '浅色'
    switch=page.get_by_role('button',name=label,exact=True)
    if switch.count():switch.click()
    for path in ['/','/latest','/article/2759','/sources/registry']:
     page.goto(BASE+path);page.wait_for_load_state('networkidle');expect(page.locator('main')).to_be_visible()
     text=page.locator('body').inner_text();assert 'Application error' not in text
     page.screenshot(path=str(E/(f'{width}-{theme}-'+path.strip('/').replace('/','_')+'.png')),full_page=False)
     record('page',path=path,theme=theme,viewport=[width,height],body_chars=len(text))
  page.goto(BASE+'/latest');page.wait_for_load_state('networkidle');page.get_by_test_id('material-view-toggle').check()
  page.locator('select').nth(0).select_option('__UNKNOWN__');page.wait_for_load_state('networkidle');assert '132' in page.locator('body').inner_text();record('unknown_filter',count=132)
  page.get_by_role('button',name='下一页',exact=True).click();page.wait_for_load_state('networkidle');expect(page.get_by_text(re.compile(r'^2\s*/\s*4$'))).to_be_visible();record('pagination',page=2)
  page.locator('select').nth(0).select_option('信息技术与人工智能');page.wait_for_load_state('networkidle');record('domain_filter',url=page.url)
  tasks=[(2759,'技术变化研究','模型遗忘的普通问答测试可能不足，需检查对抗提问下的记忆泄露；本文实验结论不可外推到所有模型。'),(2760,'蛋品产业研究','比较蛋品与肉类供应链的动物数量口径。数量、产品单位和福利影响不是同一指标，产业判断需保留定义和原始数据边界。'),(2762,'政策变化与原始证据研究','西班牙政治变化对气候与能源政策的影响属于研究问题；区分已发生选举结果、政党主张和未来政策预测，不把预测当成已实施法规。')]
  for aid,name,note in tasks:
   start=time.monotonic();page.goto(BASE+'/article/'+str(aid));page.wait_for_load_state('networkidle');expect(page.get_by_test_id('note-textarea')).to_be_visible()
   body=page.locator('body').inner_text();assert '完整原文' in body
   with page.expect_popup() as popup:page.get_by_role('link',name='原文 ↗',exact=True).click()
   original=popup.value;original.wait_for_load_state('domcontentloaded',timeout=45000);original_text=original.locator('body').inner_text(timeout=30000)
   assert len(original_text)>200
   original.screenshot(path=str(E/f'original-{aid}.png'));url=original.url;original.close()
   saved=name+'\n'+note+'\n原始出处：'+url+'\n本轮通过浏览器阅读入库正文并打开原始出处；需进一步核对论文/数据附件。'
   page.get_by_test_id('note-textarea').fill(saved);page.get_by_test_id('note-save').click();expect(page.get_by_test_id('note-status')).to_contain_text('已保存')
   page.reload();page.wait_for_load_state('networkidle');expect(page.get_by_test_id('note-textarea')).to_have_value(saved)
   report['research'].append({'article_id':aid,'task':name,'original_url':url,'original_excerpt':original_text[:1200],'elapsed_seconds':time.monotonic()-start,'operations':6,'note_reloaded':True});record('research',article_id=aid)
 except Exception as ex:
  report['errors'].append(repr(ex));page.screenshot(path=str(E/'failure.png'));record('FAILED',error=repr(ex));raise
 finally:
  ctx.tracing.stop(path=str(E/'trace.zip'));b.close()
