# 回归报告

| 检查 | 执行环境及结果 |
|---|---|
| 前端生产构建 | TypeScript 与 Vite 构建成功。通过 FastAPI 提供的构建产物再次打开首页并进入发现预览，未捕获浏览器运行时异常。[静态构建烟测](records/production-build-smoke.json) · [构建输出](records/frontend-build.txt) |
| 后端 | 独立检出中使用交付版后端，执行 `python -m pytest -q backend/tests`，629 项通过、237 条警告。[完整输出](records/backend-pytest.txt) |
| 来源工程 | 同一检出中执行 `python -m pytest -q research/v0.6/source_engineering/tests`，64 项通过、3 条警告。[完整输出](records/source-pytest.txt) |
| 阅读与响应式 | 真实 Chromium 操作验证预览、笔记、阅读位置、搜索、报告、音效和减少动效。四种尺寸各覆盖两种主题，48 次观测未发现文档级横向溢出。[逐项记录](records/acceptance-tasks.json) |
| 写入与安全边界 | 使用本机获准来源端口与独立试用数据库；副本初始有 2762 条材料。通过健康接口检查 AI 和调度已关闭。涉及分类、来源准入、证据版本、预算与迁移的既有后端测试随套件运行。 |
| 手动采集 | 三个已获准且到期的来源新增两篇。Our World in Data 有一项返回 ITEM_INGEST_FAILED，另有一篇成功入库。界面展示逐来源结果，可直接阅读成功的新文章。[采集记录](records/reading-checks.json) |

## 范围与限制

测试运行于 Windows 上的 Chromium。手机、平板采用真实浏览器的模拟视口；未测 Safari、Firefox、真机扬声器或跨设备同步。测试套件有依赖和弃用警告，详情见原始输出。预览和阅读器按后端留存的材料展示，原页面导航残文可能随历史纯文本一起出现。原始图表、PDF 版式及复杂数据附件由原文入口承接。

回放发现旧研究任务详情有一次超时，旧部署非白名单端口阻止了写入。换到受支持端口后，旧版的收藏、笔记、手动获取可操作。新版在隔离库上完成写入复测，没有调整 CSRF 检查。单个采集条目失败的内部原因未由采集回执给出，其余来源的成功结果可独立核对。

复现浏览器检查时将数据库复制到 .audit-runtime，关闭 AI 及两类调度，并将本地 5173 的前端代理到对应隔离服务。浏览器脚本会改变副本上的阅读状态，专项脚本会触发手动采集。脚本和实测数据一并保存在 [records](records/)。
