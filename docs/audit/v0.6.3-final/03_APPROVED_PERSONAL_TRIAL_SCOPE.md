# 个人试用范围

**当前未批准试用。** F-01、F-02 修复并经独立复验后，才可根据新裁决采用以下候选边界；这不是启动许可。

仅 127.0.0.1；只在备份及可恢复的本机数据库上使用。只允许有限、显式、预算受约束并逐条持有当前配置绑定准入的采集，阅读、搜索、证据追溯与保存笔记。快照中的候选名单为 Our World in Data (`src_oqo4lhpvdoant6g7`)、Carbon Brief (`src_reg6lgdayyvcecgz`) 和 MHRA (`src_ynmnhfs2ss2qfyo3`)；这三条仅表示历史通过 probe/admission，并不使其所有文章成为一手事实。启用前必须重新检查当前配置准入和试用条件。Microsoft Research 2759 是此前真实新增，但在该快照未列为当前启用来源。107 条第二轮候选继续隔离。

拟保留 `IW_SCHEDULER=false`、`IW_REGISTRY_SCHEDULER=false`、`IW_OPPORTUNITY_ENABLED=false`、`IW_REGISTRY_JS_RENDER=false`，并确保 AI 真实调用门禁关闭。当前版本的 `IW_AI_ENABLED=false` **单独不足**；不得沿用它作为安全保证。修复前没有批准的启动方法。

批准后如出现未准入来源请求、超预算或暂停后继续请求、意外模型调用、正文或笔记丢失、证据失效仍标核实、二手信息冒充一手、迁移恢复异常，应立即停止采集并保留日志和备份。建议连续七天每天记录来源准入变更、手动采集次数及实际/预算请求数、暂停后的请求、429/失败、正文等级、证据失效、笔记保存恢复及备份恢复；无新内容时不高频重试。
