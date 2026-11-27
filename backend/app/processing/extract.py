"""
extract.py —— 正文提取（v0.2.1：分层提取策略 + 质量判定）

分层顺序（按成本从低到高，逐层尝试并记录用了哪一层）：
  L1 feed_fulltext   feed/API 自带全文（content:encoded / 官方 API 全文）
  L2 jsonld          页面结构化元数据：JSON-LD articleBody / <article> / og:description
  L3 trafilatura     通用正文抽取（主力）
  L4 readability     自写 bs4 打分兜底（段落密度 + 链接密度 + class/id 关键词，剔除导航/页脚/广告）
  L5 site_selector   站点专用选择器（config/adapters/*.yaml 的 content_selector；没配就跳过）
  L6 pdf             公开 PDF 文本提取（环境有 pypdf/pdfminer/pdftotext 才启用，≤20MB、≤60s）
  L7 summary_fallback 官方摘要回退 → extraction_status='partial'
  L8 none            仅保留标题+链接 → extraction_status='failed'

质量判定：不只看字符数（见 text.quality_ok）；正文 < 200 字一律不得判 ok。
合规：不绕过付费墙/登录/验证码——探测到即 status='skipped'（不抓、不试其他路径）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import trafilatura

from .text import (clean_html_text, detect_access_barrier, detect_language,
                   extract_pdf_text, guess_meta, page_diagnose, parse_jsonld,
                   quality_ok, readability_extract, sanitize_html, strip_boilerplate,
                   structured_container_text)

PAYWALL_MARKERS = ("subscribe to read", "subscribers only", "subscriber-only",
                   "this content is for subscribers", "purchase this article",
                   "already a subscriber", "登录后阅读", "付费阅读", "订阅后可见")

# 正文分层标识（写进 source_metadata.extract_method / 报告统计）
LAYERS = ("feed_fulltext", "jsonld", "article_tag", "trafilatura", "readability",
          "site_selector", "pdf", "summary_fallback", "none", "blocked")

MIN_BODY_CHARS = 200          # 任务书：正文 < 200 字不得判 ok
FEED_MIN_CHARS = 200          # feed 全文的最小可信长度
MIN_FALLBACK_CHARS = 80       # 回退为 partial 的最小长度（低于此视为"什么都没拿到"）

_ADAPTERS_DIR = Path(__file__).resolve().parents[3] / "config" / "adapters"
_SELECTOR_CACHE: dict = {"mtime": None, "by_ep": {}, "by_domain": {}, "loaded": 0}


@dataclass
class ExtractResult:
    status: str                 # ok / partial / failed / skipped
    content: str = ""           # 纯文本正文
    html: str = ""              # 清洗后的 HTML（用于安全渲染）
    language: str | None = None
    title: str | None = None
    published_hint: str | None = None
    note: str | None = None
    method: str | None = None                                  # 新增：用了哪一层
    code: str | None = None                                    # 新增：机器可读原因码
    quality: list[str] = field(default_factory=list)           # 新增：质量不通过原因
    trace: list[dict] = field(default_factory=list)            # 新增：逐层尝试记录

    def as_metadata(self) -> dict:
        """写入 articles.source_metadata 的字段片段"""
        out: dict = {"extract_method": self.method or "none",
                     "extract_note": (self.note or "")[:300]}
        if self.code:
            out["extract_code"] = self.code
        if self.quality:
            out["extract_quality_reasons"] = self.quality[:5]
        if self.trace:
            out["extract_trace"] = self.trace[:8]
        return out


# --------------------------------------------------------------------------- #
# 站点专用选择器（L5）：读 config/adapters/*.yaml 的 content_selector
# --------------------------------------------------------------------------- #
def load_site_selectors(refresh: bool = False) -> dict:
    """加载站点正文选择器配置。没有 content_selector 的适配器直接跳过（返回空）。"""
    try:
        files = sorted(_ADAPTERS_DIR.glob("*.yaml"))
        mtime = max((f.stat().st_mtime for f in files), default=0)
    except OSError:
        return {"by_ep": {}, "by_domain": {}}
    if not refresh and _SELECTOR_CACHE["mtime"] == mtime:
        return _SELECTOR_CACHE
    by_ep: dict[str, str] = {}
    by_domain: dict[str, str] = {}
    loaded = 0
    try:
        import yaml  # 延迟导入：yaml 不是硬依赖
    except Exception:  # noqa: BLE001
        yaml = None
    for f in files:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        data = None
        if yaml is not None:
            try:
                data = yaml.safe_load(text)
            except Exception:  # noqa: BLE001
                data = None
        if not isinstance(data, dict):
            continue
        cfg = data.get("config") if isinstance(data.get("config"), dict) else {}
        sel = data.get("content_selector") or cfg.get("content_selector")
        if not sel or not isinstance(sel, str):
            continue
        loaded += 1
        if data.get("ep_id"):
            by_ep[str(data["ep_id"])] = sel
        dom = data.get("domain")
        if dom and "." in str(dom):
            by_domain[str(dom).lower().lstrip("www.")] = sel
        for u in (data.get("url"), data.get("source_url")):
            if u:
                h = urlparse(str(u)).hostname
                if h:
                    by_domain[h.lower().removeprefix("www.")] = sel
    _SELECTOR_CACHE.update(mtime=mtime, by_ep=by_ep, by_domain=by_domain, loaded=loaded)
    return _SELECTOR_CACHE


def site_selector_for(url: str | None, ep_id: str | None = None) -> str | None:
    cfg = load_site_selectors()
    if ep_id and ep_id in cfg["by_ep"]:
        return cfg["by_ep"][ep_id]
    host = (urlparse(url or "").hostname or "").lower().removeprefix("www.")
    if host:
        if host in cfg["by_domain"]:
            return cfg["by_domain"][host]
        base = ".".join(host.split(".")[-2:])
        if base in cfg["by_domain"]:
            return cfg["by_domain"][base]
    return None


# --------------------------------------------------------------------------- #
# 内部工具
# --------------------------------------------------------------------------- #
def _clean(text: str | None) -> str:
    return strip_boilerplate(clean_html_text(text or ""))


def _try_layer(layer: str, text: str | None, min_chars: int = MIN_BODY_CHARS,
               trace: list | None = None) -> tuple[bool, list[str]]:
    ok, reasons = quality_ok(text or "", min_chars=min_chars)
    if trace is not None:
        trace.append({"layer": layer, "chars": len(text or ""), "ok": ok,
                      "reasons": reasons[:3] or None})
    return ok, reasons


def _soup_article(html: str) -> tuple[str, str]:
    """L2b：<article> / <main> 结构化容器文本（先去噪再按段落取，避免把导航当正文）"""
    return structured_container_text(html)


def _trafilatura(html: str, url: str | None) -> tuple[str, str]:
    try:
        text = trafilatura.extract(html, include_comments=False, include_tables=True,
                                   include_formatting=True, favor_recall=True,
                                   deduplicate=True, url=url) or ""
        return _clean(text), ""
    except Exception as e:  # noqa: BLE001
        return "", "trafilatura 异常：%s" % str(e)[:120]


def _site_selector_text(html: str, selector: str) -> tuple[str, str]:
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "lxml")
        nodes = soup.select(selector)
        if not nodes:
            return "", "site_selector 未匹配到节点：%s" % selector[:60]
        txt = _clean("\n\n".join(n.get_text("\n", strip=True) for n in nodes[:5]))
        return txt, ""
    except Exception as e:  # noqa: BLE001
        return "", "site_selector 异常：%s" % str(e)[:100]


# --------------------------------------------------------------------------- #
# 对外接口（保持原有签名，供 collector_runner 使用）
# --------------------------------------------------------------------------- #
def from_feed_html(html: str, title_hint: str | None = None) -> ExtractResult:
    """L1：feed / API 自带全文"""
    text = _clean(html) if html else ""
    if not text:
        return ExtractResult(status="failed", note="feed 正文为空", method="none", code="no_feed_body")
    ok, reasons = quality_ok(text, min_chars=FEED_MIN_CHARS)
    if ok:
        return ExtractResult(status="ok", content=text, html=sanitize_html(html),
                             language=detect_language(text), title=title_hint,
                             note="来自 feed 全文", method="feed_fulltext", code="ok")
    if len(text) < FEED_MIN_CHARS:
        return ExtractResult(status="failed", note="feed 正文过短(%d字)" % len(text),
                             method="feed_fulltext", code="thin", quality=reasons)
    # 有一定长度但不达标 → 作为 partial 候选，同时允许上层继续抓原页
    return ExtractResult(status="partial", content=text, html=sanitize_html(html),
                         language=detect_language(text), title=title_hint,
                         note="feed 正文质量不足(%s)" % "；".join(reasons[:2]),
                         method="feed_fulltext", code="thin", quality=reasons)


def from_summary_only(summary: str, note: str = "仅有摘要/描述，正文缺失") -> ExtractResult:
    """L7：官方摘要回退（status=partial）"""
    text = _clean(summary)
    if not text:
        return ExtractResult(status="failed", note="无摘要也无正文", method="none", code="empty")
    return ExtractResult(status="partial", content=text, html="",
                         language=detect_language(text), note=note,
                         method="summary_fallback", code="summary_only")


def from_fetch_error(error_type: str, message: str = "") -> ExtractResult:
    """抓取失败（网络/DNS/超时/HTTP/过大/被安全策略拒绝）——与"解析失败"区分记录。"""
    return ExtractResult(status="failed", note="抓取原文失败[%s]：%s" % (error_type, message[:150]),
                         method="none", code="fetch_%s" % error_type.lower())


def from_webpage(url: str, html: str) -> ExtractResult:
    """从原始网页 HTML 提取正文（html 已由调用方抓取，便于测试与复用）。

    内部即 L2–L5 + L7 分层流程；需要 PDF 层请用 extract_article(pdf_bytes=...)。
    """
    return extract_article(url=url, html=html)


# --------------------------------------------------------------------------- #
# 分层主流程
# --------------------------------------------------------------------------- #
def extract_article(url: str = "", html: str | None = None, *,
                    feed_html: str | None = None,
                    fallback_summary: str | None = None,
                    title_hint: str | None = None,
                    pdf_bytes: bytes | None = None,
                    content_type: str | None = None,
                    ep_id: str | None = None,
                    dataset_like: bool = False,
                    min_chars: int = MIN_BODY_CHARS) -> ExtractResult:
    """按 L1→L8 顺序尝试提取，返回带 method/code/trace 的结果。

    参数：
      *_html / pdf_bytes   调用方负责抓取（fetcher 负责 SSRF 与限速）
      dataset_like         条目本身是数据集/统计记录页（没有 prose 全文）→ 即使拿到完整
                           记录描述也只能判 partial，避免"把记录页当全文"虚高完整率
    """
    trace: list[dict] = []
    candidates: list[tuple[str, str]] = []       # (layer, text) 有内容但未达全文标准
    passing: list[tuple[str, str]] = []          # (layer, text) 通过质量判定的候选（按层序）
    meta: dict = {}
    title = title_hint

    # ---- L1 feed/API 自带全文 ----
    if feed_html:
        feed_text = _clean(feed_html)
        if feed_text:
            ok, reasons = _try_layer("feed_fulltext", feed_text, min_chars, trace)
            if ok:
                return ExtractResult(status="ok", content=feed_text,
                                     html=sanitize_html(feed_html or ""),
                                     language=detect_language(feed_text), title=title,
                                     note="来自 feed/API 全文", method="feed_fulltext",
                                     code="ok", trace=trace)
            candidates.append(("feed_fulltext", feed_text))

    diag: dict = {}
    if html:
        diag = page_diagnose(html)
        meta = guess_meta(html)
        title = title or meta.get("title")
        # 合规：付费墙 / 登录 / 验证码 → skipped（不抓、不绕过）
        barrier = diag.get("barrier") or detect_access_barrier(html)
        if barrier:
            return ExtractResult(
                status="skipped", content="", html="", language=meta.get("lang"),
                title=title, note="命中访问限制(%s)，未做提取（不绕过）" % barrier,
                method="blocked", code="blocked_%s" % barrier, trace=trace)

        # ---- L2 结构化元数据：JSON-LD articleBody ----
        jl = parse_jsonld(html)
        jl_body = jl.get("body") or ""
        jl_desc = jl.get("description") or meta.get("description") or ""
        visible_len = max(1, diag.get("text_chars") or 0)
        # 防"摘要冒充全文"：太短、与 description 相同、或只占可见文本很小比例 → 不作为 ok
        jl_credible = bool(jl_body) and len(jl_body) >= max(MIN_BODY_CHARS, 400) and \
            len(jl_body) >= 0.25 * visible_len and jl_body.strip()[:200] != jl_desc.strip()[:200]
        jl_note = ""
        if jl_credible:
            ok, reasons = _try_layer("jsonld", jl_body, min_chars, trace)
            if ok:
                passing.append(("jsonld", jl_body))
            else:
                candidates.append(("jsonld", jl_body))
        else:
            jl_note = "无可用 articleBody" if not jl_body else "过短/疑似描述字段(%d字)" % len(jl_body)
            trace.append({"layer": "jsonld", "chars": len(jl_body), "ok": False,
                          "reasons": [jl_note]})

        # ---- L2b <article>/<main> 结构化容器 ----
        art, art_sel = _soup_article(html)
        if art:
            ok, reasons = _try_layer("article_tag", art, min_chars, trace)
            if ok:
                passing.append(("article_tag", art))
            else:
                candidates.append(("article_tag", art))
        else:
            trace.append({"layer": "article_tag", "chars": 0, "ok": False,
                          "reasons": ["无 article/main 容器"]})

        # ---- L3 trafilatura ----
        traf, traf_err = _trafilatura(html, url or None)
        if traf:
            ok, reasons = _try_layer("trafilatura", traf, min_chars, trace)
            if ok:
                passing.append(("trafilatura", traf))
            else:
                candidates.append(("trafilatura", traf))
        else:
            trace.append({"layer": "trafilatura", "chars": 0, "ok": False,
                          "reasons": [traf_err or "trafilatura 无输出"]})

        # ---- L4 自写 readability 兜底 ----
        rd_text, rd_meta = readability_extract(html, url or None)
        if rd_text:
            ok, reasons = _try_layer("readability", rd_text, min_chars, trace)
            if ok:
                passing.append(("readability", rd_text))
            else:
                candidates.append(("readability", rd_text))
        else:
            trace.append({"layer": "readability", "chars": 0, "ok": False,
                          "reasons": ["无候选正文块"]})

        # ---- L5 站点专用选择器 ----
        selector = site_selector_for(url, ep_id)
        if selector:
            sel_text, sel_err = _site_selector_text(html, selector)
            ok, reasons = _try_layer("site_selector", sel_text, min_chars, trace)
            if ok:
                passing.append(("site_selector", sel_text))
            elif sel_text:
                candidates.append(("site_selector", sel_text))
            if sel_err:
                trace.append({"layer": "site_selector", "chars": 0, "ok": False,
                              "reasons": [sel_err]})
        else:
            trace.append({"layer": "site_selector", "chars": 0, "ok": False,
                          "reasons": ["无 content_selector 配置（跳过）"]})

        # ---- 选择：各层按顺序尝试，取"通过质量判定且最长"的结果（避免上层容器截断）----
        if passing:
            best = passing[0]
            for layer, text in passing[1:]:
                if len(text) > len(best[1]) * 1.05:      # 长 5% 以上才换层
                    best = (layer, text)
            layer, text = best
            notes = {"jsonld": "JSON-LD articleBody",
                     "article_tag": "结构化容器 %s" % art_sel,
                     "trafilatura": "trafilatura 网页提取",
                     "readability": "readability 兜底(score=%s)" % rd_meta.get("score"),
                     "site_selector": "站点专用选择器 %s" % (selector or "")[:60]}
            if dataset_like:
                # 数据集/统计记录页：拿到的是记录描述，不是文章正文 → partial（不虚高 ok）
                return ExtractResult(status="partial", content=text, html="",
                                     language=meta.get("lang") or detect_language(text),
                                     title=title, published_hint=meta.get("published"),
                                     note="数据集/统计记录页(%s)，无 prose 全文，记录描述按 partial 处理"
                                          % layer,
                                     method=layer, code="dataset_record", trace=trace)
            return ExtractResult(status="ok", content=text, html="",
                                 language=(jl.get("lang") if layer == "jsonld" else None)
                                 or meta.get("lang") or detect_language(text),
                                 title=title or jl.get("title"),
                                 published_hint=jl.get("published") or meta.get("published"),
                                 note=notes.get(layer, layer), method=layer,
                                 code="ok", trace=trace)
    else:
        trace.append({"layer": "webpage", "chars": 0, "ok": False,
                      "reasons": ["无页面 HTML"]})

    # ---- L6 公开 PDF 文本 ----
    is_pdf_hint = bool(pdf_bytes) or (content_type or "").lower().startswith("application/pdf") \
        or (url or "").lower().split("?")[0].endswith(".pdf")
    if pdf_bytes:
        pdf_text, pdf_note = extract_pdf_text(pdf_bytes)
        if pdf_text:
            ok, reasons = _try_layer("pdf", pdf_text, min_chars, trace)
            if ok:
                return ExtractResult(status="ok", content=pdf_text, html="",
                                     language=detect_language(pdf_text), title=title,
                                     note=pdf_note, method="pdf", code="ok", trace=trace)
            candidates.append(("pdf", pdf_text))
        else:
            trace.append({"layer": "pdf", "chars": 0, "ok": False,
                          "reasons": [pdf_note or "pdf 无文本"]})
    elif is_pdf_hint:
        trace.append({"layer": "pdf", "chars": 0, "ok": False,
                      "reasons": ["PDF 需调用方传入字节流（未传入）"]})

    # ---- L7 官方摘要回退（取所有候选里最长的一份，但太碎的不算"有内容"）----
    pool = list(candidates)
    if fallback_summary:
        pool.append(("summary_fallback", _clean(fallback_summary)))
    if meta.get("description"):
        pool.append(("meta_description", _clean(meta["description"])))
    best_layer, best_text = "", ""
    for layer, text in pool:
        if len(text or "") > len(best_text):
            best_layer, best_text = layer, (text or "")
    if len(best_text) >= MIN_FALLBACK_CHARS:
        reasons = quality_ok(best_text, min_chars=min_chars)[1]
        return ExtractResult(status="partial", content=best_text, html="",
                             language=meta.get("lang") or detect_language(best_text),
                             title=title, published_hint=meta.get("published"),
                             note="回退到不完整正文(%s，%d字)：%s" % (
                                 best_layer, len(best_text), "；".join(reasons[:2]) or "未达全文标准"),
                             method="summary_fallback", code="partial_%s" % best_layer,
                             quality=reasons, trace=trace)

    # ---- L8 仅标题+链接 ----
    code = "empty"
    note = "无正文可用"
    if diag.get("js_shell") or diag.get("js_likely"):
        code = "js_shell"
        note = ("疑似动态渲染(JS)：静态 HTML 可见文本仅 %d 字（脚本 %d 个，文本占比 %.1f%%），"
                "需站点专用接口/适配器" % (diag.get("text_chars", 0), diag.get("script_count", 0),
                                  (diag.get("text_ratio") or 0) * 100))
    elif is_pdf_hint:
        code, note = "pdf_unsupported", "PDF 页面：环境无可用 PDF 提取后端或未取到字节流"
    elif html:
        code, note = "parse_fail", "页面已抓取但正文解析失败（%d 字节）" % len(html)
    return ExtractResult(status="failed", content="", html="", language=meta.get("lang"),
                         title=title, note=note, method="none", code=code, trace=trace)
