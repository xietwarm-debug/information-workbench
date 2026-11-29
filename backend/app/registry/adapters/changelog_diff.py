"""
adapters/changelog_diff.py —— 官方更新日志/发布说明的"变化检测"适配器

目标场景（Gemini 交付表里 18 个源）：
`content_types=changelog|release_notes|api_updates` + `collection_methods=HTML_MONITOR`，
入口是 `developers.openai.com/api/docs/changelog`、`api-docs.deepseek.com/updates/` 这类
**没有 feed、也没有 API** 的文档页。用通用 HTML 列表适配器只能得到一堆导航链接，
既判断不了"有没有更新"，也回答不了"更新了什么"。

语义（三步，缺一步这个适配器就没有价值）：
  1. 抓取 → 抽正文（**复用 `html` 适配器的提取瀑布**，不另造第二套）；
  2. 规范化 → 内容指纹（`exact_hash` + 行级哈希；算法与 `se_v06/fingerprint.py` 等价，
     但**不 import research 目录**，避免生产代码依赖研究目录结构）；
  3. 与"上次指纹"比较：**只在变化时产出 1 条变更记录**（新增/删除行摘要、字符增量、
     变更点前后的行片段），没变化就返回 `not_modified=True` + `note="unchanged"` 的空结果。

状态只走 `AdapterContext.cursor`（字符串），**不写库**。cursor 容量按生产列约束设计：
`registry_sources.cursor` 是 `String(300)`，所以游标是"顶部窗口"形式（哈希 + 前若干行文本），
并在文档里说清两条代价（实测）：
  1. **窗口之外的移动无法逐行归因**，只能看 `chars_delta` / `nlines_delta`；
  2. 窗口里的**行文本会被截断**（实测容量下约 20 字符/行），所以 added/removed 摘要是前缀级，
     不是整行——需要整行就用 `html_detail` 降级路径直接存快照。
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone

from ...collectors.base import CollectedItem
from .base import (Adapter, AdapterContext, AdapterResult, ErrorType, detect_encoding_or_text,
                   fetch_once, not_modified_result)

MAX_CURSOR_CHARS = 280          # 生产列 String(300)，留 20 字符余量
# 游标形态的**优先顺序**：先保"带文本的行数 × 文本长度"的平衡，再退到只有哈希。
# 为什么不让循环自动挑最大窗口：窗口 40 行但文本为空时，diff 只能说"某行变了"，
# 拿不到"更新了什么"——那正是这个适配器存在的理由。
CURSOR_PLANS = ((6, 28), (6, 20), (5, 24), (8, 16), (10, 14), (12, 12), (16, 10),
                (20, 8), (24, 6), (40, 0), (10, 4), (2, 0))
DEFAULT_MAX_LINES = 400

WS_RE = re.compile(r"\s+")
PUNCT_RE = re.compile(r"[\u3000-\u303f\uff00-\uffef!-/:-@\[-`{-~]+")


# ================================================================ 指纹（与 se_v06/fingerprint.py 等价）
def normalize_text(text: str) -> str:
    """NFKC → 标点归一为空格 → 折叠空白 → 小写（逐字对齐 se_v06.fingerprint.normalize_text）。"""
    t = unicodedata.normalize("NFKC", text or "")
    t = PUNCT_RE.sub(" ", t)
    t = WS_RE.sub(" ", t)
    return t.strip().lower()


def exact_hash(text: str) -> str:
    """规范化文本的 SHA-256（同一材料判定）。"""
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def line_hash(line: str) -> str:
    """行级指纹（8 字节 blake2b 十六进制）：既能做集合比对，也不占游标体积。"""
    norm = WS_RE.sub(" ", (line or "").strip()).lower()
    return hashlib.blake2b(norm.encode("utf-8"), digest_size=4).hexdigest()


def content_digest_for_change(text: str) -> dict:
    """变化检测摘要（字符数 + 精确哈希），与 se_v06 的 `content_digest_for_change` 同口径。"""
    norm = normalize_text(text)
    return {"chars": len(norm), "exact_hash": hashlib.sha256(norm.encode("utf-8")).hexdigest()}


# ================================================================ 游标（≤280 字符）
def build_cursor(lines: list[tuple[str, str]], *, full_hash: str, chars: int,
                 seen_at: str | None = None) -> str:
    """
    构造"顶部窗口"游标：`{"v":1,"h":<hash16>,"c":chars,"n":lines,"w":[[hash,text],…]}`。

    先试大窗口，序列化后超过 `MAX_CURSOR_CHARS` 就依次缩短文本、再减少行数；
    实在放不下就退化成"只有哈希"的形态（此时删除行只能报哈希，不能报文本）。
    """
    for window, text_len in CURSOR_PLANS:
        subset = [[h, (t[:text_len] if text_len else "")] for h, t in lines[:window]]
        payload = {"v": 1, "h": full_hash[:16], "c": int(chars), "n": len(lines), "w": subset}
        blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        if len(blob) > MAX_CURSOR_CHARS:
            continue
        if seen_at:                     # 有余量才放"上次见到的时间"，它只是辅助信息
            with_at = json.dumps(dict(payload, at=seen_at[:19]), ensure_ascii=False,
                                 separators=(",", ":"))
            if len(with_at) <= MAX_CURSOR_CHARS:
                return with_at
        return blob
    minimal = json.dumps({"v": 1, "h": full_hash[:16], "c": int(chars), "n": len(lines),
                          "w": []}, ensure_ascii=False, separators=(",", ":"))
    return minimal[:MAX_CURSOR_CHARS]


def parse_cursor(cursor: str | None) -> dict | None:
    """解析游标；兼容"裸哈希"旧形态（此时只剩内容变更判定，没有行级 diff）。"""
    if not cursor:
        return None
    text = str(cursor).strip()
    if not text:
        return None
    try:
        doc = json.loads(text)
    except Exception:  # noqa: BLE001 —— 旧格式/被截断的游标都当"无可用状态"
        if re.fullmatch(r"[0-9a-fA-F]{8,64}", text):
            return {"v": 0, "h": text[:16], "c": None, "n": None, "w": []}
        return None
    if not isinstance(doc, dict) or "h" not in doc:
        return None
    window = doc.get("w") or []
    clean: list[tuple[str, str]] = []
    for pair in window:
        if isinstance(pair, (list, tuple)) and pair:
            clean.append((str(pair[0]), str(pair[1]) if len(pair) > 1 else ""))
    return {"v": int(doc.get("v") or 1), "h": str(doc.get("h")),
            "c": doc.get("c"), "n": doc.get("n"), "w": clean}


# ================================================================ 文本 → 行
def normalize_lines(text: str, *, max_lines: int = DEFAULT_MAX_LINES) -> list[str]:
    """抽出的正文 → 归一化行序列（去空行、折叠空白、去掉相邻重复行）。"""
    out: list[str] = []
    for raw in (text or "").splitlines():
        line = WS_RE.sub(" ", raw).strip()
        if not line:
            continue
        if out and out[-1] == line:          # 相邻重复（列表页/表格常出现）
            continue
        out.append(line)
        if len(out) >= max_lines:
            break
    return out


def compute_diff(prev: dict | None, lines: list[str], *, chars: int,
                 full_hash: str, excerpt_lines: int = 5) -> dict:
    """
    比较"上次游标 ↔ 本次行序列"，返回 diff 事实（纯函数，便于离线测试）。

    `changed=False` 的唯一判据是精确哈希相等——**不改用字符数近似**，
    否则"改了一个字"（字符数不变）会被漏掉。
    """
    hashed = [(line_hash(line), line) for line in lines]
    new_hashes = {h for h, _ in hashed}
    prev_window = list(prev.get("w") or []) if prev else []
    prev_hashes = {h for h, _ in prev_window}
    first_change = None
    added: list[tuple[str, str]] = []
    removed: list[tuple[str, str]] = []
    mode = "baseline"

    if prev is not None:
        if prev.get("h") and prev["h"] == full_hash[:16]:
            return {"changed": False, "mode": "unchanged", "added": [], "removed": [],
                    "added_count": 0, "removed_count": 0,
                    "chars_before": prev.get("c"), "chars_after": chars,
                    "chars_delta": (chars - int(prev["c"])) if prev.get("c") is not None else None,
                    "lines_before": prev.get("n"), "lines_after": len(lines),
                    "digest_before": prev.get("h"), "digest_after": full_hash[:16],
                    "first_change_line": None, "window": len(prev_window),
                    "before_excerpt": [t for _h, t in prev_window[:excerpt_lines]],
                    "after_excerpt": [t for _h, t in hashed[:excerpt_lines]]}
        if prev_window:
            mode = "window"
            window = min(len(prev_window), len(hashed))
            for i in range(window):
                if hashed[i][0] != prev_window[i][0]:
                    first_change = i
                    break
            if first_change is None and len(hashed) != len(prev_window):
                first_change = window
            added = [pair for pair in hashed[:window] if pair[0] not in prev_hashes]
            removed = [pair for pair in prev_window if pair[0] not in new_hashes]
        else:
            mode = "digest_only"          # 旧游标没有窗口：只能报"变了"，加上顶部若干行
            added = hashed[:excerpt_lines]
    else:
        added = hashed                   # 首抓：整页即"新增"，同时作为后续比较的基线
        first_change = 0

    chars_before = prev.get("c") if prev else None
    window_len = len(prev_window) if prev_window else len(hashed)
    return {
        "changed": True, "mode": mode,
        "added": added, "removed": removed,
        "added_count": len(added), "removed_count": len(removed),
        "chars_before": chars_before, "chars_after": chars,
        "chars_delta": (chars - int(chars_before)) if chars_before is not None else chars,
        "lines_before": (prev.get("n") if prev else 0), "lines_after": len(lines),
        "digest_before": (prev.get("h") if prev else None), "digest_after": full_hash[:16],
        "first_change_line": first_change, "window": window_len,
        "before_excerpt": [t for _h, t in prev_window[:excerpt_lines]],
        "after_excerpt": [t for _h, t in hashed[:excerpt_lines]],
    }


# ================================================================ 适配器
class ChangelogDiffAdapter(Adapter):
    """
    更新日志变化检测。配置：`{"min_chars": 120, "max_lines": 400, "excerpt_lines": 5,
    "selectors": ["main article"]}`（`selectors` 直接透传给 html 提取瀑布的站点选择器层）。

    判定口径：
      * `sample_obtained` = 正文抽出来了（≥1 行）；
      * `sample_parsed`   = 正文 ≥ `min_chars`（比"有正文"严，避免把骨架页判成功）；
      * 内容没变 → `ok=True, items=[], not_modified=True, note="unchanged"`，
        但**仍记为 sample_obtained/sample_parsed=True**——我们确实取到并解析了这一页，
        只是内容没变。若像 304 那样把两者置 False，健康层会把"监控正常"误判成条目塌陷。

    游标接线（现状）：调度路径 `scheduler/registry_runner.py:114/127` 已经
    "传 `row.cursor` 进去、把 `result.cursor[:300]` 写回"，与本适配器的 ≤280 字符设计对齐；
    手动 `probe_service.probe_source` 不传 cursor（探测只回答"能不能采"），
    所以手动探测总是产出"基线"记录——这是刻意的，不是遗漏。
    另外条目 `guid = "changelog:<内容哈希>"`：即使游标丢失导致重复产出基线，
    同一内容也只会得到同一个 guid，落库侧可据此去重。
    """
    kind = "changelog_diff"
    adapter_name = "changelog_diff"
    degradation_path = "changelog_diff_to_html_detail"
    default_config = {"min_chars": 120, "max_lines": DEFAULT_MAX_LINES,
                      "excerpt_lines": 5, "selectors": []}

    def probe(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    def collect(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    # ------------------------------------------------------------------ 内部
    def _cfg(self, ctx: AdapterContext) -> dict:
        cfg = dict(self.default_config)
        cfg.update({k: v for k, v in (ctx.config or {}).items() if v is not None})
        return cfg

    def _run(self, ctx: AdapterContext) -> AdapterResult:
        from .html import decode_html_bytes, extract_content, extract_date  # 复用提取瀑布

        cfg = self._cfg(ctx)
        out, early = fetch_once(ctx, accept="text/html;q=0.9, text/plain;q=0.8, */*;q=0.5",
                                etag=ctx.etag, last_modified=ctx.last_modified)
        if early is not None:
            return early
        if out.not_modified:
            return not_modified_result(ctx, out)

        det = detect_encoding_or_text(out.content, out.content_type)
        html, enc, decode_chain = decode_html_bytes(out.content, out.content_type)
        ext = extract_content(html, ctx.endpoint_url, config=cfg)
        text = ext.get("text") or ""
        lines = normalize_lines(text, max_lines=int(cfg.get("max_lines") or DEFAULT_MAX_LINES))
        full = content_digest_for_change(text)
        prev = parse_cursor(ctx.cursor)
        diff = compute_diff(prev, lines, chars=full["chars"], full_hash=full["exact_hash"],
                            excerpt_lines=int(cfg.get("excerpt_lines") or 5))
        date_info = extract_date(html, ctx.endpoint_url)
        now = (ctx.now or datetime.now(timezone.utc))
        seen_at = (now if now.tzinfo else now.replace(tzinfo=timezone.utc)).isoformat()

        res = AdapterResult(ok=True, items=[], http_status=out.status, etag=out.etag,
                            last_modified=out.last_modified, requests_used=ctx.budget.used,
                            elapsed_ms=out.total_ms, bytes_received=out.bytes_received,
                            observed_format=det.fmt, final_url=out.final_url,
                            content_type=out.content_type, encoding=enc,
                            truncated=out.truncated,
                            levels={"sample_obtained": False, "sample_parsed": False},
                            raw={"detect": det.as_dict(), "decode_chain": decode_chain,
                                 "extract": {"adapter": ext.get("adapter"),
                                             "attempts": ext.get("attempts"),
                                             "metrics": ext.get("metrics") or {}},
                                 "date": date_info,
                                 "changelog": {"changed": diff["changed"], "mode": diff["mode"],
                                               "chars": full["chars"], "lines": len(lines),
                                               "digest": full["exact_hash"][:16],
                                               "cursor_chars": len(ctx.cursor or "")}})
        res.text_chars = len(text)
        res.date_available = bool(date_info.get("date"))
        res.date_source = date_info.get("source")

        min_chars = int(cfg.get("min_chars") or 120)
        if not lines or len(text) < min_chars:
            res.ok = False
            res.error_type = ErrorType.PARSE.value
            res.reason_code = "CHANGELOG_EXTRACT_WEAK"
            res.error_message = ("正文抽取不足以做变化检测（%d 字符 < %d，%d 行）"
                                 % (len(text), min_chars, len(lines)))
            res.add_issue("EXTRACT_WEAK", severity="warning", field_="endpoint",
                          message=res.error_message[:300])
            res.note = res.error_message
            res.raw["degrade_to"] = "html_detail"     # 声明降级方向
            return res

        res.levels["sample_obtained"] = True
        res.levels["sample_parsed"] = True

        new_cursor = build_cursor([(line_hash(l), l) for l in lines],
                                  full_hash=full["exact_hash"], chars=full["chars"],
                                  seen_at=seen_at)
        res.cursor = new_cursor
        res.raw["changelog"]["diff"] = {
            k: diff[k] for k in ("changed", "mode", "added_count", "removed_count",
                                 "chars_before", "chars_after", "chars_delta",
                                 "lines_before", "lines_after", "digest_before",
                                 "digest_after", "first_change_line")}

        if not diff["changed"]:
            res.items = []
            res.not_modified = True
            res.note = "unchanged"
            res.raw["changelog"]["unchanged_since"] = (prev or {}).get("at")
            res.sample_count = 0
            return res

        # 变化（含首抓）→ **恰好 1 条**变更记录
        added_txt = [t for _h, t in diff["added"]]
        removed_txt = [(t or ("<hash:%s>" % h)) for h, t in diff["removed"]]
        title = ("更新日志首抓基线：%d 行 / %d 字符" % (len(lines), full["chars"])
                 if diff["mode"] == "baseline" else
                 "更新日志变更：+%d/-%d 行（字符 %+d）"
                 % (len(added_txt), len(removed_txt), int(diff["chars_delta"] or 0)))
        summary_bits: list[str] = []
        if added_txt:
            summary_bits.append("新增：" + " ｜ ".join(added_txt[:4]))
        if removed_txt:
            summary_bits.append("删除：" + " ｜ ".join(removed_txt[:4]))
        if not summary_bits:
            summary_bits.append("内容哈希变化（顶部窗口未变，见 chars_delta 与前后片段）")
        item = CollectedItem(
            url="%s#fp=%s" % (ctx.endpoint_url, full["exact_hash"][:12]),
            title=title[:400],
            summary=("；".join(summary_bits))[:1200],
            content_html="",
            published_at=_parse_iso(date_info.get("date")),
            guid=("changelog:" + full["exact_hash"][:16])[:300],
            tags=["changelog"],
            content_type_hint="更新日志",
            raw={"changed": True, "mode": diff["mode"],
                 "chars_before": diff["chars_before"], "chars_after": diff["chars_after"],
                 "chars_delta": diff["chars_delta"],
                 "added_lines": added_txt[:40], "removed_lines": removed_txt[:40],
                 "added_count": len(added_txt), "removed_count": len(removed_txt),
                 "before_excerpt": diff["before_excerpt"],
                 "after_excerpt": diff["after_excerpt"],
                 "first_change_line": diff["first_change_line"],
                 "digest_before": diff["digest_before"], "digest_after": diff["digest_after"],
                 "source_url": out.final_url or ctx.endpoint_url,
                 "retrieved_at": seen_at},
        )
        res.items = [item]
        res.sample_count = 1
        res.raw["changelog"]["before_excerpt"] = diff["before_excerpt"]
        res.raw["changelog"]["after_excerpt"] = diff["after_excerpt"]
        res.note = ("%s；+%d/-%d 行，字符 %+d（窗口 %d 行）"
                    % (diff["mode"], len(added_txt), len(removed_txt),
                       int(diff["chars_delta"] or 0), diff.get("window") or len(lines)))
        return res


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


ADAPTER = ChangelogDiffAdapter()
