# 08 原始来源追溯（§12）

## 1. 两级策略

1. **优先直连被引用材料**：`ingest` 与事件档案里已有的 URL/DOI/arXiv 会被
   `source_identity` 识别；研究任务优先用 `official_site` 适配器在官方域名内定向检索。
2. **引用缺失时才定向搜索**：按"机构名 + 官方公告/原文/PDF/数据集"生成查询。

## 2. 身份识别（与 4.5 共用）

`DOI` / `arXiv ID` / 新闻稿指纹（标题+首段 shingle）/ URL 完整路径哈希 / 标题指纹。
同一身份组内的页面视为**同一原始材料**，只能算 1 个独立来源。

## 3. 传播关系（现状与限制）

- 能识别：同 DOI 多站点、同 arXiv ID 镜像、逐字同稿（`ECHO` + `DUPLICATE`）；
- **未实现**：跨语言改写转载的传播链还原（需要更强语义比对，列入 v0.5）；
- 对无法追溯到原始出处的说法：事件档案里标 `SOURCE_CLAIM` 或 `INSUFFICIENT_EVIDENCE`，
  并在缺口里生成 `MISSING_PRIMARY_SOURCE`。
