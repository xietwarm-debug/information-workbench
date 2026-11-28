# 12 信源发现与治理（§18/§19）

## 1. 发现通道

从研究任务的高质量结果（`decision=ACCEPT` 且官方/学术域名或质量分 ≥0.6）中提取机构，
按**域名归一**（同一机构多个 URL 不算多个机构），排除社交/聚合/Wikipedia 等非信源。

## 2. 验证

`verify_candidate()`：抓主页 → 从 HTML 中找 RSS/Atom 与栏目链接 → 逐个探测可达性；
状态：
`DISCOVERED → VERIFYING → VERIFIED / NEEDS_ADAPTER / ACCESS_RESTRICTED / VERIFY_FAILED`，
以及人工：`APPROVED / REJECTED / DUPLICATE / LOW_VALUE / SUBSCRIBED`。

## 3. 审核原则（默认保守）

- 只**发现/验证/建议**，**不自动订阅**（`approve` 返回明确提示"未自动订阅"）；
- 批准时写入 Phase 1 结构（Publisher → Channel → Endpoint），不删除既有信源与订阅；
- 用户可配置受控自动订阅策略（本版本只预留，不做默认开启）。

## 4. 动态质量评价（§19）

`source_quality_snapshot()` 计算三个独立指标：
- **静态分**（Phase 1 的 `publisher.score`）
- **动态分**（高价值比例 0.5 + 正文提取率 0.3 + 事件贡献 0.2 − 重复率 0.3）
- 建议：值得提高频率 / 噪声偏高 / 可能已停止维护 / 保持

注意：**更新频率低不等于质量低**；不因文章少而降级；**不自动删除任何信源**。
