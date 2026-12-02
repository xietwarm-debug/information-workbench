# F-02 部署层 AI 禁用门禁

独立审计在 6eed348 的快照副本中记录了 IW_AI_ENABLED=false、数据库 ai.enabled=true 且存在合成密钥时有效开关仍为 true。见审计分支的 evidence/ai-gate-check.json。本次复验使用独立 SQLite 测试库和 httpx.MockTransport。

## 调用契约

应用进程启动时从环境载入部署开关。显式 false、0、no、off 以及其他非空且不在允许列表的值强制关闭。部署开关未设置或为空时沿用数据库偏好。允许列表为 1、true、yes、on，忽略大小写及两端空白。有效调用要求同时满足三项条件：部署允许、用户启用、有环境密钥。更改部署环境后须重启进程。

设置 API 分别返回 requested_enabled、deployment_forced_disabled、enabled。持久化设置仍可保存用户偏好。正式 OpenAI 兼容客户端在模型选择前以及每次 HTTP 尝试前读取有效配置，拒绝时抛出 AiNotConfigured。队列执行与当日预算读取同一有效开关。已知任务按模型配置路由，缺省任务回落到 classify，调用者也可指定模型名。

## 可复验的网络边界

| 场景 | 测试行为及观察 |
| --- | --- |
| 显式禁用、有合成密钥、数据库偏好 true | 正式客户端报 AI_DEPLOYMENT_DISABLED；未创建传输客户端 |
| API 重新启用、服务重启 | 第一进程创建数据库并保存 true 和待处理文章；第二进程使用同库，以 false 启动应用，PUT 再次保存 true。偏好为 true、有效值 false |
| 重启后执行已排队文章 | 正式 SQL 队列选出文章 1，实际执行报告 1 条 AI_DISABLED，模拟传输计数 0 |
| 直接调用、缺省任务模型、显式备用模型 | 重启后的同一正式客户端逐个拒绝三次调用，模拟传输累计 0 |
| 重试前变为禁用 | 获准的第一次模拟请求返回 429，同时启用部署否决。重试收到 AI_DEPLOYMENT_DISABLED；请求列表仍只有第一条 |
| 合法启用 | 一次模拟 POST /v1/chat/completions，成功解析 JSON |
| 无密钥或用户偏好关闭 | 参数矩阵验证有效值 false |

复验命令为 `python -m pytest backend/tests/test_v064_ai_veto.py -v`。13 项通过。重启、队列与备用模型联合测试对传输计数做断言。AI 服务端均未收到真实请求。原错误与修正后的专项运行见 [当前原始日志](evidence/ai-veto-final.log)、[旧启用夹具失败日志](evidence/ai-regression.log) 和 [修正后历史回归](evidence/ai-regression-2.log)。

继承的预算及记账正例显式设置了部署允许，仍检验原有费用上限、重试、调用记账和累计花费断言。重试测试的异常断言已改为精确匹配部署禁用原因。用户设置、队列和最终传输的负例另外覆盖部署否决。
