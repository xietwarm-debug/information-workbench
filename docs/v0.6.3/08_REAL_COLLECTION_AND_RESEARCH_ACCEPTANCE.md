# 同批真实采集验收

使用生产库一致性备份的隔离副本personal-trial-3.db，真实probe→admission→run_due_sources。4个来源全部准入，24次上限内发出15次请求；2758→2759，唯一新增微软研究2026-11-30文章“Forgotten, or just hidden? Stress testing how AI models unlearn”，article_id=2759，FULLTEXT，10248字符。Fed/PostgreSQL/CMA本轮未新增；不以历史材料冒充新增情报。

同批API读取正文、保存笔记及独立GET重读一致；见trial-api-acceptance.json。API动作不等同用户浏览器验收。

前两轮失败原样保留：探测污染采集ETag已修复；旧gap引用JSON文本导致补全异常已修复。第三轮无该异常。不得拼接不同批次为一次成功验收。

浏览器工具实测报告Local browser access is unavailable for this chat，库存browsers为空。浏览器阅读/原文核对/笔记重载、双主题双尺寸、3个完整研究任务和人工操作数量均NOT_TESTED。已请求恢复连接，当前不放行A。
