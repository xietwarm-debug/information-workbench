# 前端数据契约

状态：API 专项与构建通过，浏览器操作验收尚待最终记录。

主研究领域、未分类、材料角色、正文分级、未来发布日期与可读一手材料均由服务端先筛选，再计算 total 和分页。Latest 不再扫描最近 1000 条模拟全集，也不再丢弃服务端返回项后沿用原总数。可读视图排除未知/非独立身份、未来条目及无正文材料；“全部”保留这些材料的访问。

API 返回 content_grade、content_source、publisher_role、is_primary_material 和原始出处。前端直接映射 FULLTEXT、PARTIAL、SUMMARY、STRUCTURED、METADATA、MISSING；未知状态保持未知，不根据 600 字等长度阈值宣称全文。长摘要仍为 SUMMARY。已有笔记保存实现未重写。

`test_v063_article_contract.py` 使用 1105 条材料，其中最旧 105 条未分类，分三页完整取回 40/40/25，ID 不重复且总数一致；主领域与次领域过滤分开验证。重复分析结果只 JOIN 最新一条，新增用例证明单篇两次分析仍 total=1、第二页为空。`evidence/pagination-contract.log`：2 passed、6 warnings。该合成快照用于验证超过 1000 条的反例，不冒充生产库原 132 条计数。

构建记录：`evidence/frontend-final-build.log`。最终还需在同一试用快照核对实际未分类数量、默认视图与页码，并完成原文访问、笔记保存/刷新、明暗主题与 1366×768、1920×1080 使用验收。API 测试和构建不能代替这些浏览器操作。
