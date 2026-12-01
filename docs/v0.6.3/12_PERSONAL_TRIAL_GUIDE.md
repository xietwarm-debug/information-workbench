# 受控本机试用交接

最终工程验收见14_FINAL_ACCEPTANCE.md，最终发布裁决交由独立代理。当前服务http://127.0.0.1:8077，数据库为隔离副本.audit-runtime/closeout.db，禁止覆盖生产库。

保持IW_SCHEDULER=false、IW_AI_ENABLED=false、IW_OPPORTUNITY_ENABLED=false、IW_REGISTRY_JS_RENDER=false。只允许已取得当前配置绑定准入的少量来源，本轮副本启用OWID、Carbon Brief及MHRA；107候选不启用。

浏览器重验：在仓库根安装playwright，运行python docs/v0.6.3/scripts/browser_closeout.py及browser_states.py；脚本使用已有Chromium。设置TEMP/TMP为隔离browser-temp由脚本处理。运行前启动隔离后端8077。测试会写入2759、2760、2762的验收笔记，不在生产库执行。

日常观察实际请求/预算拒绝、暂停后请求、429/失败、正文分级、证据失效状态及新增材料发布时间。来源无新内容不高频重试。扩大来源或启用长期无人值守需要另行验收。
