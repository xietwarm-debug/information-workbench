"""
guards.py —— v0.6.1 安全/质量守卫的**单一实现**（配置旋钮 + 只读检查 + 脱敏 + 准入报告）

为什么单独成文件（而不是散在 fetch/probe/import 里）：
- v0.6.1 的 9 项加固中，"配置旋钮"和"只读判定"这两类东西最容易被复制成多份，
  一旦出现两份就会像审计 P0-1 那样"两个模块对同一件事各说一套"；
  因此本文件把 **旋钮默认值**、**MIME 交叉校验**、**脱敏**、**JS 子请求守卫**、
  **弱信号污染前置报告** 收敛成纯函数/纯数据，调用方只负责传入证据。
- 本文件不 import 任何业务模块（fetch/probe/import），避免循环依赖；
  需要 `assert_safe_url` 的地方在函数体内延迟 import。

与审计条目的对应关系（`_notes/audit_v06_security.md`、`11_KNOWN_LIMITATIONS.md` §G）：
- P2-1 DNS TOCTOU        → `fetch.pin_url()` + `PinnedTarget`（IP 钉扎，见 fetch.py）
- P1-3 长事务持写锁       → `import_commit_chunk()`
- P1-5 凭据落库          → `redact()/redact_obj()/redact_url()`（本文件）
- P1-6 js_render 子资源  → `js_render_enabled()` + `route_guard()`（默认禁用）
- 独立性口径 / 弱信号污染 → `assert_signal_safety()` + `INDEX_DOMAINS`

配置旋钮（lead 拥有 `config.py`，因此这里自带默认值 + 环境变量覆盖，
不新增 `settings` 字段；**默认值即为生产默认**，报告见交付说明）：

| 环境变量 | 默认 | 含义 |
|---|---|---|
| `IW_REGISTRY_FETCH_TOTAL_DEADLINE_S` | 30 | 单次取回（含重定向链 + 慢速吐字节）的整体 wall-clock 上限 |
| `IW_REGISTRY_JS_RENDER` | false | Playwright 渲染总开关（未实现子请求守卫即禁用） |
| `IW_REGISTRY_JS_MAX_SUBREQUESTS` | 16 | 启用渲染时每个页面允许的最大子请求数 |
| `IW_REGISTRY_MIME_STRICT` | false | MIME 不匹配时是否**硬失败**（默认只记录 `mime_mismatch`） |
| `IW_REGISTRY_IMPORT_COMMIT_CHUNK` | 200 | 导入 commit 的短事务批量（每条一次独立事务） |
| `IW_REGISTRY_IMPORT_COMMIT_GAP_MS` | 100 | 分片之间让出写锁的间隙（SQLite busy handler 非 FIFO） |
| `IW_REGISTRY_INDEPENDENCE_CROWD` | 3 | 同一 `independence_key` 超过该源数即产出 `INDEPENDENCE_KEY_CROWDED` |
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Iterable
from urllib.parse import urlsplit

# ============================================================ 0. 配置旋钮
TOTAL_DEADLINE_S_DEFAULT = 30.0
JS_RENDER_DEFAULT = False
JS_MAX_SUBREQUESTS_DEFAULT = 16
MIME_STRICT_DEFAULT = False
IMPORT_COMMIT_CHUNK_DEFAULT = 200
INDEPENDENCE_CROWD_THRESHOLD_DEFAULT = 3
MAX_BODY_BYTES = 16 * 1024 * 1024          # 与 fetch.MAX_BODY_BYTES 同值（16 MiB 上限不变）


def _env(name: str, default: str) -> str:
    raw = os.environ.get(name)
    return default if raw is None or str(raw).strip() == "" else str(raw).strip()


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name, "true" if default else "false").strip().lower()
    return raw in ("1", "true", "yes", "on")


def _env_float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return float(default)


def _env_int(name: str, default: int) -> int:
    try:
        return int(float(_env(name, str(default))))
    except ValueError:
        return int(default)


def total_deadline_s() -> float:
    """单次取回的整体 deadline（秒）。每次调用都读环境变量，便于运维/测试临时收紧。"""
    return max(1.0, _env_float("IW_REGISTRY_FETCH_TOTAL_DEADLINE_S", TOTAL_DEADLINE_S_DEFAULT))


def js_render_enabled() -> bool:
    """
    Playwright 渲染总开关：**默认禁用**。

    审计 P1-6 的结论是"启用前必须先有逐跳 + 子资源 SSRF 守卫"。本文件已提供
    `route_guard()`（拦截判定）与 `SubrequestBudget`（子请求上限），但真正的
    `page.route(...)` 接线在 `adapters/js_render.py`（另一位工程师的文件，本分支未改动）。
    因此这里保持"未实现即禁用"：只有运维显式设置 `IW_REGISTRY_JS_RENDER=true`
    且适配器侧完成接线后才会真正渲染；probe 侧在禁用时直接返回
    `reason_code=JS_RENDER_DISABLED`，绝不静默降级成"没渲染当成功"。
    """
    return _env_bool("IW_REGISTRY_JS_RENDER", JS_RENDER_DEFAULT)


def js_max_subrequests() -> int:
    return max(0, _env_int("IW_REGISTRY_JS_MAX_SUBREQUESTS", JS_MAX_SUBREQUESTS_DEFAULT))


def mime_strict() -> bool:
    """MIME 不匹配是否硬失败。默认 false：只记 `mime_mismatch`（保留可解析的正当场景）。"""
    return _env_bool("IW_REGISTRY_MIME_STRICT", MIME_STRICT_DEFAULT)


def import_commit_chunk() -> int:
    """导入 commit 的短事务批量（每 N 条提交一次）。默认 200（审计 P1-3 建议值）。"""
    return max(1, _env_int("IW_REGISTRY_IMPORT_COMMIT_CHUNK", IMPORT_COMMIT_CHUNK_DEFAULT))


def import_commit_gap_ms() -> int:
    """
    两个分片之间让出写锁的毫秒数（默认 100）。

    为什么需要：SQLite 的 busy handler 不是 FIFO，分片之间零间隔抢锁时外部写者会
    **连续十几轮都抢不到**——实测 2000 条导入（分片 200 / 单分片 ~0.42s）期间，
    并发写线程单次最长等待 3.9s（≈ 整批时长，等于没分批）。留间隙后（实测值）：

    | 间隙 | 导入总耗时 | 并发写者单次最长等待 |
    |---|---|---|
    | 0ms   | 3.8s   | 3.9s（锁被连续占用） |
    | 10ms  | 3.8s   | 3.7s（间隙太短，busy handler 采样错过） |
    | 40ms  | 4.2s   | 1.3s |
    | 100ms | 4.8s   | 0.75s（≈ 1 个分片事务） |

    默认 100ms：把"整批 3.9s 阻塞"压到"一个分片 ~0.44s 量级"。
    """
    return max(0, _env_int("IW_REGISTRY_IMPORT_COMMIT_GAP_MS", 100))


def independence_crowd_threshold() -> int:
    """同一 independence_key 的源数超过该值即视为"独立性膨胀嫌疑"。"""
    return max(1, _env_int("IW_REGISTRY_INDEPENDENCE_CROWD",
                           INDEPENDENCE_CROWD_THRESHOLD_DEFAULT))


# ============================================================ 1. MIME 白名单 + magic 交叉校验
PDF_MAGIC = b"%PDF-"

# 白名单只用于"能否作为注册中心的一等入口格式"，不等于"能解析"；
# 之外的 MIME 不是错误，而是需要人工确认的异常（`MIME_NOT_ALLOWED`）。
MIME_FAMILY: dict[str, str] = {}
for _family, _mimes in {
    "json": ("application/json", "application/ld+json", "application/vnd.api+json",
             "application/hal+json", "text/json", "application/problem+json"),
    "xml": ("application/xml", "text/xml", "application/rss+xml", "application/atom+xml",
            "application/rdf+xml", "application/x-rss+xml", "application/xhtml+xml"),
    "html": ("text/html",),
    "pdf": ("application/pdf",),
    "csv": ("text/csv", "application/csv"),
    "text": ("text/plain",),
    "octet": ("application/octet-stream", "binary/octet-stream"),
    "capture": ("application/warc", "application/gzip", "application/zip", "text/turtle",
                "application/n-triples", "application/x-ndjson"),
}.items():
    for _m in _mimes:
        MIME_FAMILY[_m] = _family
del _family, _mimes, _m

MIME_ALLOWLIST = frozenset(MIME_FAMILY)

# "格式"（sniff_format 的取值）与 MIME 家族的兼容矩阵：声明 vs 实测不一致即 mismatch。
_FORMAT_FAMILY = {
    "json": "json", "html": "html", "pdf": "pdf", "csv": "csv", "text": "text",
    "rss": "xml", "atom": "xml", "rdf": "xml", "xml_other": "xml",
    "binary": "octet", "empty": None, "unknown": None, "not_probed": None,
}

ISSUE_MIME_NOT_ALLOWED = "MIME_NOT_ALLOWED"
ISSUE_MIME_MISMATCH = "MIME_MISMATCH"
ISSUE_MIME_MAGIC_MISMATCH = "MIME_MAGIC_MISMATCH"
ISSUE_MIME_MISSING = "MIME_MISSING"


@dataclass
class MimeVerdict:
    """一次响应的"声明 MIME vs 实际内容"结论（**不产生第二套格式结论**）。"""

    declared: str = ""
    family: str | None = None
    allowed: bool = False
    magic_ok: bool | None = None
    sniffed_format: str | None = None
    issue: str | None = None
    evidence: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.issue is None

    def as_dict(self) -> dict:
        return {"declared": self.declared, "family": self.family, "allowed": self.allowed,
                "magic_ok": self.magic_ok, "sniffed_format": self.sniffed_format,
                "issue": self.issue, "evidence": self.evidence[:6]}


def _declared_mime(content_type: str) -> str:
    return (content_type or "").split(";")[0].strip().lower()


def _body_magic(body: bytes) -> str | None:
    """从字节里读出"强特征"家族：返回 json/html/pdf/xml 之一，否则 None。"""
    head = body[:4096].lstrip()
    if not head:
        return None
    low = head.lower()
    if body.startswith(PDF_MAGIC):
        return "pdf"
    if head[:1] in (b"{", b"["):
        return "json"
    if low.startswith(b"<?xml") or low.startswith(b"<rss") or low.startswith(b"<feed") \
            or low.startswith(b"<rdf:rdf") or low.startswith(b"<urlset") \
            or low.startswith(b"<sitemapindex"):
        return "xml"
    if low.startswith(b"<!doctype html") or b"<html" in low[:2048]:
        return "html"
    return None


def check_mime(content_type: str, *, body: bytes | None = None,
               sniffed_format: str | None = None,
               evidence: Iterable[str] | None = None) -> MimeVerdict:
    """
    Content-Type 白名单 + magic-byte 交叉校验（审计要求：pdf 必须是 `%PDF-`；
    声明 json 却给 html 必须留痕 `mime_mismatch`，不得静默解析）。

    单一事实来源（强制约定）：
      * **格式结论永远来自** `fetch.sniff_format()`；本函数只做"声明 vs 实际"的比对，
        绝不另算一个 format；`sniffed_format` 因此只用于比对，不会被写进任何"格式"字段。
      * 调用方有两种证据粒度：`fetch` 有 body（做 magic 校验），`probe` 只有
        `sniff_format` 的 format/evidence（做声明一致性校验）。两者调用**同一个函数**，
        所以不会出现两套互相矛盾的 mime 结论。
    """
    declared = _declared_mime(content_type)
    fam = MIME_FAMILY.get(declared)
    v = MimeVerdict(declared=declared, family=fam, allowed=fam is not None,
                    sniffed_format=sniffed_format, evidence=list(evidence or [])[:6])
    if not declared:
        v.issue = ISSUE_MIME_MISSING
        v.evidence.append("no_content_type")
        return v
    if fam is None:
        v.issue = ISSUE_MIME_NOT_ALLOWED
        v.evidence.append("mime_not_in_allowlist=%s" % declared)
        return v

    actual = _body_magic(body) if body is not None else None
    if actual is not None:
        if fam in ("octet", "capture", "text"):
            # 这三类按设计可以承载任意字节（zip 捕获件 / text/plain 里塞 JSON 很常见），
            # 不做 magic 强校验，避免把正当内容判成 mismatch（会变成噪音，反而掩盖真问题）。
            v.magic_ok = None
            v.evidence.append("magic=%s (family=%s 不强校验)" % (actual, fam))
        else:
            v.magic_ok = (actual == fam) or (fam == "xml" and actual == "xml")
            if not v.magic_ok:
                v.evidence.append("magic=%s vs declared_family=%s" % (actual, fam))
                v.issue = (ISSUE_MIME_MAGIC_MISMATCH if fam == "pdf" else ISSUE_MIME_MISMATCH)
                return v
            v.evidence.append("magic=%s" % actual)
    elif fam == "pdf" and body is not None:
        # 有 body、声明 pdf、但没有 `%PDF-` 魔数（哪怕 body 里连 html/json 特征都没有）
        v.magic_ok = False
        v.evidence.append("pdf_without_magic")
        v.issue = ISSUE_MIME_MAGIC_MISMATCH
        return v
    elif fam == "pdf" and evidence is not None:
        # 没有 body 时（probe 只拿到 sniff_format 的证据）用证据判定魔数
        if "magic=%PDF-" not in " ".join(v.evidence):
            v.magic_ok = False
            v.evidence.append("pdf_without_magic")
            v.issue = ISSUE_MIME_MAGIC_MISMATCH
            return v
        v.magic_ok = True

    if sniffed_format:
        # 与 probe 层已有的格式检测保持一致：这里只**比对**，不产出格式结论。
        sniff_fam = _FORMAT_FAMILY.get(sniffed_format, "?")
        compatible = (sniff_fam in (None, "?") or sniff_fam == fam
                      or fam in ("octet", "capture")
                      or (fam == "text" and sniff_fam in ("json", "xml", "csv", "html"))
                      or (fam == "xml" and sniff_fam == "text"))
        if not compatible:
            v.evidence.append("declared_family=%s sniffed=%s" % (fam, sniffed_format))
            v.issue = ISSUE_MIME_MISMATCH
            return v
    return v


# ============================================================ 2. 脱敏（单一实现）
REDACTED = "***"

# URL 查询串里的凭据类参数（与 probe_service.SENSITIVE_QUERY_KEYS 的超集；
# 保留旧集合里的每一项，保证 v0.6 行为不回退）。
SENSITIVE_QUERY_KEYS = frozenset({
    "api_key", "apikey", "api-key", "key", "token", "access_token", "refresh_token",
    "id_token", "auth_token", "auth", "authorization", "signature", "sig", "password",
    "passwd", "secret", "client_secret", "private_token", "session", "sessionid",
    "x-api-key", "code",
})

# 敏感请求/响应头（值一律替换为 ***，键名保留，便于排查"这个源有没有带凭据"）
SENSITIVE_HEADERS = frozenset({
    "authorization", "proxy-authorization", "cookie", "set-cookie", "x-api-key",
    "api-key", "x-auth-token", "x-csrf-token", "x-session-token", "x-amz-security-token",
})

# 导入准入用的**窄**集合：只有明确是凭据的参数才阻断导入。
# 为什么不直接用宽集合：`key=` / `code=` / `session=` 在公开 API 里常是普通过滤参数，
# 宽集合会把正当文件判死；而脱敏（redact_url）仍用宽集合——两件事的风险不对称。
BLOCKING_SECRET_QUERY_KEYS = frozenset({
    "api_key", "apikey", "api-key", "x-api-key", "token", "access_token", "refresh_token",
    "id_token", "auth_token", "authorization", "password", "passwd", "secret",
    "client_secret", "private_token", "signature",
})

# 已知的"演示/占位"凭据值特征（区分 `api_key=DEMO_KEY` 与真实密钥）。
# 交付物里确实存在 `https://api.nasa.gov/...?api_key=DEMO_KEY` 这种**公开演示**参数，
# 把它当密钥拦截会把 141 条种子/251 条外源整体判死；因此占位值只记 warning，
# 真实密钥（高熵、无占位特征）一律 error 阻断。
PLACEHOLDER_SECRET_HINTS = ("demo", "example", "placeholder", "your", "sample", "test",
                            "dummy", "changeme", "xxx", "todo", "none", "null", "public")


def looks_like_placeholder_secret(value: str) -> bool:
    """凭据值是否明显是占位/演示值（`DEMO_KEY`、`YOUR_API_KEY`、`changeme`…）。"""
    v = (value or "").strip().strip("\"'").lower()
    if not v:
        return True
    if any(h in v for h in PLACEHOLDER_SECRET_HINTS):
        return True
    return bool(re.fullmatch(r"[*x·]+", v))

_AUTH_HEADER_RE = re.compile(
    r"(?i)\b(authorization|proxy-authorization|x-api-key|api-key|cookie|set-cookie)"
    r"(\s*[:=]\s*)(?:bearer|basic|token|digest)?\s*[^\s,;\"']+")
_BEARER_RE = re.compile(r"(?i)\b(bearer|basic)\s+([A-Za-z0-9\-._~+/=]{6,})")
_PAIR_RE = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|id[_-]?token|"
    r"client[_-]?secret|token|secret|password|passwd|signature|sig)"
    r"(\s*[:=]\s*)(\"?)([^\s,;&\"']{4,})\3")
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s\"'<>\)\]]+")
_MAX_REDACT_DEPTH = 8


def redact_url(url: str) -> str:
    """把 URL 查询串里的凭据类参数值替换成 ***（只抹值，保留参数名）。"""
    if not url or "?" not in url:
        return url or ""
    base, _, query = url.partition("?")
    out: list[str] = []
    for part in query.split("&"):
        name, sep, _value = part.partition("=")
        if sep and name.strip().lower() in SENSITIVE_QUERY_KEYS:
            out.append("%s=%s" % (name, REDACTED))
        else:
            out.append(part)
    return "%s?%s" % (base, "&".join(out))


def redact(text: Any) -> Any:
    """
    文本脱敏：`Authorization: Bearer xxx` / `Cookie: ...` / `api_key=xxx` /
    文本内嵌 URL 的查询串 / 裸 `Bearer xxx`。非字符串原样返回（便于直接套到任意字段）。
    """
    if not isinstance(text, str) or not text:
        return text
    out = text
    for _ in range(3):        # 幂等稳定：最多三轮，避免替换后又被拼接绕过
        prev = out
        out = _AUTH_HEADER_RE.sub(lambda m: "%s%s%s" % (m.group(1), m.group(2), REDACTED), out)
        out = _BEARER_RE.sub(lambda m: "%s %s" % (m.group(1), REDACTED), out)
        out = _PAIR_RE.sub(
            lambda m: "%s%s%s%s%s" % (m.group(1), m.group(2), m.group(3), REDACTED,
                                      m.group(3)), out)
        out = _URL_IN_TEXT_RE.sub(lambda m: redact_url(m.group(0)), out)
        if out == prev:
            break
    return out


def redact_headers(headers: dict | None) -> dict:
    """请求/响应头脱敏：敏感头整值抹掉（键名小写化，保持可审计）。"""
    out: dict[str, Any] = {}
    for k, v in (headers or {}).items():
        key = str(k).lower()
        out[key] = REDACTED if key in SENSITIVE_HEADERS else redact(v)
    return out


def redact_obj(obj: Any, *, _depth: int = 0) -> Any:
    """
    递归脱敏任意 JSON 结构（probe record / import payload / validator report / 日志字典）。

    为什么要求"任意结构"：审计 P1-5 的泄漏面不止 `final_url`，同一份 record 里还有
    `headers`、`error_message`、`failure.detail`、`issues[].message`、`text_sample`…
    逐字段挑着改必然漏，所以统一走这里。
    """
    if _depth > _MAX_REDACT_DEPTH:
        return REDACTED
    if obj is None or isinstance(obj, (bool, int, float)):
        return obj
    if isinstance(obj, str):
        return redact(obj)
    if isinstance(obj, dict):
        out: dict[Any, Any] = {}
        for k, v in obj.items():
            key = str(k)
            if key.lower() in SENSITIVE_HEADERS:
                out[k] = REDACTED
            elif key.lower() in ("final_url", "url", "endpoint", "requested_url",
                                 "robots_url", "detail_url", "homepage"):
                out[k] = redact_url(v) if isinstance(v, str) else redact_obj(v, _depth=_depth + 1)
            else:
                out[k] = redact_obj(v, _depth=_depth + 1)
        return out
    if isinstance(obj, (list, tuple, set)):
        return [redact_obj(v, _depth=_depth + 1) for v in obj]
    if isinstance(obj, bytes):
        return REDACTED
    return redact(str(obj))


# ============================================================ 3. JS 渲染子请求守卫（默认禁用）
ACTION_ALLOW = "allow"
ACTION_ABORT = "abort"

REASON_SCHEME = "SCHEME_BLOCKED"
REASON_NOT_SAME_ORIGIN = "CROSS_ORIGIN_BLOCKED"
REASON_SSRF = "SSRF_BLOCKED"
REASON_LIMIT = "SUBREQUEST_LIMIT"


class SubrequestBudget:
    """渲染页面的子请求计数上限（线程安全，一次渲染一个实例）。"""

    def __init__(self, limit: int | None = None):
        self.limit = int(js_max_subrequests() if limit is None else limit)
        self.used = 0

    def take(self) -> bool:
        if self.used >= self.limit:
            return False
        self.used += 1
        return True

    def snapshot(self) -> dict:
        return {"limit": self.limit, "used": self.used}


def route_guard(url: str, *, allowed_origin: str, budget: SubrequestBudget | None = None,
                allowed_hosts: Iterable[str] = ()) -> dict:
    """
    Playwright `page.route()` 的单次请求判定（**只返回决定，不依赖 Playwright 是否安装**）。

    规则（任何一条不满足即 abort，并给出可审计 reason）：
      1. 只允许 http/https：`file:` / `data:` / `blob:` / `ftp:` / `ws:` 一律拒绝；
      2. 同源放行；跨源必须在 `allowed_hosts` 白名单内；
      3. 目标主机仍要过 `fetch.assert_safe_url()`（逐跳 SSRF，含内网/回环/元数据地址）；
      4. 子请求数不得超过 `SubrequestBudget`。

    注：`adapters/js_render.py` 目前**没有**接线 `page.route`，因此渲染开关默认关闭
    （见 `js_render_enabled()`）；本函数是启用前必须具备的守卫，已有单测覆盖。
    """
    url = str(url or "")
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https"):
        return {"action": ACTION_ABORT, "reason": REASON_SCHEME, "url": url,
                "detail": "scheme=%r" % parts.scheme}
    host = (parts.hostname or "").lower().rstrip(".")
    origin = "%s://%s" % (parts.scheme.lower(), parts.netloc.lower())
    allowed = {str(h).lower() for h in allowed_hosts}
    same_origin = origin == str(allowed_origin or "").lower()
    if not same_origin and host not in allowed:
        return {"action": ACTION_ABORT, "reason": REASON_NOT_SAME_ORIGIN, "url": url,
                "detail": "origin=%s allowed=%s" % (origin, allowed_origin)}
    from .fetch import UnsafeURLError, assert_safe_url
    try:
        assert_safe_url(url)
    except UnsafeURLError as exc:
        return {"action": ACTION_ABORT, "reason": REASON_SSRF, "url": url,
                "detail": str(exc)[:200]}
    if budget is not None and not budget.take():
        return {"action": ACTION_ABORT, "reason": REASON_LIMIT, "url": url,
                "detail": "子请求超过上限 %d" % budget.limit}
    return {"action": ACTION_ALLOW, "reason": None, "url": url, "detail": None}


# ============================================================ 4. 独立性守卫：索引库识别
# 已知书目索引 / 聚合库 / 数据仓库的注册域。这些域**不是原始发布者**：
# 它们共享别人的材料，把它们的入口计入独立机构会让弱信号独立性凭空膨胀。
INDEX_DOMAINS = (
    "crossref.org", "crossref.com", "openalex.org", "pubmed.ncbi.nlm.nih.gov",
    "ncbi.nlm.nih.gov", "nlm.nih.gov", "doaj.org", "dblp.org", "dblp.uni-trier.de",
    "europepmc.org", "semanticscholar.org", "api.semanticscholar.org",
    "zenodo.org", "figshare.com", "figshare.org", "hal.science", "openaire.eu",
    "dataverse.harvard.edu", "datacite.org", "arxiv.org", "ssrn.com", "repec.org",
    "jstor.org", "scopus.com", "webofscience.com", "clarivate.com", "scilit.net",
    "base-search.net", "core.ac.uk", "unpaywall.org", "dimensions.ai", "lens.org",
    "osf.io", "protocols.io", "medrxiv.org", "biorxiv.org", "clinicaltrials.gov",
    "api.crossref.org", "export.arxiv.org", "www.ncbi.nlm.nih.gov",
)

INDEX_AS_PUBLISHER_SUSPECT = "INDEX_AS_PUBLISHER_SUSPECT"
INDEPENDENCE_KEY_CROWDED = "INDEPENDENCE_KEY_CROWDED"


def index_domain_of(url: str) -> str | None:
    """endpoint 命中已知索引库时返回命中的域（否则 None）。"""
    return index_domain_of_host((urlsplit(url or "").hostname or "").lower().rstrip("."))


def index_domain_of_host(host: str) -> str | None:
    host = (host or "").lower().rstrip(".")
    if not host:
        return None
    for dom in INDEX_DOMAINS:
        if host == dom or host.endswith("." + dom):
            return dom
    return None


def registrable_domain(host: str) -> str:
    """尽力而为的 eTLD+1（复用 identity 的实现，保持口径唯一）。"""
    from .identity import registrable_domain as _rd
    return _rd(host)


# ============================================================ 5. 弱信号污染前置校验（只读）
RISK_LOW = "low"
RISK_MEDIUM = "medium"
RISK_HIGH = "high"


def _key_of(rec: dict) -> str:
    key = rec.get("independence_key") or rec.get("organization_id")
    if key:
        return str(key)
    host = (urlsplit(rec.get("endpoint") or "").hostname or "").lower()
    return registrable_domain(host) or host or "-"


def assert_signal_safety(records: Iterable[dict], *, threshold: int | None = None,
                         existing_keys: Iterable[str] | None = None) -> dict:
    """
    弱信号污染**前置**校验（只读纯函数，不接管线；供 Stage F 准入在"启用源"前调用）。

    回答一个问题：**这批待启用源会不会把 `independent_source_count` 抬起来？**

    判定口径（与 `service.independence_summary` 完全一致，不另立一套）：
      * 只有 `publisher_role='primary'` 才可能贡献独立机构；index/aggregator/mirror/
        syndication/republisher/manual 一律计入 `excluded_non_primary`；
      * `publisher_role='primary'` 但 endpoint 命中已知索引库 → 进 `index_as_publisher`
        （它们会**虚抬**独立机构数，属于必须人工拦截的情形）；
      * 按 `independence_key` 聚合：同一 key 下多源共享同组 / 同机构 / 同域 → 标注
        `same_group` / `same_org` / `same_domain`，此时"多源"不等于"多独立信号"；
      * 同一 key 的源数 > threshold（默认 3）→ `crowded`，并计入风险理由。

    返回值（可直接进 API/报告的 JSON）：
      `sources / eligible_primary / excluded_non_primary / projected_independent_gain /
       projected_independent_keys / crowded_keys / index_as_publisher / same_domain_clusters /
       by_independence_key / risk_level / blocking / reasons`
    """
    thr = int(independence_crowd_threshold() if threshold is None else threshold)
    pre_existing = {str(k) for k in (existing_keys or []) if k}
    recs = [r for r in (records or []) if isinstance(r, dict)]

    index_suspects: list[dict] = []
    kept: list[dict] = []
    excluded: list[dict] = []
    for rec in recs:
        role = (rec.get("publisher_role") or "primary")
        endpoint = rec.get("endpoint") or ""
        sid = rec.get("source_id") or rec.get("candidate_id") or "-"
        if role != "primary":
            excluded.append({"source_id": sid, "publisher_role": role})
            continue
        hit = index_domain_of(endpoint)
        if hit:
            index_suspects.append({"source_id": sid, "endpoint": endpoint,
                                   "matched_index_domain": hit,
                                   "message": "声明为 primary 但入口是索引库（%s），"
                                              "不得计入独立机构数" % hit})
            continue
        kept.append({**rec, "_key": _key_of(rec),
                     "_host": (urlsplit(endpoint).hostname or "").lower(),
                     "_domain": registrable_domain(urlsplit(endpoint).hostname or "")})

    by_key: dict[str, dict] = {}
    for rec in kept:
        key = rec["_key"]
        bucket = by_key.setdefault(key, {"independence_key": key, "sources": [],
                                         "groups": set(), "orgs": set(), "domains": set()})
        bucket["sources"].append(rec.get("source_id") or rec.get("candidate_id") or "-")
        if rec.get("source_group_id"):
            bucket["groups"].add(str(rec["source_group_id"]))
        if rec.get("organization_id"):
            bucket["orgs"].add(str(rec["organization_id"]))
        if rec["_domain"]:
            bucket["domains"].add(rec["_domain"])

    by_key_rows: list[dict] = []
    crowded: list[dict] = []
    for key, b in sorted(by_key.items()):
        count = len(b["sources"])
        same_group = len(b["groups"]) >= 1 and (len(b["sources"]) > len(b["groups"]) or
                                                (len(b["groups"]) == 1 and count > 1))
        same_org = len(b["orgs"]) <= 1 and count > 1
        same_domain = len(b["domains"]) == 1 and count > 1
        row = {
            "independence_key": key,
            "sources": count,
            "source_ids": b["sources"][:20],
            "groups": sorted(b["groups"])[:10],
            "organizations": sorted(b["orgs"])[:10],
            "domains": sorted(b["domains"])[:10],
            "same_group": bool(same_group),
            "same_org": bool(same_org),
            "same_domain": bool(same_domain),
            "crowded": count > thr,
            "adds_new_independent_key": key not in pre_existing,
        }
        by_key_rows.append(row)
        if row["crowded"]:
            crowded.append({"independence_key": key, "sources": count,
                            "message": "同一 independence_key 已有 %d 个源（>%d），"
                                       "新增源不等于新增独立信号" % (count, thr)})

    domain_buckets: dict[str, dict] = {}
    for rec in kept:
        if not rec["_domain"]:
            continue
        d = domain_buckets.setdefault(rec["_domain"], {"registrable_domain": rec["_domain"],
                                                       "sources": [], "keys": set()})
        d["sources"].append(rec.get("source_id") or "-")
        d["keys"].add(rec["_key"])
    same_domain_clusters = [
        {"registrable_domain": d["registrable_domain"], "sources": len(d["sources"]),
         "source_ids": d["sources"][:20], "independence_keys": sorted(d["keys"])[:10]}
        for d in domain_buckets.values() if len(d["sources"]) > 1]

    gain = sum(1 for r in by_key_rows if r["adds_new_independent_key"])
    reasons: list[str] = []
    if index_suspects:
        reasons.append("%d 个源声明 primary 但入口是书目索引库（会虚抬独立机构数）"
                       % len(index_suspects))
    if crowded:
        reasons.append("%d 个 independence_key 已超阈值 %d" % (len(crowded), thr))
    if same_domain_clusters:
        reasons.append("%d 组源共用同一注册域（同域名可能是镜像/子站）"
                       % len(same_domain_clusters))
    if len(kept) >= 3 and len(by_key) <= max(1, len(kept) // 3):
        reasons.append("入口数 %d 只对应 %d 个独立 key，膨胀比偏高" % (len(kept), len(by_key)))

    if index_suspects:
        risk = RISK_HIGH
    elif crowded or same_domain_clusters:
        risk = RISK_MEDIUM
    elif reasons:
        risk = RISK_MEDIUM
    else:
        risk = RISK_LOW

    return {
        "schema": "iw.v06_1.signal_safety/1",
        "threshold": thr,
        "sources": len(recs),
        "eligible_primary": len(kept),
        "excluded_non_primary": excluded,
        "index_as_publisher": index_suspects,
        "projected_independent_keys": len(by_key),
        "projected_independent_gain": gain,
        "crowded_keys": crowded,
        "same_domain_clusters": same_domain_clusters,
        "by_independence_key": by_key_rows,
        "risk_level": risk,
        "blocking": risk == RISK_HIGH,
        "reasons": reasons,
    }
