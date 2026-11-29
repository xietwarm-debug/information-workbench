"""
adapters/map.py —— endpoint_kind → 适配器 的唯一映射表 + 退化路径声明

为什么要一张显式表（architecture_v06 §4.1、§6.1）：
- 同一个"声明 kind"（`registry_sources.endpoint_kind`，13 个取值）与"实现"（本包 9 个适配器）
  不是一一对应：RSS/Atom 共用 feed 适配器，json_api/xml_api/open_data 共用声明式 JSON 适配器。
  这层映射必须集中写在一处，否则调度、探测、导入三处会各自漂移。
- 未知 kind 必须**显式报错**（`UnknownAdapterError`，code=`UNKNOWN_ADAPTER_KIND`），
  绝不能静默返回空条目——空条目会被健康层误判成"条目塌陷"。
- `DEGRADATION` 是"这个入口坏掉时下一步该改用哪种接入方式"的声明，
  供 §6.1 H9/H10 的漂移处置与 `service.source_detail_extra` 的 `degradation_path` 字段使用。
"""
from __future__ import annotations

import importlib

from .base import Adapter, UnknownAdapterError

# ---- 声明 kind（= service.SOURCE_KINDS 的 13 个取值）→ 适配器 kind ----
KIND_TO_ADAPTER: dict[str, str] = {
    "rss": "feed",
    "atom": "feed",
    "json_api": "json",
    "xml_api": "json",
    "open_data": "json",
    "html_list": "html_list",
    "html_detail": "html_detail",
    "pdf_doc": "pdf",
    "sitemap": "sitemap",
    "js_render": "js_render",
    "calendar": "html_list",       # 发布日历页本质是 HTML 列表（日历只影响调度，不影响解析）
    "email": "manual",             # 邮件源不能程序化采集 → 人工通道
    "manual_only": "manual",
    # ---- v0.6.1：三个可直接声明的接入方式（已登记进 service.SOURCE_KINDS）----
    # lead 侧已完成单点登记：service.SOURCE_KINDS / import_service.KIND_COMPAT / ADAPTER_NAMES
    "sdmx": "sdmx",
    "github_releases": "github_releases",
    "changelog_diff": "changelog_diff",
}

# ---- 声明 kind 之外的"可选适配器 kind"（v0.6.1 新增） ----
# 这 3 个 kind **已登记**进 `service.SOURCE_KINDS`（v0.6.1 起 16 个声明值，原 13 个 + 本次 3 个），
# 因此可以直接写进 `registry_sources.endpoint_kind`；同时保留两条"自动分流"路径：
#   ① `sdmx`      —— 声明 `json_api`/`xml_api` + 响应实测是 SDMX/JSON-stat 时由 json 适配器自动分流；
#   ② `github_releases` —— 声明 `atom`/`rss` 且入口是 github.com 时，由 `recommend_adapter` 建议改用；
#   ③ `changelog_diff`   —— 声明 `html_detail` 且 content_types 含 changelog/release_notes 时同上。
# 三处单点登记（service.SOURCE_KINDS / import_service.KIND_COMPAT / ADAPTER_NAMES）已同步完成，
# 由 `test_map_wires_new_adapters_with_degradation_paths` 的 `len(kind_table()) == 16` 断言守住。
EXTRA_ADAPTER_KINDS = ("sdmx", "github_releases", "changelog_diff")

# ---- 退化路径：当前接入方式失效时的下一选择（None = 已无更弱路径） ----
# 注意：这里是**适配器 kind**（不是声明 kind）。v0.6.1 新增的三个适配器
# （sdmx / github_releases / changelog_diff）也必须有退化声明，否则 governance 层
# 不知道该往哪退，会出现"适配器报错但无人知道下一步"的空转。
DEGRADATION: dict[str, str | None] = {
    "feed": "feed_to_html_list",
    "json": "json_to_html_list",
    "sitemap": "sitemap_to_html_list",
    "html_list": "html_to_selector",
    "html_detail": "html_to_selector",
    "pdf": "pdf_to_html_detail",
    "js_render": "js_render_to_html_list",
    "api_auth": "api_auth_to_json",
    # SDMX 统计 API 挂掉 → 先用普通 JSON 接口（同一机构通常还有 JSON/CSV 端点）→ 再退 HTML 元数据页
    "sdmx": "sdmx_to_json",
    # releases.atom 不可用 → REST；再不行 → 通用 feed；最后 HTML releases 列表页
    "github_releases": "github_releases_to_atom",
    # 正文抽不出变化 → 按普通 HTML 详情页处理（只存最新快照，不做 diff）
    "changelog_diff": "changelog_diff_to_html_detail",
    "manual": None,
}

# 退化后推荐的目标 kind（供漂移处置建议，不自动改配置）
DEGRADATION_TARGET: dict[str, str | None] = {
    "feed": "html_list",
    "json": "html_list",
    "sitemap": "html_list",
    "html_list": "html_detail",
    "html_detail": "js_render",
    "pdf": "html_detail",
    "js_render": "html_list",
    "api_auth": "json",
    "sdmx": "json",                    # sdmx → json → html_list
    "github_releases": "feed",         # github_releases → feed → html_list
    "changelog_diff": "html_detail",   # changelog_diff → html_detail
    "manual": None,
}

# 观测格式 → 适配器 kind（用于"声明 rss 实测 html"时的自动降级判定）
FORMAT_TO_ADAPTER: dict[str, str] = {
    "rss": "feed",
    "atom": "feed",
    "rdf": "feed",
    "xml_other": "sitemap",
    "json": "json",
    "html": "html_list",
    "pdf": "pdf",
    "csv": "json",
    "text": "html_list",
    # 以下三个键是给"将来 observed_format 枚举扩展"预留的（当前 fetch.sniff_format 不会产出），
    # 提前放在表里可以保证扩展时不必再改逻辑，只需改 service.OBSERVED_FORMATS。
    "sdmx_json": "sdmx",
    "sdmx_ml": "sdmx",
    "jsonstat": "sdmx",
}

# ---- 交付表 content_types → 推荐适配器 kind（软映射，不参与 resolve_adapter 的硬判定） ----
# 用途：Gemini 交付表（251 条）里 `content_types` 是"这个源该用什么语义解析"的唯一线索。
# `import_service` 校验 `endpoint_kind` 时只认 service.SOURCE_KINDS 的 13 个值，
# 所以这张表目前**不改变**任何既有声明 kind；它的消费者是"导入后升级建议"与维护脚本，
# 让运维能看出"这个 xml_api 源其实是 SDMX，应该走 sdmx 适配器"。
CONTENT_TYPE_TO_ADAPTER: dict[str, str] = {
    "sdmx_api": "sdmx",
    "time_series_api": "sdmx",
    "statistical_database": "sdmx",
    "open_data": "json",
    "csv_tables": "json",
    "bulk_data": "json",
    "json_api": "json",
    "xml_api": "json",
    "rss": "feed",
    "atom_feed": "feed",
    "pdf_document": "pdf",
    "changelog": "changelog_diff",
    "release_notes": "changelog_diff",
    "api_updates": "changelog_diff",
    "releases": "github_releases",
}

# 主机 → 推荐适配器（GitHub releases 是最能从 URL 直接判定的形态）
HOST_TO_ADAPTER: dict[str, str] = {
    "github.com": "github_releases",
    "api.github.com": "github_releases",
}

_ENSURED = False


def _ensure_registered() -> None:
    """确保 adapters 包的 __init__ 已被执行（各模块在 import 期注册自己的实例）。"""
    global _ENSURED
    if _ENSURED:
        return
    importlib.import_module(__package__)   # app.registry.adapters
    _ENSURED = True


def normalize_kind(kind: str | None) -> str:
    """声明 kind → 适配器 kind；未知 kind 抛 UnknownAdapterError。"""
    k = (kind or "").strip().lower()
    if k in KIND_TO_ADAPTER:
        return KIND_TO_ADAPTER[k]
    if k in DEGRADATION:          # 已经是适配器 kind（如 "feed"）时直接返回
        return k
    raise UnknownAdapterError(kind or "", list(KIND_TO_ADAPTER))


def kind_for_format(observed_format: str | None) -> str:
    """实测格式 → 适配器 kind；未知格式按 HTML 处理（最保守，能覆盖最多站点）。"""
    return FORMAT_TO_ADAPTER.get((observed_format or "").strip().lower(), "html_list")


def adapter_for_kind(kind: str | None) -> Adapter:
    """按声明 kind 取适配器实例；未知 kind 显式报错。"""
    _ensure_registered()
    from .base import _REGISTRY  # noqa: PLC0415  （注册表本体）

    name = normalize_kind(kind)
    adapter = _REGISTRY.get(name)
    if adapter is None:
        raise UnknownAdapterError(kind or "", list(_REGISTRY))
    return adapter


def degradation_path(kind: str | None) -> str | None:
    """退货路径名（契约 `source.adapter.degradation_path`）。"""
    try:
        return DEGRADATION.get(normalize_kind(kind))
    except UnknownAdapterError:
        return None


def degradation_target(kind: str | None) -> str | None:
    try:
        return DEGRADATION_TARGET.get(normalize_kind(kind))
    except UnknownAdapterError:
        return None


def kind_table() -> list[dict]:
    """完整声明表（接口 `/registry/health/overview` 的说明性字段与测试断言用）。

    行数恒等于 `service.SOURCE_KINDS` 的长度（v0.6.1 起为 16 = 原 13 + sdmx/github_releases/
    changelog_diff）：任何新增都必须在 `service.SOURCE_KINDS` 同步登记，否则导入会写入调度器不认识的值。
    """
    return [{"endpoint_kind": k, "adapter": v, "degradation_path": DEGRADATION.get(v),
             "degradation_target": DEGRADATION_TARGET.get(v)}
            for k, v in sorted(KIND_TO_ADAPTER.items())]


def adapter_table() -> list[dict]:
    """适配器 kind 视角的表（含 v0.6.1 新增的 sdmx / github_releases / changelog_diff）。

    与 `kind_table()` 的区别：`kind_table()` 是"声明 kind → 适配器"（13 行，契约锁定），
    本函数是"适配器 → 退化路径"（可成长）。两者都对外可审计，避免"新适配器注册了但没人知道"。
    """
    rows = []
    for kind in sorted(DEGRADATION):
        rows.append({"adapter": kind, "degradation_path": DEGRADATION.get(kind),
                     "degradation_target": DEGRADATION_TARGET.get(kind),
                     "selectable_as_endpoint_kind": kind in KIND_TO_ADAPTER.values()})
    return rows


def recommend_adapter(content_types: list[str] | None = None,
                      url: str | None = None) -> dict:
    """
    按交付表的线索推荐适配器（**只建议，不自动改写配置**）。

    判定顺序：URL 主机（GitHub）> content_types 命中 > 无建议。
    返回 `{"adapter", "reason", "requires_endpoint_kind"}`；`requires_endpoint_kind` 为 True
    表示该适配器目前没有独立的声明 kind（需要同时在 `service.SOURCE_KINDS` 里增加才能直接声明，
    否则走"既有声明 kind + 自动分流"的路径，例如 SDMX 经 `json_api` 进入）。
    """
    host = ""
    if url:
        from urllib.parse import urlsplit
        host = (urlsplit(url).hostname or "").lower()
    if host in HOST_TO_ADAPTER:
        kind = HOST_TO_ADAPTER[host]
        return {"adapter": kind, "reason": "url_host=%s" % host,
                "requires_endpoint_kind": kind not in KIND_TO_ADAPTER.values()}
    for ct in (content_types or []):
        key = str(ct).strip().lower()
        if key in CONTENT_TYPE_TO_ADAPTER:
            kind = CONTENT_TYPE_TO_ADAPTER[key]
            return {"adapter": kind, "reason": "content_type=%s" % key,
                    "requires_endpoint_kind": kind not in KIND_TO_ADAPTER.values()}
    return {"adapter": None, "reason": "no_signal", "requires_endpoint_kind": False}


def resolve_adapter(declared: str | None, *, observed_format: str | None = None) -> Adapter:
    """
    声明 kind 与实测格式的合并判定：
    声明可用即用声明（人工配置优先）；声明未知时才按实测格式兜底。
    """
    if declared:
        try:
            return adapter_for_kind(declared)
        except UnknownAdapterError:
            if not observed_format:
                raise
    return adapter_for_kind(kind_for_format(observed_format))
