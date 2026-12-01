import asyncio,json,os
from pathlib import Path
from playwright.async_api import async_playwright,expect
R=Path(__file__).resolve().parents[3];E=R/'docs/v0.6.3/evidence/browser-closeout';os.environ['TEMP']=os.environ['TMP']=str(R/'.audit-runtime/browser-temp')
async def main():
 out=[]
 async with async_playwright() as p:
  b=await p.chromium.launch(headless=True)
  for mode in ['loading','error','empty']:
   page=await b.new_page();gate=asyncio.Event()
   async def intercept(route):
    if mode=='loading':
     await gate.wait();await route.continue_()
    elif mode=='error':await route.fulfill(status=503,content_type='application/json',body=json.dumps({'error':{'message':'Controlled unavailable backend'}}))
    else:await route.fulfill(status=200,content_type='application/json',body=json.dumps({'items':[],'total':0,'page':1,'size':40,'pages':0}))
   await page.route('**/api/v1/articles?*',intercept)
   await page.goto('http://127.0.0.1:8077/latest',wait_until='domcontentloaded')
   if mode=='loading':await expect(page.locator('.animate-pulse').first).to_be_visible()
   elif mode=='error':await expect(page.get_by_role('alert').first).to_be_visible(timeout=20000)
   else:await expect(page.get_by_text('当前筛选条件下暂无条目',exact=True)).to_be_visible()
   await page.screenshot(path=str(E/(mode+'.png')));out.append({'state':mode,'visible':True,'controlled_response':True});gate.set();await page.close()
  await b.close()
 (E/'states.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
asyncio.run(main())
