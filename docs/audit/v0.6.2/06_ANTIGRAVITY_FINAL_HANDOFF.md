# Antigravity数据正确性交接

本轮不重新设计视觉风格。原UI-01的主机名污染已修，以下是实际固定HEAD残留。

1. Latest未分类最多扫描5×200：本机API132条，UI0条（ui-unknown.txt/png）。增加服务端明确未分类过滤，使用统一搜索/质量/地区/时间条件，返回全量分页总数。
2. 普通领域API匹配primary或secondary，前端又只保留primary，示例AI领域total921而第一页200仅111主域符合。先确定产品语义，在服务端过滤后分页；前端不二次丢行。默认材料视图也必须用对应总数。
3. ArticleCard未返回publisher_role/is_primary_material/content_grade等所需字段，索引排除无法可靠工作。后端提供每篇实际来源角色及证据可读性，前端直接消费。
4. 阅读器contentStateOf按>=600字符推断完整原文，实测arXiv摘要误标。透传并映射content_grade/content_source；明确全文、摘要、部分正文、结构化数据、元数据/缺失，不能只看长度。
5. 笔记3次保存、数据库回读、一次重载通过。保留现有行为，不无故重写。保留原始证据链接、提交/公告日期差异和咨询未生效说明，避免UI把推断包装成已核实。

验收：未分类132全部可分页获取；领域过滤与总数一致；索引/聚合材料真实排除且显示全部可恢复；长摘要仍显示摘要；完整原文正例仍为全文；笔记保存刷新保持。后台的准入、身份、引用失效问题由Harness修，前端不得用文案遮盖。

证据和复现：scripts/ui_api_audit.py、evidence/ui-api-audit.json、ui-unknown.txt/png、task1-saved.txt、task3-reloaded.txt/png。浏览器来自隔离副本，不改生产数据。
