"""
base.py —— 采集器统一契约

所有采集器（RSS / API / 网页列表）都输出同一份 `CollectedItem`，
上层（去重、正文提取、入库、AI）不需要知道来源类型。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class CollectedItem:
    """标准化后的单条信息（尚未落库）"""
    url: str
    title: str
    summary: str = ""                      # feed 摘要 / API 描述 / 列表页摘要
    content_html: str = ""                 # feed 里带的正文（content:encoded 等）
    published_at: datetime | None = None   # 未知必须为 None，不得填采集时间
    updated_at: datetime | None = None
    guid: str | None = None
    language: str | None = None
    author: str | None = None
    tags: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)   # 原始字段（用于溯源与调试）
    content_type_hint: str | None = None      # 新闻发布 / 研究成果 / 数据统计 …

    def identity_hint(self) -> str:
        return (self.guid or self.url or "").strip()


@dataclass
class CollectorResult:
    ok: bool
    items: list[CollectedItem] = field(default_factory=list)
    http_status: int | None = None
    error_type: str | None = None          # 与 FetchError.error_type 一致
    error_message: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    cursor: str | None = None
    from_cache: bool = False
    note: str | None = None

    @property
    def empty(self) -> bool:
        return self.ok and not self.items


class Collector:
    """采集器基类：子类实现 collect()"""
    name = "base"

    def collect(self, *, url: str, config: dict | None = None,
                etag: str | None = None, last_modified: str | None = None,
                cursor: str | None = None) -> CollectorResult:
        raise NotImplementedError
