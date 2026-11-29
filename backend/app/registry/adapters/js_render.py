"""
adapters/js_render.py —— Playwright 渲染适配器（默认关闭，缺依赖时诚实降级）

本仓库虚拟环境**没有** Playwright（实测 `import playwright` → ModuleNotFoundError），
而架构 §4.1 要求"js_render 默认 `enabled=False`，需显式开启"。因此本适配器：

- 未安装 Playwright → 直接返回 `reason_code="ADAPTER_REQUIRED"` + 明确的 note（装什么、怎么开）；
- 已安装但配置 `enabled != true` → 同样 `ADAPTER_REQUIRED`（不偷偷渲染）；
- 只有"装了 + 显式开启"时才真的渲染，且渲染结果仍走 `adapters/html.py` 的正文瀑布。

**绝不伪造内容**：缺依赖时 items 恒为空，绝不返回"看起来像正文"的占位文本。
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass

from .base import Adapter, AdapterContext, AdapterResult, ErrorType
from .html import (MIN_USABLE_TEXT, collect_links, extract_content, extract_date,
                   _feeds_in_html)
from ..fetch import sniff_format


def playwright_available() -> bool:
    try:
        importlib.import_module("playwright.sync_api")
        return True
    except Exception:  # noqa: BLE001
        return False


@dataclass
class RenderOutcome:
    ok: bool
    html: str = ""
    error: str | None = None
    elapsed_ms: int = 0


def render(url: str, *, timeout_ms: int = 20000, user_agent: str | None = None,
           wait_until: str = "networkidle") -> RenderOutcome:
    """
    用 Playwright 渲染一次（只在真的安装了 Playwright 时被调用）。

    注意：渲染前仍然由调用方（`probe_service` / 调度器）做 SSRF 校验；
    这里不再重复校验，避免"两套 SSRF 实现漂移"——SSRF 只有一个入口 `fetch.assert_safe_url`。
    """
    if not playwright_available():
        return RenderOutcome(False, error="playwright 未安装")
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # noqa: BLE001
        return RenderOutcome(False, error="导入失败：%s" % exc)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(user_agent=user_agent)
                page.goto(url, timeout=timeout_ms, wait_until=wait_until)
                html = page.content()
            finally:
                browser.close()
        return RenderOutcome(True, html=html)
    except Exception as exc:  # noqa: BLE001
        return RenderOutcome(False, error="%s: %s" % (type(exc).__name__, str(exc)[:200]))


class JsRenderAdapter(Adapter):
    kind = "js_render"
    adapter_name = "playwright_render"
    degradation_path = "js_render_to_html_list"
    default_config = {"enabled": False, "timeout_ms": 20000}

    @property
    def runtime_available(self) -> bool:  # type: ignore[override]
        return playwright_available()

    def probe(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    def collect(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    def _unavailable(self, ctx: AdapterContext, why: str) -> AdapterResult:
        res = AdapterResult(ok=False, items=[], error_type=ErrorType.ADAPTER.value,
                            error_message=why, reason_code="ADAPTER_REQUIRED",
                            requests_used=ctx.budget.used,
                            levels={"sample_obtained": False, "sample_parsed": False},
                            raw={"runtime_available": False,
                                 "capabilities": {"playwright": playwright_available()}})
        res.note = why
        res.add_issue("ADAPTER_REQUIRED", severity="error", field_="adapter",
                      message=why[:500])
        return res

    def _run(self, ctx: AdapterContext) -> AdapterResult:
        if not playwright_available():
            return self._unavailable(
                ctx, "js_render 需要 Playwright，但当前运行时未安装（pip install playwright && "
                     "playwright install chromium）；本适配器不会伪造渲染结果，"
                     "建议改用 sitemap/html_list/官方 API")
        if not bool(ctx.cfg("enabled", False)):
            return self._unavailable(
                ctx, "Playwright 已安装但 js_render 未开启（adapter_config.enabled=true 才渲染；"
                     "架构默认关闭以避免每源一个浏览器实例）")
        # 渲染也需要过预算：1 次请求（渲染出的 HTML 内不再二次抓取）
        try:
            ctx.budget.take(1)
        except Exception as exc:  # noqa: BLE001
            return self._unavailable(ctx, "请求预算耗尽：%s" % exc)

        out = render(ctx.endpoint_url, timeout_ms=int(ctx.cfg("timeout_ms", 20000) or 20000),
                     user_agent=getattr(ctx.http, "ua", None) if ctx.http else None)
        if not out.ok:
            return self._unavailable(ctx, "渲染失败：%s" % (out.error or "unknown"))

        det = sniff_format(out.html.encode("utf-8", "replace"), "text/html; charset=utf-8")
        ext = extract_content(out.html, ctx.endpoint_url, config=ctx.config)
        links = collect_links(out.html, ctx.endpoint_url,
                              limit=max(10, int(ctx.max_items)))
        dated = [l for l in links if l.get("date")]
        best_len = len(ext["text"])
        res = AdapterResult(
            ok=True, items=[], http_status=200, requests_used=ctx.budget.used,
            elapsed_ms=out.elapsed_ms, bytes_received=len(out.html),
            observed_format=det.fmt, final_url=ctx.endpoint_url,
            levels={"sample_obtained": bool(links) or best_len > 0,
                    "sample_parsed": best_len >= MIN_USABLE_TEXT},
            raw={"rendered": True, "extract": {"adapter": ext["adapter"],
                                               "attempts": ext["attempts"]},
                 "list_quality": {"links": len(links), "dated_links": len(dated),
                                  "best_text_len": best_len},
                 "date": extract_date(out.html, ctx.endpoint_url),
                 "discovered_feeds": _feeds_in_html(out.html.encode("utf-8", "replace"))})
        res.text_chars = best_len
        res.sample_count = len(links)
        res.date_available = bool(res.raw["date"].get("date"))
        res.date_source = res.raw["date"].get("source")
        res.detail_url = links[0]["url"] if links else None
        res.note = "Playwright 渲染完成：正文 %d 字符，链接 %d" % (best_len, len(links))
        return res


ADAPTER = JsRenderAdapter()
