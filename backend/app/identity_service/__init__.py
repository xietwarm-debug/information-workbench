"""
identity_service —— 来源身份的**唯一、版本化**解析服务（v0.6.2 Phase C）

审计结论（02_SOURCE_IDENTITY_AUDIT.md / identity_defects.json）：
  * ID-01：身份修复没回写交付数据，融合文件与运行库 70 条机构 ID 不一致；
  * ID-02：生产 `organization_id_for` 按域名、研究侧按平台名单+名称 slug，同一输入两个键；
  * ID-03：事件/弱信号独立性只认旧 `pub_id`，不读 `organization_id`/`publisher_role`；
  * SIG-04：正文前 450 字符提到别人的论文就把两份独立评议合并成一份材料。

本包的定位：**规则在文件里，算法只在这里**。
  * `config/source_identity.rules.v1.json` 是唯一真源（带 `version`，可审计、可回滚）；
  * `identity_service.rules` 负责读规则 + 归一化原语；
  * `identity_service.resolver` 是生产侧唯一解析实现；
  * `research/v0.6/source_engineering/src/se_v06/registry.py` 通过 `importlib`
    加载同一个 `resolver`（不复制算法、不再各自硬编码平台域名）。

对外只暴露这几个入口：

    from app.identity_service import resolver, rules
    resolver.resolve_organization("National Bureau of Statistics of China", "https://stats.gov.cn")
    resolver.resolve_publisher("Xinhua", "https://xinhuanet.com")
    resolver.resolve_material(url=..., canonical_url=..., title=..., body=..., meta=...)
    resolver.classify_reference(url=..., meta=..., body=...)
    resolver.resolve_independence(organization_id=..., publisher_role=..., source_group_id=...)
    rules.describe()      # 当前规则版本 / 哈希 / 条目数
"""
from __future__ import annotations

from . import resolver, rules
from .resolver import (IndependenceResolution, MaterialResolution, OrganizationResolution,
                       PublisherResolution, ReferenceClassification, classify_reference,
                       resolve_independence, resolve_material, resolve_organization,
                       resolve_publisher)

__all__ = [
    "rules", "resolver",
    "resolve_organization", "resolve_publisher", "resolve_material", "classify_reference",
    "resolve_independence",
    "OrganizationResolution", "PublisherResolution", "MaterialResolution",
    "ReferenceClassification", "IndependenceResolution",
]
