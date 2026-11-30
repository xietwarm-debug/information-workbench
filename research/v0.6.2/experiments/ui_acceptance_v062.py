"""
ui_acceptance_v062.py —— v0.6.2 Phase H 前端验收（4 项：领域来源 / 可读材料默认视图 / 正文三态与出处 / 阅读保存工作流）

前置（本脚本假定已就绪）：
  1. 后端在 http://127.0.0.1:8099 运行，IW_DB_PATH 指向 data/runtime/v062_ui.db（由 workbench.db 用 sqlite3 backup API 复制）
  2. frontend/dist 已构建（后端直接托管 SPA）

产物：
  research/v0.6.2/records/ui_shots/<theme>_<width>_<state>.png
  research/v0.6.2/records/ui_acceptance_v062.json

用法：
  E:\\Work\\search\\_work\\venvs\\v06\\Scripts\\python.exe research/v0.6.2/experiments/ui_acceptance_v062.py
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = "http://127.0.0.1:8099"
API = BASE + "/api/v1"
ROOT = Path(__file__).resolve().parents[3]
SHOTS = ROOT / "research" / "v0.6.2" / "records" / "ui_shots"
OUT = ROOT / "research" / "v0.6.2" / "records" / "ui_acceptance_v062.json"

COMBOS = [("light", 1366, 768), ("light", 1920, 1080), ("dark", 1366, 768), ("dark", 1920, 1080)]

TLDS = (
    "com|org|net|gov|edu|int|info|io|ai|co|cn|uk|jp|de|fr|ru|in|hk|tw|sg|kr|eu|us|ca|au|ch|nl|"
    "se|no|fi|dk|pl|es|it|br|mx|za|tr|ae|me|tv|dev|app|xyz|top|site|news|tech|online"
)
HOST_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+(?:%s)$" % TLDS, re.I)

LEAK_TOKENS = ("undefined", "NaN", "[object Object]")
DET = '[data-testid="article-detail"]'


def looks_like_host(value: str) -> bool:
    v = (value or "").strip().lower()
    if not v:
        return False
    if v.startswith("www."):
        return True
    return bool(HOST_RE.match(v.split("/")[0].split(":")[0]))


def api_get(path: str):
    with urllib.request.urlopen(API + path, timeout=90) as r:
        return json.loads(r.read().decode("utf-8"))


class Rec:
    def __init__(self) -> None:
        self.items: list[dict] = []
        self.shots: list[dict] = []

    def check(self, item: str, step: str, name: str, passed: bool, expected, actual) -> bool:
        self.items.append({
            "item": item, "step": step, "assertion": name,
            "expected": expected, "actual": actual, "passed": bool(passed),
        })
        print("  [%s] %-6s %-52s %s" % ("PASS" if passed else "FAIL", item, name, str(actual)[:110]))
        return bool(passed)

    def shot(self, page, theme: str, width: int, state: str, note: str) -> str:
        path = SHOTS / f"{theme}_{width}_{state}.png"
        page.screenshot(path=str(path))
        self.shots.append({"file": str(path.name), "theme": theme, "width": width, "state": state, "note": note})
        return str(path.name)


def main() -> int:
    from playwright.sync_api import sync_playwright

    SHOTS.mkdir(parents=True, exist_ok=True)
    rec = Rec()
    started = datetime.now(timezone.utc)

    # ---------------------------------------------------------------- API 侧证据
    dist = api_get("/quality/distribution?days=3650")
    vocab: dict[str, int] = dist.get("by_primary_domain") or {}
    host_values = sorted(v for v in vocab if looks_like_host(v))
    controlled = sorted((v for v in vocab if v and v != "(NULL)" and not looks_like_host(v)),
                        key=lambda k: -vocab[k])
    rec.check("UI-01", "api", "领域词表中存在历史主机名污染（需前端兜底）", len(host_values) > 0,
              ">=1 hostname", f"{len(host_values)}: {host_values[:6]}")
    rec.check("UI-01", "api", "受控领域词表非空", len(controlled) >= 5, ">=5", f"{len(controlled)}")

    cards = api_get("/articles?size=200&sort=time")["items"]
    now = datetime.now(timezone.utc)

    def is_future(c):
        if (c.get("time_state") or "") == "FUTURE_DATE":
            return True
        p = c.get("published_at")
        if not p:
            return False
        try:
            return datetime.fromisoformat(p).replace(tzinfo=timezone.utc) > now
        except ValueError:
            return False

    future_n = sum(1 for c in cards if is_future(c))
    nobody_n = sum(1 for c in cards if (c.get("extraction_status") or "") != "ok")
    rec.check("UI-02", "api", "最新 200 条中存在需隐藏的条目（未来/无正文）", (future_n + nobody_n) > 0,
              ">0", f"future={future_n} nobody={nobody_n}")

    sa = api_get("/articles?size=200&sort=time&value_tier=S,A")["items"]
    target = next((c for c in sa if c.get("extraction_status") == "ok" and c.get("published_at") and not is_future(c)), None)
    if target is None:
        print("FATAL: 未找到可用于工作流的高价值一手材料")
        return 2
    tdetail = api_get("/articles/%d" % target["article_id"])
    body_len = len((tdetail.get("clean_content") or "").strip())
    rec.check("UI-04", "api", "工作流目标：近期 S/A 且正文可读", body_len >= 600,
              "clean_content>=600", f"#{target['article_id']} len={body_len} tier={target.get('value_tier')}")

    registry_target = None
    for aid in (2572, 2573, 2574, 2575, 2760, 1200):
        try:
            d = api_get("/articles/%d" % aid)
        except Exception:
            continue
        meta_reg = (d.get("source_metadata") or {}).get("registry_source_id") or d.get("registry_source_id")
        if meta_reg:
            registry_target = {"article_id": aid, "registry_source_id": meta_reg, "url": d.get("url")}
            break
    rec.check("UI-03", "api", "存在带 registry_source_id 的样本（用于出处跳转）", registry_target is not None,
              "found", registry_target)

    def expected_state(d: dict) -> str:
        """与前端 materialView.contentStateOf 同规则的 Python 镜像"""
        comp = (d.get("content_completeness") or "").strip().upper().replace("-", "_")
        if comp in ("FULL", "COMPLETE", "FULL_TEXT", "OK", "FULLTEXT"):
            return "FULL"
        if comp in ("SUMMARY_ONLY", "SUMMARY", "PARTIAL", "THIN", "EXCERPT", "SNIPPET"):
            return "SUMMARY_ONLY"
        if comp in ("MISSING", "NONE", "EMPTY", "FAILED", "ABSENT"):
            return "MISSING"
        ln = len((d.get("clean_content") or "").strip())
        status = (d.get("extraction_status") or "").lower()
        if ln == 0:
            return "MISSING"
        if ln < 600:
            return "SUMMARY_ONLY"
        return "SUMMARY_ONLY" if status == "failed" else "FULL"

    non_full = None
    for c in cards[:40]:
        try:
            d = api_get("/articles/%d" % c["article_id"])
        except Exception:  # noqa: BLE001
            continue
        st = expected_state(d)
        if st != "FULL":
            non_full = {"article_id": c["article_id"], "expected": st,
                        "extraction_status": d.get("extraction_status"),
                        "clean_len": len((d.get("clean_content") or "").strip())}
            break
    rec.check("UI-03", "api", "存在非完整原文样本（仅摘要/正文缺失）", non_full is not None, "found", non_full)

    results = {
        "generated_at": started.isoformat(),
        "base": BASE,
        "db": "data/runtime/v062_ui.db",
        "build": "frontend/dist (vite build)",
        "api_evidence": {
            "domain_vocab_total": len(vocab),
            "domain_hostname_values": host_values,
            "controlled_domains": controlled,
            "unknown_bucket_count": sum(v for k, v in vocab.items() if not k or k == "(NULL)" or looks_like_host(k)),
            "latest200_future": future_n,
            "latest200_not_ok_extraction": nobody_n,
            "workflow_target": {"article_id": target["article_id"], "clean_content_len": body_len,
                                "value_tier": target.get("value_tier"), "domain": target.get("domain")},
            "registry_sample": registry_target,
        },
        "checks": rec.items,
        "screenshots": rec.shots,
    }

    with sync_playwright() as p:
        browser = p.chromium.launch()

        # ---------------- 每组合（主题 × 分辨率）：正常 / 加载 / 空 / 失败态 ----------------
        for theme, w, h in COMBOS:
            print(f"\n== {theme} {w}x{h} ==")
            ctx = browser.new_context(viewport={"width": w, "height": h}, locale="zh-CN",
                                      timezone_id="Asia/Shanghai")
            ctx.add_init_script(
                "localStorage.setItem('iw-theme','%s'); localStorage.removeItem('iw-filters-latest');" % theme)

            # --- 正常态
            page = ctx.new_page()
            errs: list[str] = []
            page.on("pageerror", lambda e: errs.append(str(e)[:200]))
            page.goto(BASE + "/latest", wait_until="networkidle", timeout=60000)
            try:
                page.wait_for_selector('[data-testid="article-row"]', timeout=30000)
            except Exception:
                pass
            page.wait_for_timeout(600)
            body = page.inner_text("body")

            opts = page.eval_on_selector_all(
                '[data-testid="domain-select"] option',
                "els => els.map(e => ({v: e.value, t: (e.textContent||'').trim()}))")
            host_opts = [o for o in opts if looks_like_host(o["v"])]
            rec.check("UI-01", f"{theme}_{w}_normal", "领域菜单不含主机名", len(host_opts) == 0,
                      "0 hostname option", f"options={len(opts)} host={[o['v'] for o in host_opts]}")
            rec.check("UI-01", f"{theme}_{w}_normal", "领域菜单保留受控领域 + 未分类",
                      any(o["v"] == "__UNKNOWN__" for o in opts) and any(o["v"] == controlled[0] for o in opts),
                      "未分类 + 受控领域均存在", f"unknown_opt={'__UNKNOWN__' in [o['v'] for o in opts]}")

            rows = page.eval_on_selector_all(
                '[data-testid="article-row"]',
                "els => els.map(e => ({id: e.dataset.articleId, domain: e.dataset.domain, "
                "cs: e.dataset.contentState, ts: e.dataset.timeState}))")
            rec.check("UI-02", f"{theme}_{w}_normal", "默认视图有可读条目", len(rows) > 0, ">0", len(rows))
            rec.check("UI-02", f"{theme}_{w}_normal", "默认视图排除未来与正文缺失（仅摘要保留并标注）",
                      all(r["cs"] != "MISSING" for r in rows) and not any(r["ts"] == "FUTURE_DATE" for r in rows),
                      "ALL rows != MISSING & no FUTURE_DATE",
                      f"states={sorted({r['cs'] for r in rows})}")
            hidden_txt = page.inner_text('[data-testid="material-hidden-count"]') if page.query_selector(
                '[data-testid="material-hidden-count"]') else ""
            rec.check("UI-02", f"{theme}_{w}_normal", "存在隐藏计数与「显示全部材料」开关",
                      bool(page.query_selector('[data-testid="material-view-toggle"]')), "toggle present",
                      hidden_txt[:60])
            rec.check("UI-03", f"{theme}_{w}_normal", "列表条目显示正文三态标记",
                      page.query_selector('[data-testid="content-state"]') is not None, "chip present", "ok")
            leaks = [t for t in LEAK_TOKENS if t in body]
            rec.check("UI-04", f"{theme}_{w}_normal", "无前端渲染泄漏 / 无未捕获异常", not leaks and not errs,
                      "no leak, no pageerror", f"leaks={leaks} errs={errs[:2]}")
            ov = page.evaluate(
                "() => { const iw = window.innerWidth;"
                " const over = [...document.querySelectorAll('main *')].filter(e => {"
                "   const r = e.getBoundingClientRect();"
                "   return r.width > 0 && r.right > iw + 2; }).slice(0, 4)"
                "   .map(e => (e.tagName + '.' + String(e.className||'')).slice(0, 60));"
                " return { sw: document.documentElement.scrollWidth, iw, over }; }")
            rec.check("UI-04", f"{theme}_{w}_normal", "无横向溢出（1366/1920 均不出现横向滚动）",
                      ov["sw"] <= ov["iw"] + 2 and not ov["over"], "scrollWidth<=innerWidth",
                      f"sw={ov['sw']} iw={ov['iw']} over={ov['over'][:2]}")
            rec.shot(page, theme, w, "normal", "全球信息流 · 默认可读一手材料视图")
            page.close()

            # --- 加载态
            page = ctx.new_page()
            page.add_init_script(
                "const _f=window.fetch; window.fetch=async function(...a){const u=String(a[0]);"
                "if(u.indexOf('/api/v1/articles')>=0){await new Promise(r=>setTimeout(r,4500));}"
                "return _f.apply(this,a);};")
            page.goto(BASE + "/latest", wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(1500)
            loading_ok = page.query_selector('[class*="animate-pulse"]') is not None or "加载" in page.inner_text("body")
            rec.check("UI-04", f"{theme}_{w}_loading", "加载态呈现骨架/加载提示", loading_ok, "skeleton", loading_ok)
            rec.shot(page, theme, w, "loading", "加载态")
            page.close()

            # --- 空态
            page = ctx.new_page()
            page.goto(BASE + "/latest?q=zzqqxxjjnomatch", wait_until="networkidle", timeout=60000)
            page.wait_for_timeout(900)
            eb = page.inner_text("body")
            empty_ok = ("没有匹配该关键词的信息" in eb) or ("当前筛选条件下暂无条目" in eb)
            rec.check("UI-04", f"{theme}_{w}_empty", "空态给出明确说明与恢复动作", empty_ok, "empty-state text", empty_ok)
            rec.shot(page, theme, w, "empty", "空态（无匹配结果）")
            page.close()

            # --- 失败态
            page = ctx.new_page()
            page.route("**/api/v1/articles*", lambda route: route.abort())
            page.goto(BASE + "/latest", wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(1600)
            alert = page.query_selector('[role="alert"]')
            rec.check("UI-04", f"{theme}_{w}_error", "失败态显示错误横幅（可重试，不白屏）", alert is not None,
                      "role=alert", "present" if alert else "missing")
            rec.shot(page, theme, w, "error", "失败态（列表接口中断）")
            page.unroute("**/api/v1/articles*")
            page.close()
            ctx.close()

        # ---------------- 真实用户任务：找材料 → 打开原文 → 核对出处 → 写笔记 → 保存 → 刷新 ----------------
        workflow = {}
        for theme, w, h in (("light", 1366, 768), ("dark", 1920, 1080)):
            print(f"\n== 用户任务 {theme} {w}x{h} ==")
            ctx = browser.new_context(viewport={"width": w, "height": h}, locale="zh-CN",
                                      timezone_id="Asia/Shanghai")
            ctx.add_init_script(
                "localStorage.setItem('iw-theme','%s'); localStorage.removeItem('iw-filters-latest');" % theme)
            page = ctx.new_page()
            page.goto(BASE + "/latest?value_tier=S%2CA&since_hours=168", wait_until="networkidle", timeout=60000)
            try:
                page.wait_for_selector('[data-testid="article-row"]', timeout=30000)
            except Exception:
                pass
            page.wait_for_timeout(600)
            rows = page.eval_on_selector_all('[data-testid="article-row"]',
                                            "els => els.map(e => e.dataset.articleId)")
            rec.check("UI-04", f"{theme}_{w}_task", "① 工作台找到近 7 天高价值材料", len(rows) > 0, ">=1", len(rows))
            aid = int(rows[0]) if rows else target["article_id"]
            page.click('[data-testid="article-row"]')
            page.wait_for_selector('[data-testid="provenance-bar"]', timeout=30000)
            page.wait_for_timeout(500)
            cs = page.get_attribute(DET + ' [data-testid="content-state"]', "data-content-state")
            rec.check("UI-04", f"{theme}_{w}_task", "② 打开详情：正文三态标记为完整原文", cs == "FULL", "FULL", cs)
            href = page.get_attribute(DET + ' [data-testid="source-link"]', "href") or ""
            rec.check("UI-04", f"{theme}_{w}_task", "③ 核对出处：原始 URL 可见且可点",
                      href.startswith("http"), "http(s) url", href[:80])
            reg_el = page.query_selector(DET + ' [data-testid="registry-link"]')
            rec.check("UI-03", f"{theme}_{w}_task", "③ 出处一步可达（登记来源链接或明确说明缺失）",
                      reg_el is not None or page.query_selector(
                          DET + ' [data-testid="registry-link-missing"]') is not None,
                      "registry-link | explicit-missing", (reg_el.get_attribute("href") if reg_el else "missing-note"))
            page.click(DET + ' [data-testid="note-textarea"]')
            marker = f"UI验收笔记 {theme}-{w} {int(time.time())}"
            page.fill(DET + ' [data-testid="note-textarea"]', marker)
            page.click(DET + ' [data-testid="note-save"]')
            page.wait_for_timeout(1200)
            status = page.inner_text(DET + ' [data-testid="note-status"]')
            rec.check("UI-04", f"{theme}_{w}_task", "④ 写研究笔记并保存", "已保存" in status, "已保存", status[:60])
            rec.shot(page, theme, w, "note_saved", "阅读并保存研究笔记（刷新前）")
            page.reload(wait_until="networkidle")
            page.wait_for_selector(DET + ' [data-testid="note-textarea"]', timeout=30000)
            page.wait_for_timeout(800)
            value = page.input_value(DET + ' [data-testid="note-textarea"]')
            rec.check("UI-04", f"{theme}_{w}_task", "⑤ 刷新页面后笔记仍在", value.strip() == marker, marker, value[:80])
            rec.shot(page, theme, w, "note_reloaded", "刷新后笔记仍在（持久化）")
            try:
                note = api_get("/notes/%d" % aid)
                rec.check("UI-04", f"{theme}_{w}_task", "⑤b 服务端笔记库核对一致",
                          (note.get("content") or "").strip() == marker, marker, (note.get("content") or "")[:60])
            except Exception as e:  # noqa: BLE001
                rec.check("UI-04", f"{theme}_{w}_task", "⑤b 服务端笔记库核对一致", False, marker, str(e)[:80])
            if theme == "dark":
                page.close()
                ctx.close()
                continue
            # 详情页截图（浅色 1366）
            rec.shot(page, theme, w, "detail", "阅读器详情：正文三态 + 出处")
            page.close()
            ctx.close()

        # ---------------- UI-01 未分类筛选 + UI-02 显示全部材料（浅色 1366） ----------------
        print("\n== UI-01/UI-02 领域兜底与材料开关 ==")
        ctx = browser.new_context(viewport={"width": 1366, "height": 768}, locale="zh-CN",
                                  timezone_id="Asia/Shanghai")
        ctx.add_init_script("localStorage.setItem('iw-theme','light'); localStorage.removeItem('iw-filters-latest');")
        page = ctx.new_page()
        page.goto(BASE + "/latest", wait_until="networkidle", timeout=60000)
        page.wait_for_selector('[data-testid="article-row"]', timeout=30000)
        total_default = page.eval_on_selector_all('[data-testid="article-row"]', "els => els.length")
        page.check('[data-testid="material-view-toggle"]')
        page.wait_for_timeout(900)
        rows_all = page.eval_on_selector_all(
            '[data-testid="article-row"]',
            "els => els.map(e => ({id: e.dataset.articleId, domain: e.dataset.domain, cs: e.dataset.contentState}))")
        rec.check("UI-02", "light_1366_toggle", "开启「显示全部材料」后条目数只增不减（数据不删除）",
                  len(rows_all) >= total_default, f">={total_default}", len(rows_all))
        rec.check("UI-02", "light_1366_toggle", "全部材料里出现正文缺失条目（原本被隐藏）",
                  any(r["cs"] == "MISSING" for r in rows_all), ">=1 MISSING",
                  f"missing={sum(1 for r in rows_all if r['cs'] == 'MISSING')}")
        rec.shot(page, "light", 1366, "show_all", "开启「显示全部材料」后全部材料回来")

        page.select_option('[data-testid="domain-select"]', "__UNKNOWN__")
        page.wait_for_timeout(4500)
        rows_unknown = page.eval_on_selector_all(
            '[data-testid="article-row"]',
            "els => els.map(e => ({id: e.dataset.articleId, domain: e.dataset.domain}))")
        polluted = [r for r in rows_unknown if looks_like_host(r["domain"])]
        rec.check("UI-01", "light_1366_unknown", "选「未分类」可取到原先被主机名污染的文章",
                  len(rows_unknown) > 0 and len(polluted) > 0, ">=1 hostname row",
                  f"rows={len(rows_unknown)} polluted={len(polluted)} e.g. {[p['domain'] for p in polluted[:4]]}")
        rec.shot(page, "light", 1366, "domain_unknown", "「未分类」筛选：主机名兜底归类")

        first = controlled[0] if controlled else ""
        if first:
            page.select_option('[data-testid="domain-select"]', first)
            page.wait_for_timeout(3000)
            rows_ctrl = page.eval_on_selector_all('[data-testid="article-row"]',
                                                 "els => els.map(e => e.dataset.domain)")
            rec.check("UI-01", "light_1366_controlled", "受控领域筛选只返回该领域文章",
                      len(rows_ctrl) > 0 and all(d == first for d in rows_ctrl), f"domain={first}",
                      f"rows={len(rows_ctrl)} domains={sorted(set(rows_ctrl))}")
            rec.shot(page, "light", 1366, "domain_controlled", "受控领域筛选命中")

        # ---------------- UI-03 出处跳转注册中心 ----------------
        if registry_target:
            page.goto(BASE + "/article/%d" % registry_target["article_id"], wait_until="networkidle", timeout=60000)
            page.wait_for_selector(DET + ' [data-testid="registry-link"]', timeout=30000)
            before = page.get_attribute(DET + ' [data-testid="registry-link"]', "href")
            page.click(DET + ' [data-testid="registry-link"]')
            page.wait_for_timeout(2000)
            url = page.url
            rec.check("UI-03", "light_1366_registry", "registry_source_id 可跳注册中心详情",
                      registry_target["registry_source_id"] in url and "/sources/registry/" in url,
                      "/sources/registry/<id>", url[:110])
            rec.shot(page, "light", 1366, "registry", "从出处跳转到注册中心详情")
        page.close()

        # ---------------- UI-03 摘要条目不得配「完整正文」标题 ----------------
        if non_full is not None:
            page2 = ctx.new_page()
            page2.goto(BASE + "/article/%d" % non_full["article_id"], wait_until="networkidle", timeout=60000)
            page2.wait_for_timeout(1200)
            txt = page2.inner_text("body")
            state = page2.get_attribute(DET + ' [data-testid="content-state"]', "data-content-state")
            rec.check("UI-03", "light_1366_summary_only", "仅摘要/缺失条目不出现「完整正文」标题",
                      state != "FULL" and "完整正文" not in txt, "no 完整正文 heading",
                      f"state={state} expect={non_full['expected']} notice={'仅摘要' in txt or '正文暂未获取' in txt}")
            page2.close()
        ctx.close()
        browser.close()

    finished = datetime.now(timezone.utc)
    checks = rec.items
    failed = [c for c in checks if not c["passed"]]
    results.update({
        "finished_at": finished.isoformat(),
        "duration_sec": round((finished - started).total_seconds(), 1),
        "checks": checks,
        "screenshots": rec.shots,
        "totals": {"checks": len(checks), "passed": len(checks) - len(failed), "failed": len(failed)},
        "screenshot_count": len(rec.shots),
        "all_passed": not failed,
        "failures": [{"step": c["step"], "assertion": c["assertion"], "actual": c["actual"]} for c in failed],
    })
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nchecks=%d passed=%d failed=%d shots=%d" % (len(checks), len(checks) - len(failed), len(failed),
                                                        len(rec.shots)))
    print("written:", OUT)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
