# 准入与请求控制

状态：实现及专项回归已落地，最终固定提交回归待汇总。本报告不单独构成本机试用放行。

PATCH 在 SQLite 写事务中先形成最终状态，再执行准入；非法角色、许可或适配器配置变更会回滚。暂停、退役及失效状态关闭 enabled，不要求先通过启用准入。需要人工理由的变更以异常退出事务，避免错误响应后仍提交部分字段。

`configuration_fingerprint` 绑定端点、适配器配置、发布者、机构、角色、独立性键、分组、访问许可与认证说明；排除观测时间 `legal.last_probe_at`。回执包含规则版本和探测证据。候选认领、执行及每次网络请求检查当前配置与回执。升级库 enabled 的物理默认值仍为 1，但仅设置 enabled 不能获得调度资格；0016 没有重建来源表。

Registry、probe、legacy 使用共同的 RequestContext/HttpClient，逐次发包检查预算、取消和截止时间。计数覆盖重定向、重试、robots 与详情；发包前拒绝不计为实际请求。受控 HTTP 服务器检查命中数，而非仅检查辅助函数返回值。具体断言见 `backend/tests/test_v063_request_control.py` 与 `test_v062_budget.py`。

专项记录：`evidence/request-final-utc.log` 为 32 passed、82 warnings；`evidence/probe-checkpoint-regression.log` 为 29 passed、140 warnings。warnings 主要为 feedparser 时间字段兼容弃用，不能解释为新增请求失败。部署/准入/注册中心组合 56 passed 见部署报告。

真实采集暴露的补修：UTC 字符串原先转换为本机时间，导致未来探测误判；现统一转 naive UTC，正例覆盖 Z、+08:00 与 aware datetime。探测不再使用采集条件请求头，且其响应 ETag/Last-Modified 只留在探测记录，不推进未入库内容的采集检查点。第一轮失败记录保留于 `personal-trial-collection.json`，不得与后续成功片段拼接。

边界：JS 渲染维持禁用；受控服务器测试不是恶意浏览器子请求安全证明。实际来源授权、身份和探测过期仍必须重新验证。直接修改数据库不属于支持的配置操作。
