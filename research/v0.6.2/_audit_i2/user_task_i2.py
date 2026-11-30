"""
user_task_i2.py — 审计员独立真实用户任务（不复用修复方脚本的选材）。
选材：article 1386 = ECB 消费者预期调查新闻稿（一手 L1，2026-11-27，value_tier A）。
步骤：① 工作台找近期高质量一手材料 → ② 打开原文 → ③ 核对出处 → ④ 写笔记保存 → ⑤ 刷新确认仍在。
"""
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8099"
API = BASE + "/api/v1"
OUT = Path(r"E:\Work\search\iw-v062\research\v0.6.2\_audit_i2\evidence\shots")
OUT.mkdir(parents=True, exist_ok=True)
DET = '[data-testid="article-detail"]'
AID = 1386
steps = []


def rec(step, name, ok, expected, actual):
    steps.append({"step": step, "assertion": name, "passed": bool(ok),
                  "expected": expected, "actual": str(actual)[:220]})
    print("[%s] %-4s %-46s %s" % ("PASS" if ok else "FAIL", step, name, str(actual)[:130]))


def api(path):
    with urllib.request.urlopen(API + path, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


with sync_playwright() as pw:
    br = pw.chromium.launch()
    ctx = br.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
    page = ctx.new_page()
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))

    # ---------- ① 工作台：近期高质量一手材料 ----------
    page.goto(BASE + "/latest", wait_until="networkidle", timeout=90000)
    page.wait_for_selector('[data-testid="article-row"]', timeout=45000)
    rows = page.eval_on_selector_all('[data-testid="article-row"]',
                                     "els => els.map(e => e.innerText)")
    rec("①", "工作台出现材料列表", len(rows) > 0, ">0 rows", "%d rows" % len(rows))
    page.screenshot(path=str(OUT / "i2_01_latest.png"), full_page=False)

    # 列表里能看到目标一手来源吗（按标题片段）
    hit = page.evaluate("""() => {
        const els = [...document.querySelectorAll('[data-testid="article-row"]')];
        const t = els.map(e => e.innerText).join('\\n');
        return {hasECB: t.includes('欧洲央行') || t.includes('ECB'),
                n: els.length};
    }""")
    rec("①", "列表含一手央行/ECB 材料", hit["hasECB"], "含 ECB 条目", hit)

    # ---------- ② 打开原文详情 ----------
    page.goto(BASE + "/article/%d" % AID, wait_until="networkidle", timeout=90000)
    page.wait_for_selector(DET, timeout=45000)
    page.wait_for_timeout(1200)
    state = page.get_attribute(DET + ' [data-testid="content-state"]', "data-content-state")
    rec("②", "详情正文三态标记", state == "FULL", "FULL", state)
    body = page.inner_text(DET)
    rec("②", "详情含实质正文（>800 字）", len(body) > 800, ">800", "len=%d" % len(body))
    rec("②", "正文含可核数字（通胀预期 etc.）",
        any(k in body for k in ("通胀", "预期", "调查")), "含关键词", body[:60].replace("\n", " "))
    page.screenshot(path=str(OUT / "i2_02_detail.png"), full_page=False)

    # ---------- ③ 核对出处 ----------
    prov = page.evaluate("""() => {
        const d = document.querySelector('[data-testid="article-detail"]');
        const links = [...d.querySelectorAll('a')].map(a => ({t: a.innerText.trim(),
                                                              h: a.href}));
        return {links: links.filter(l => l.h && l.h.startsWith('http')).slice(0, 12),
                text: d.innerText};
    }""")
    ext = [l for l in prov["links"] if "ecb.europa.eu" in l["h"]]
    rec("③", "出处原始 URL 可见且可点", len(ext) > 0, ">=1 ecb.europa.eu link",
        ext[:1] if ext else prov["links"][:2])
    rec("③", "详情显示发布方/来源标识",
        ("欧洲央行" in prov["text"]) or ("ECB" in prov["text"]), "含发布方",
        prov["text"][:80].replace("\n", " "))
    reg = page.query_selector_all(DET + ' [data-testid="registry-link"]')
    rec("③", "注册中心登记来源链接（registry-link）", len(reg) > 0, ">=1",
        len(reg) if reg else "missing（本文无 registry_source_id）")
    page.screenshot(path=str(OUT / "i2_03_provenance.png"), full_page=False)

    # ---------- ④ 写笔记并保存 ----------
    marker = "独立回归审计 i2 笔记 %d" % int(time.time())
    page.click(DET + ' [data-testid="note-textarea"]')
    page.fill(DET + ' [data-testid="note-textarea"]', marker)
    page.click(DET + ' [data-testid="note-save"]')
    page.wait_for_timeout(1500)
    status = page.inner_text(DET + ' [data-testid="note-status"]')
    rec("④", "保存笔记成功回显", "已保存" in status, "已保存", status[:70])
    page.screenshot(path=str(OUT / "i2_04_note_saved.png"), full_page=False)

    # ---------- ⑤ 刷新后仍在 ----------
    page.reload(wait_until="networkidle")
    page.wait_for_selector(DET + ' [data-testid="note-textarea"]', timeout=45000)
    page.wait_for_timeout(900)
    val = page.input_value(DET + ' [data-testid="note-textarea"]')
    rec("⑤", "刷新后笔记仍在（前端）", val.strip() == marker, marker, val[:90])
    page.screenshot(path=str(OUT / "i2_05_note_reloaded.png"), full_page=False)

    api_note = api("/notes/%d" % AID)
    rec("⑤b", "服务端笔记库一致（API）", (api_note.get("content") or "").strip() == marker,
        marker, (api_note.get("content") or "")[:90])

    rec("⑤c", "无未捕获前端异常", len(errs) == 0, "0", errs[:2])
    br.close()

res = {"article_id": AID, "steps": steps,
       "passed": sum(1 for s in steps if s["passed"]), "total": len(steps)}
json.dump(res, open(Path(r"E:\Work\search\iw-v062\research\v0.6.2\_audit_i2\evidence")
                    / "user_task_i2.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=2)
print("\n== %d/%d passed ==" % (res["passed"], res["total"]))
