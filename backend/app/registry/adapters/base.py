"""
adapters/base.py —— 采集适配器统一接口、错误码、请求预算与注册表

契约来源：architecture_v06 §4.1。
- 适配器只做"把字节变成条目"和"判断五级里能判断的级"；不碰数据库、不做状态迁移。
- `error_type` 只能取 `ErrorType` 的 16 个值（与既有 `collection_jobs.error_type` 一一对应，
  不得增删）；更细的运行时原因放 `reason_code`（如 `UNSUPPORTED_RUNTIME` / `ADAPTER_REQUIRED`），
  这样既不破坏旧面板的枚举，又能把"环境缺依赖"和"站点确实不可采"区分开。
- `degradation_path` 声明本 kind 在退化时该走哪条路（§6.1 H9/H10 的治理动作依据）。
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, ClassVar

from ...collectors.base import CollectedItem
from ..fetch import BudgetExhausted, RequestBudget  # noqa: F401  （对外统一从这里取）


class ErrorType(str, Enum):
    """与既有 error_type 的 16 个取值一一对应（A1 §3.1 的完整枚举，不得增删）。"""
    DNS = "DNS"
    BLOCKED = "BLOCKED"
    TIMEOUT = "TIMEOUT"
    NETWORK = "NETWORK"
    TOO_LARGE = "TOO_LARGE"
    HTTP = "HTTP"
    PARSE = "PARSE"
    CONFIG = "CONFIG"
    AUTH = "AUTH"
    ACCESS_RESTRICTED = "ACCESS_RESTRICTED"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    PAID_REQUIRED = "PAID_REQUIRED"
    ADAPTER = "ADAPTER"
    PAUSED = "PAUSED"
    INTERNAL = "INTERNAL"
    UNKNOWN = "UNKNOWN"


# se_v06/fetch.py 与 registry/fetch.py 的更细错误码 → 16 类 的唯一映射表（禁止旁路）
TRANSPORT_MAP: dict[str, ErrorType] = {
    "SSRF_BLOCKED": ErrorType.BLOCKED,
    "SSRF_BLOCKED_REDIRECT": ErrorType.BLOCKED,
    "TLS": ErrorType.NETWORK,
    "CONNECT": ErrorType.NETWORK,
    "HTTP_CLIENT": ErrorType.NETWORK,
    "TOO_MANY_REDIRECTS": ErrorType.NETWORK,
    "TIMEOUT_CONNECT": ErrorType.TIMEOUT,
    "TIMEOUT_READ": ErrorType.TIMEOUT,
    "TIMEOUT_READ_BODY": ErrorType.TIMEOUT,
    "BODY_READ": ErrorType.NETWORK,
    "REQUEST_BUDGET": ErrorType.PAUSED,
}


def http_status_error_type(status: int | None, *, requires_auth: bool = False) -> ErrorType:
    """HTTP 状态码 → ErrorType（401/403/451 与 402 单独区分，便于治理动作分级）。"""
    if status is None:
        return ErrorType.UNKNOWN
    if status == 401:
        return ErrorType.AUTH_REQUIRED
    if status == 402:
        return ErrorType.PAID_REQUIRED
    if status in (403, 451):
        return ErrorType.ACCESS_RESTRICTED
    if status == 404 or status == 410:
        return ErrorType.HTTP
    if status == 429:
        return ErrorType.ACCESS_RESTRICTED
    if 500 <= status < 600:
        return ErrorType.HTTP
    if status >= 400:
        return ErrorType.HTTP
    return ErrorType.UNKNOWN


def map_error(error_type: str | None, status: int | None = None) -> ErrorType:
    """把任意来源的错误字符串收敛到 16 类之一。"""
    if not error_type:
        return http_status_error_type(status)
    if error_type in ErrorType.__members__:
        return ErrorType[error_type]
    if error_type.startswith("HTTP_"):
        try:
            return http_status_error_type(int(error_type.split("_", 1)[1]))
        except (ValueError, IndexError):
            return ErrorType.HTTP
    return TRANSPORT_MAP.get(error_type, ErrorType.UNKNOWN)


class UnknownAdapterError(ValueError):
    """未知的 endpoint_kind：显式报错，绝不静默返回空结果。"""

    def __init__(self, kind: str, known: list[str] | None = None):
        self.kind = kind
        self.code = "UNKNOWN_ADAPTER_KIND"
        self.known = sorted(known or [])
        super().__init__("未知的 endpoint_kind=%r；可用：%s" % (kind, ", ".join(self.known)))


@dataclass(frozen=True)
class AdapterContext:
    """一次取回所需的全部输入（不持有 Session：适配器必须是纯 IO 组件）。"""
    source_id: str
    endpoint_url: str
    config: dict = field(default_factory=dict)
    http: Any = None                       # registry.fetch.HttpClient
    budget: RequestBudget = field(default_factory=RequestBudget)
    etag: str | None = None
    last_modified: str | None = None
    cursor: str | None = None
    max_items: int = 60
    now: datetime | None = None
    kind: str = ""

    def cfg(self, key: str, default: Any = None) -> Any:
        return (self.config or {}).get(key, default)


@dataclass
class AdapterResult:
    """一次适配器运行的结果（字段直接映射 probe_runs / collection_jobs）。"""
    ok: bool
    items: list[CollectedItem] = field(default_factory=list)
    http_status: int | None = None
    error_type: str | None = None            # ErrorType 的值，不是自由字符串
    error_message: str | None = None
    reason_code: str | None = None           # 更细原因：ADAPTER_REQUIRED / UNSUPPORTED_RUNTIME …
    etag: str | None = None
    last_modified: str | None = None
    cursor: str | None = None
    not_modified: bool = False               # 304
    requests_used: int = 0
    elapsed_ms: int = 0
    bytes_received: int = 0
    observed_format: str | None = None       # rss/atom/rdf/json/html/pdf/sitemap/...
    note: str | None = None
    raw: dict = field(default_factory=dict)  # 落 source_metadata 的溯源壳
    issues: list[dict] = field(default_factory=list)   # [{severity, code, field, message}]
    final_url: str | None = None
    content_type: str | None = None
    encoding: str | None = None
    truncated: bool = False
    sample_count: int = 0
    text_chars: int = 0
    date_available: bool = False
    date_source: str | None = None
    levels: dict = field(default_factory=dict)   # sample_obtained / sample_parsed
    detail_url: str | None = None                # 供 probe_service 做第 2 次请求

    # ---- 便捷
    def add_issue(self, code: str, *, severity: str = "warning", field_: str | None = None,
                  message: str | None = None) -> None:
        self.issues.append({"severity": severity, "code": code, "field": field_,
                            "message": message})

    @property
    def sample_obtained(self) -> bool:
        return bool(self.levels.get("sample_obtained"))

    @property
    def sample_parsed(self) -> bool:
        return bool(self.levels.get("sample_parsed"))


class Adapter(abc.ABC):
    """采集适配器基类。子类实现 probe()/collect()，两者共享 _parse 逻辑时用 collect() 复用。"""
    kind: ClassVar[str] = "base"
    adapter_name: ClassVar[str] = "base"
    default_config: ClassVar[dict] = {}
    # 退化路径声明（§6.1 H9/H10 的治理动作依据）
    degradation_path: ClassVar[str | None] = None
    # 运行时可用性（缺依赖的适配器必须显式声明，绝不伪造内容）
    runtime_available: ClassVar[bool] = True

    def validate_config(self, config: dict) -> list[str]:
        """返回配置错误列表；非空即由调用方映射 ErrorType.CONFIG。"""
        return []

    @abc.abstractmethod
    def probe(self, ctx: AdapterContext) -> AdapterResult:
        """探测：取一次入口（必要时解析），产出五级里可判断的事实。"""

    def collect(self, ctx: AdapterContext) -> AdapterResult:
        """采集：默认与 probe 同构（多数适配器的"能不能采"就是"能不能解析"）。"""
        return self.probe(ctx)

    def detail_url(self, result: AdapterResult) -> str | None:
        """需要取一篇详情页做兜底判定时返回 URL（每源最多 1 次）。"""
        return result.detail_url

    def describe(self) -> dict:
        return {"kind": self.kind, "adapter": self.adapter_name,
                "degradation_path": self.degradation_path,
                "runtime_available": self.runtime_available,
                "default_config": dict(self.default_config)}


# ============================================================ 注册表
_REGISTRY: dict[str, Adapter] = {}


def register(adapter: Adapter) -> Adapter:
    """按 kind 注册；重复注册同一 kind 视为实现错误（避免"最后一个赢"的隐式行为）。"""
    if not isinstance(adapter, Adapter):
        raise TypeError("register() 需要 Adapter 实例，得到 %r" % type(adapter))
    existing = _REGISTRY.get(adapter.kind)
    if existing is not None and type(existing) is not type(adapter):
        raise ValueError("kind=%r 已被 %s 注册" % (adapter.kind, type(existing).__name__))
    _REGISTRY[adapter.kind] = adapter
    return adapter


def get_adapter(kind: str, *, url: str = "", hint: str | None = None) -> Adapter | None:
    """按 kind 取适配器；未注册返回 None（调用方决定是报错还是降级）。"""
    if kind and kind in _REGISTRY:
        return _REGISTRY[kind]
    if hint:
        from .map import adapter_for_kind  # 延迟导入避免循环
        return adapter_for_kind(hint)
    return None


def require_adapter(kind: str) -> Adapter:
    """按 kind 取适配器；未知即抛 UnknownAdapterError（显式失败）。"""
    from .map import resolve_adapter
    return resolve_adapter(kind)


def list_adapters() -> list[dict]:
    return [a.describe() for a in sorted(_REGISTRY.values(), key=lambda x: x.kind)]


def registered_kinds() -> list[str]:
    return sorted(_REGISTRY)


def resolve_kind(url: str, *, declared: str | None = None,
                 observed_format: str | None = None) -> str:
    """把"声明 kind + 观测格式"收敛成一个适配器 kind（只做映射，不做网络请求）。"""
    from .map import kind_for_format, normalize_kind
    if declared:
        return normalize_kind(declared)
    if observed_format:
        return kind_for_format(observed_format)
    return "feed"


# ============================================================ 取回辅助（全适配器共用一套）
def fetch_once(ctx: AdapterContext, *, accept: str | None = None,
               etag: str | None = None, last_modified: str | None = None,
               extra_headers: dict | None = None):
    """
    取一次入口 URL；返回 (FetchOutcome | None, AdapterResult | None)。

    第二个返回值非空 = 已经可以判定失败（预算耗尽 / SSRF / 传输层），调用方直接返回它。
    这样"每源请求预算""逐跳 SSRF""错误码收敛"三件事只有一处实现，适配器不会各自漏掉。
    """
    try:
        ctx.budget.take(1)
    except BudgetExhausted as exc:
        return None, AdapterResult(ok=False, error_type=ErrorType.PAUSED.value,
                                   error_message=str(exc),
                                   reason_code=exc.reason_code,
                                   note="请求预算耗尽，本轮跳过（不是采集失败）",
                                   requests_used=ctx.budget.used)
    if ctx.http is None:
        return None, AdapterResult(ok=False, error_type=ErrorType.INTERNAL.value,
                                   error_message="缺少 HttpClient（适配器上下文不完整）",
                                   reason_code="NO_HTTP_CLIENT")
    out = ctx.http.get(ctx.endpoint_url, etag=etag, last_modified=last_modified,
                       extra_headers=extra_headers, accept=accept)
    if out.error_type and out.status is None:
        return out, AdapterResult(
            ok=False, error_type=map_error(out.error_type, None).value,
            error_message=out.error_message, reason_code=out.reason_code or out.error_type,
            requests_used=ctx.budget.used, elapsed_ms=out.total_ms,
            bytes_received=out.bytes_received, etag=out.etag,
            last_modified=out.last_modified, final_url=out.final_url)
    if out.status is not None and out.status >= 400:
        from ..fetch import detect_api_auth_requirement
        auth = detect_api_auth_requirement(out.status, out.headers, out.content)
        etype = http_status_error_type(out.status, requires_auth=auth["requires_auth"])
        res = AdapterResult(ok=False, http_status=out.status, error_type=etype.value,
                            error_message="HTTP %d %s" % (out.status, out.reason or ""),
                            reason_code="HTTP_%d" % out.status,
                            requests_used=ctx.budget.used, elapsed_ms=out.total_ms,
                            bytes_received=out.bytes_received, etag=out.etag,
                            last_modified=out.last_modified, final_url=out.final_url,
                            content_type=out.content_type)
        res.raw["auth_probe"] = auth
        if auth["requires_auth"]:
            res.add_issue("AUTH_REQUIRED", field_="endpoint",
                          message="入口需要凭据（%s）" % ", ".join(auth["signals"][:3]))
        return out, res
    return out, None


def not_modified_result(ctx: AdapterContext, out) -> AdapterResult:
    """304：ok=True + not_modified=True + items=[]（增量采集可用，见 §4.2）。"""
    return AdapterResult(ok=True, items=[], http_status=304, not_modified=True,
                         etag=out.etag, last_modified=out.last_modified,
                         requests_used=ctx.budget.used, elapsed_ms=out.total_ms,
                         observed_format=None, final_url=out.final_url,
                         content_type=out.content_type, note="304 Not Modified（增量）",
                         levels={"sample_obtained": False, "sample_parsed": False})


def detect_encoding_or_text(data: bytes, content_type: str):
    """统一入口：格式识别（含编码证据），适配器不得自己猜编码。"""
    from ..fetch import sniff_format
    return sniff_format(data, content_type)
