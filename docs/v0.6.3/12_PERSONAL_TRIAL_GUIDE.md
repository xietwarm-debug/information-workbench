# 隔离个人试用指南（等待浏览器验收）

当前仅建议独立复审及隔离副本验收，不覆盖生产库。先按02部署报告安装迁移并保留一致性备份。后端仅监听127.0.0.1。试用副本服务地址http://127.0.0.1:8099。

本轮逐条准入范围：Microsoft Research Blog、Federal Reserve press_all、PostgreSQL versions.rss、UK CMA Cases。具体source_id与端点见09快照。其他来源与第二轮107候选不批量启用。

保持IW_SCHEDULER=false、IW_AI_ENABLED=false、IW_OPPORTUNITY_ENABLED=false、IW_REGISTRY_JS_RENDER=false。仅显式有界调度；每天观察实际请求数/预算拒绝、暂停后请求、来源失败/429、正文分级、待核验证据及新增材料时间。没有新材料如实记录。

浏览器连接恢复后，在同一新增批次完成阅读→核对原文→笔记保存→刷新，并记录两种主题和1366×768/1920×1080。尚缺经济/政策新增研究任务，不把旧材料当作完成凭据。最终独立复审通过前不扩大无人值守运行。
