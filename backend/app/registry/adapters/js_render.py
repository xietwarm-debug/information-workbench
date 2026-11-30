"""
adapters/js_render.py —— Playwright 渲染适配器（**默认关闭**；全局门禁下沉到渲染器本身）

本仓库虚拟环境**没有** Playwright（实测 `import playwright` → ModuleNotFoundError），
而架构 §4.1 要求"js_render 默认 `enabled=False`，需显式开启"。因此本适配器：

- 未安装 Playwright → 直接返回 `reason_code="ADAPTER_REQUIRED"` + 明确的 note（装什么、怎么开）；
- 已安装但**全局总闸关闭** → `reason_code="JS_RENDER_DISABLED"`，**零导航**；
- 已安装但配置 `enabled != true` → 同样 `ADAPTER_REQUIRED`（不偷偷渲染）；
- 只有"装了 + 全局开启 + 显式开启"时才真的渲染，且渲染结果仍走 `adapters/html.py` 的正文瀑布。

**绝不伪造内容**：缺依赖时 items 恒为空，绝不返回"看起来像正文"的占位文本。

v0.6.2 Phase A 修复（独立审计 AUD-SEC-03）：

1. **全局门禁下沉**：`IW_REGISTRY_JS_RENDER` 的检查原先只在 `probe_service` 里做，
   于是 collect 路径仍会把 `http://127.0.0.1/private` 交给渲染器。现在检查下沉到
   **适配器公共入口**（`JsRenderAdapter._run`，probe/collect 共用）与**渲染器本身**
   （`render()`）——任何调用路径在开关为 false 时都零导航。
2. **子请求守卫接线**：`page.route("**/*")` 逐请求调用 `route_decision()` →
   `guards.route_guard()`（非 http(s)/`file:`/`data:`/`blob:` 一律拒绝；同源放行，跨源必须
   在白名单内；目标主机仍过 `fetch.assert_safe_url()`；子请求数受 `SubrequestBudget` 约束），
   放行的请求再做 `fetch.pin_url()` 记录"校验时解析出的 IP"。
   主文档导航**之前**先 `pin_url()` 过 SSRF（被拒则零导航）；主文档域名额外用
   Chromium `--host-resolver-rules=MAP <host> <ip>` 钉一次（尽力而为，失败则退回普通启动并留痕）。
3. **守卫未验证即拒绝（fail-closed）**：导航后若路由处理器一次都没被调用，
   说明拦截没有真正生效 → 丢弃渲染结果，返回 `JS_GUARD_UNVERIFIED`。

**残留风险（如实记录，未消除）**：Playwright/Chromium 的 socket 由浏览器自己建立，
本模块只能做到"导航前校验 + 逐子请求再校验"，无法像 `fetch` 那样把连接钉到已校验 IP，
所以 DNS rebinding 的 TOCTOU 窗口在渲染路径上只是被收窄。本 venv 未安装 Playwright，
上述守卫**无法**在真实浏览器里端到端验证，因此全局开关默认保持 false；
守卫与门禁的判定逻辑由 `backend/tests/test_v062_security.py` 用本地回环 URL 覆盖。
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass, field

from .base import Adapter, AdapterContext, AdapterResult, ErrorType
from .html import (MIN_USABLE_TEXT, collect_links, extract_content, extract_date,
                   _feeds_in_html)
from .. import guards
from ..fetch import UnsafeURLError, pin_url, sniff_format

# 渲染路径的原因码（都能被审计直接引用，不靠字符串拼）
JS_REASON_DISABLED = "JS_RENDER_DISABLED"
JS_REASON_GUARD_UNAVAILABLE = "JS_RENDER_GUARD_UNAVAILABLE"
JS_REASON_GUARD_UNVERIFIED = "JS_GUARD_UNVERIFIED"
JS_REASON_SSRF = "JS_RENDER_SSRF_BLOCKED"
JS_REASON_FAILED = "JS_RENDER_FAILED"

MAX_HTML_BYTES = 8 * 1024 * 1024          # 渲染产物的解析上限（防"渲染出 500MB DOM"）
DEFAULT_ALLOWED_HOSTS: tuple[str, ...] = ()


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
    # v0.6.2：门禁 / 守卫证据（全部进 AdapterResult.raw，可审计）
    reason_code: str | None = None
    navigations: int = 0
    subrequests: int = 0
    redirect_hops: int = 0
    blocked: list[dict] = field(default_factory=list)
    guard_installed: bool = False
    guard_verified: bool = False
    pinned_ip: str | None = None
    resolver_pinned: bool = False

    def as_dict(self) -> dict:
        return {"ok": self.ok, "reason_code": self.reason_code, "navigations": self.navigations,
                "subrequests": self.subrequests, "redirect_hops": self.redirect_hops,
                "blocked": self.blocked[:20], "guard_installed": self.guard_installed,
                "guard_verified": self.guard_verified, "pinned_ip": self.pinned_ip,
                "resolver_pinned": self.resolver_pinned,
                "error": (self.error or "")[:300]}


# ============================================================ 子请求守卫（判定，不依赖浏览器）
def route_decision(url: str, *, allowed_origin: str, budget: "guards.SubrequestBudget",
                   allowed_hosts=DEFAULT_ALLOWED_HOSTS) -> dict:
    """
    单个子请求（含重定向后的每一跳）的放行/拦截判定。

    两层：`guards.route_guard()`（协议 / 同源或白名单 / SSRF / 子请求预算）+
    `fetch.pin_url()`（复用**同一个** SSRF 入口，并记录"校验时解析出的 IP"）。
    返回值里的 `action` 只可能是 `guards.ACTION_ALLOW` 或 `guards.ACTION_ABORT`。
    """
    dec = dict(guards.route_guard(url, allowed_origin=allowed_origin, budget=budget,
                                  allowed_hosts=allowed_hosts))
    if dec.get("action") != guards.ACTION_ALLOW:
        return dec
    try:
        pin = pin_url(url)
    except UnsafeURLError as exc:
        return {"action": guards.ACTION_ABORT, "reason": guards.REASON_SSRF, "url": str(url),
                "detail": "pin_url: %s" % str(exc)[:200]}
    dec["pinned_ip"] = pin.ip
    dec["resolved_ips"] = list(pin.resolved)
    return dec


def render(url: str, *, timeout_ms: int = 20000, user_agent: str | None = None,
           wait_until: str = "networkidle", allowed_hosts=DEFAULT_ALLOWED_HOSTS,
           max_subrequests: int | None = None, pin_host: bool = True) -> RenderOutcome:
    """
    用 Playwright 渲染一次（只在真的安装了 Playwright 且全局开关打开时才会导航）。

    门禁顺序（**不得调整**）：
      1. 全局开关（`IW_REGISTRY_JS_RENDER`）→ 关闭即零导航返回 `JS_RENDER_DISABLED`；
      2. 运行时（Playwright）是否存在；
      3. 主文档 SSRF 校验 + 钉扎（`fetch.pin_url()`）→ 拒绝即零导航；
      4. 装守卫 → 导航 → 守卫必须被真实调用过，否则丢弃结果（`JS_GUARD_UNVERIFIED`）。
    """
    if not guards.js_render_enabled():
        return RenderOutcome(
            False, reason_code=JS_REASON_DISABLED, navigations=0, subrequests=0,
            error="Playwright 渲染总开关关闭（IW_REGISTRY_JS_RENDER=false）：零导航，未渲染任何页面")
    if not playwright_available():
        return RenderOutcome(False, reason_code="ADAPTER_REQUIRED", navigations=0,
                             error="playwright 未安装")
    try:
        pin = pin_url(url)
    except UnsafeURLError as exc:
        return RenderOutcome(False, reason_code=JS_REASON_SSRF, navigations=0,
                             error="主文档未通过 SSRF 校验：%s" % str(exc)[:200])
    try:
        return _launch_and_render(url, pin=pin, timeout_ms=timeout_ms, user_agent=user_agent,
                                  wait_until=wait_until, allowed_hosts=tuple(allowed_hosts or ()),
                                  max_subrequests=max_subrequests, pin_host=pin_host)
    except Exception as exc:  # noqa: BLE001 - 浏览器/守卫不可用一律 fail-closed
        return RenderOutcome(False, reason_code=JS_REASON_GUARD_UNAVAILABLE, navigations=0,
                             error="%s: %s" % (type(exc).__name__, str(exc)[:200]))


def _launch_and_render(url: str, *, pin, timeout_ms: int, user_agent: str | None,
                       wait_until: str, allowed_hosts: tuple[str, ...],
                       max_subrequests: int | None, pin_host: bool = True) -> RenderOutcome:
    """真正的浏览器操作（单独成函数，便于在无 Playwright 的环境里用桩验证门禁顺序）。"""
    from playwright.sync_api import sync_playwright

    origin = "%s://%s" % (pin.scheme, pin.host_header)     # host_header 含端口 → 同源判定正确
    budget = guards.SubrequestBudget(max_subrequests)
    state: dict = {"calls": 0, "blocked": [], "hops": 0}
    out = RenderOutcome(False, pinned_ip=pin.ip)
    rules = "--host-resolver-rules=MAP %s %s" % (pin.host, pin.ip) if pin_host else None
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True, args=[rules] if rules else None)
            out.resolver_pinned = bool(rules)
        except Exception:                     # noqa: BLE001 - 钉扎参数不被接受时退回普通启动
            browser = p.chromium.launch(headless=True)
            out.resolver_pinned = False
        try:
            page = browser.new_page(user_agent=user_agent)

            def _handler(*args):              # sync API: (route, request)；兼容只传 route
                route = args[0] if args else None
                request = args[1] if len(args) > 1 else getattr(route, "request", None)
                target = str(getattr(request, "url", "") or "")
                state["calls"] += 1
                if getattr(request, "redirected_from", None):
                    state["hops"] += 1
                decision = route_decision(target, allowed_origin=origin, budget=budget,
                                          allowed_hosts=allowed_hosts)
                if decision.get("action") != guards.ACTION_ALLOW:
                    state["blocked"].append({"url": target, "reason": decision.get("reason"),
                                             "detail": (decision.get("detail") or "")[:200]})
                    route.abort()
                    return
                route.continue_()

            page.route("**/*", _handler)
            out.guard_installed = True
            out.navigations = 1
            page.goto(url, timeout=timeout_ms, wait_until=wait_until)
            html = page.content()
        finally:
            browser.close()

    out.subrequests = int(state["calls"])
    out.redirect_hops = int(state["hops"])
    out.blocked = list(state["blocked"])
    if out.subrequests < 1:
        # 守卫没被调用过 = 拦截能力未经证实 → 不许把这次导航的内容当结果（fail-closed）
        out.ok = False
        out.reason_code = JS_REASON_GUARD_UNVERIFIED
        out.error = "子请求守卫未被调用（page.route 未生效），已丢弃渲染结果"
        return out
    raw = html.encode("utf-8", "replace")
    if len(raw) > MAX_HTML_BYTES:
        html = raw[:MAX_HTML_BYTES].decode("utf-8", "replace")
    out.ok = True
    out.guard_verified = True
    out.html = html
    return out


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
        # 审计 AUD-SEC-03：collect 与 probe 走**同一个**入口，因此全局门禁对两条路径都生效。
        return self._run(ctx)

    # ---- 结果构造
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

    def _blocked(self, ctx: AdapterContext, *, code: str, why: str) -> AdapterResult:
        """门禁/守卫拒绝：**零导航**、零请求入账，原因码直接可审计。"""
        res = AdapterResult(ok=False, items=[], error_type=ErrorType.ADAPTER.value,
                            error_message=why, reason_code=code,
                            requests_used=ctx.budget.used,
                            levels={"sample_obtained": False, "sample_parsed": False},
                            raw={"runtime_available": playwright_available(),
                                 "js_render": {"enabled": guards.js_render_enabled(),
                                               "routed": False, "navigations": 0,
                                               "subrequests": 0}})
        res.note = why
        res.add_issue(code, severity="warning", field_="adapter", message=why[:500])
        return res

    def _run(self, ctx: AdapterContext) -> AdapterResult:
        # 1) 运行时缺失（诚实降级，并且**优先**上报依赖事实）
        if not playwright_available():
            return self._unavailable(
                ctx, "js_render 需要 Playwright，但当前运行时未安装（pip install playwright && "
                     "playwright install chromium）；本适配器不会伪造渲染结果，"
                     "建议改用 sitemap/html_list/官方 API")
        # 2) 全局门禁（v0.6.2 下沉到适配器入口）：关闭时零导航，probe 与 collect 都拦
        if not guards.js_render_enabled():
            return self._blocked(
                ctx, code=JS_REASON_DISABLED,
                why="Playwright 渲染总开关关闭（IW_REGISTRY_JS_RENDER=false）："
                    "本适配器不发起任何导航，也不把'没渲染'当成功")
        # 3) 局部配置
        if not bool(ctx.cfg("enabled", False)):
            return self._unavailable(
                ctx, "Playwright 已安装但 js_render 未开启（adapter_config.enabled=true 才渲染；"
                     "架构默认关闭以避免每源一个浏览器实例）")
        # 4) 渲染也需要过预算：1 次请求（渲染出的 HTML 内不再二次抓取）
        try:
            ctx.budget.take(1)
        except Exception as exc:  # noqa: BLE001
            return self._unavailable(ctx, "请求预算耗尽：%s" % exc)

        out = render(ctx.endpoint_url,
                     timeout_ms=int(ctx.cfg("timeout_ms", 20000) or 20000),
                     user_agent=getattr(ctx.http, "ua", None) if ctx.http else None,
                     allowed_hosts=tuple(ctx.cfg("allowed_hosts", ()) or ()),
                     max_subrequests=ctx.cfg("max_subrequests", None))
        if not out.ok:
            res = self._blocked(ctx, code=out.reason_code or JS_REASON_FAILED,
                                why="渲染未完成：%s" % (out.error or "unknown"))
            res.raw["js_render"] = out.as_dict()
            return res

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
            raw={"rendered": True, "js_guard": out.as_dict(),
                 "extract": {"adapter": ext["adapter"], "attempts": ext["attempts"]},
                 "list_quality": {"links": len(links), "dated_links": len(dated),
                                  "best_text_len": best_len},
                 "date": extract_date(out.html, ctx.endpoint_url),
                 "discovered_feeds": _feeds_in_html(out.html.encode("utf-8", "replace"))})
        res.text_chars = best_len
        res.sample_count = len(links)
        res.date_available = bool(res.raw["date"].get("date"))
        res.date_source = res.raw["date"].get("source")
        res.detail_url = links[0]["url"] if links else None
        res.note = ("Playwright 渲染完成：正文 %d 字符，链接 %d；守卫拦截 %d 个子请求"
                    % (best_len, len(links), len(out.blocked)))
        return res


ADAPTER = JsRenderAdapter()
