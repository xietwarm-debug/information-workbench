# v0.6.4 两项阻断修复后的独立裁决

**A 通过，批准受控本机个人试用。B 未批准，数百来源长期无人值守尚缺容量和稳定性验收。**

批准的业务代码为 `c5f984aaf36978a9978d7cdd4c8c53c5b6cf6d4b`，对应开发交付 `01f659ab0cfc55f83c571291c7c3273f445fac6d` 和数据库修订 `0019_review_corrections`。两个提交的后端、前端、配置和运行脚本一致。独立核对交付清单的 61 项哈希与字节数。此前对 `8bc0763` 的失败裁决仍保留在原报告。[清单核对](evidence/followup/manifest-check.json) · [原裁决](00_TARGETED_RELEASE_VERDICT.md)

## 两个阻断的复验结果

1. **网页控件退出可读视图。** 425、426 在“全部材料”可找到，详情保留原链接并提示正文缺失，“可读一手材料”按标题查询均排除它们。数据库保留原来的 218 个字符，重复材料 427 也已更正。真实的短法规摘要 1193 和正常法规、统计、研究样本保留。通过真实补抓队列验证，短公告能替换较长的旧模板并留下历史版本。[实际页面和 API](evidence/followup/browser-retry/checks.json) · [短正文及下游测试](evidence/followup/downstream.log)
2. **自报标志不能授予已核实状态。** 独立夹具重放“预计明年作出决定”的逐字引文，未经授权自报的一手角色返回 UNKNOWN，“昨天已生效”的错误主张被拒。受控清单中合法的文章、正文哈希、主张和引文配对通过；仅改变正文后，原配对失效。信号 ID 不匹配时也不采信反证。研究时间线要求针对具体主张的复核，确认区仅列支持该主张的材料。回归同时验证了通稿去重、独立发布者计数及混合证据正反例。[独立夹具](evidence/followup/verify_followup.py) · [实测值](evidence/followup/independent.json) · [研究与事件回归](evidence/followup/downstream.log)

固定快照共 2,762 条材料。修订后有 192 条原始记录、140 条主体声明、261 条原创研究、6 条专业分析、84 条新闻报道、28 条社区信号和 2,051 条角色待核验。原 146 条按 Dataset 元数据入选的 Zenodo 记录保留 32 条，另 114 条等待附件或明确存缴说明，材料及 URL 均保留。#134 保留原始记录，#136、#2543 转待核验。独立检查 1,453 个事件的关联、去重、一手、分析、未知和已核实证据计数。历史研究自动写入的 20 条时间线进展撤下实质状态，库中 23 条时间线的正文、标题、来源及创建时间逐行一致。[快照逐项对账](evidence/followup/snapshot.json) · [时间线及笔记核对](evidence/followup/independent.json)

在固定代码的独立检出目录执行后端 628 项、研究工具 64 项，全部通过；上述专项 32 项包含在后端全量中。生产构建完成。标准空库初始化、0017 升级、已发布 0018 的在线备份升级、重复执行、降级逐字段对比、故障注入、恢复后重跑均通过。原文、笔记、URL、正文版本和来源准入保持完整。107 个第二轮候选在固定库启用数为 0。[后端](evidence/followup/backend.log) · [研究工具](evidence/followup/research.log) · [构建](evidence/followup/build.log) · [跨版本验证](evidence/followup/migration-0017.log) · [0018 增量与回滚](evidence/followup/migration.log)

浏览器首轮启动遭遇端口 8099 已占用（WinError 10048），随后的分页等待超时。释放端口并独占运行原脚本后，20 组检查全部通过，包含分页、原链接、笔记写入与刷新、历史报告、AI 部署状态及六个原始正反例。另行尝试的非标准 18099 端口在写入时收到 403；批准的启动配置使用下文指定的本机端口。F-02 禁用期间回环接收端实收 0 次，独立模拟启用进程恰好收到 1 次合成请求。[端口冲突](evidence/followup/browser/server.log) · [独占重跑](evidence/followup/browser-retry.log) · [接收端计数](evidence/followup/ai-loopback.json)

## 如何开始本机试用

在 Windows 开发工作树根目录运行。以下路径对应本次验收机器，`$releasedCopy` 指向按原固定快照生成的 0018 审计副本。首次准备运行副本时另建目录；后续启动继续使用同一个 trial.db，笔记保存在其中。

```powershell
Set-Location 'E:\Work\Knowledge-OS\information-workbench-v064'
$python = (Resolve-Path '..\information-workbench-v063\.venv\Scripts\python.exe').Path
$releasedCopy = (Resolve-Path '..\information-workbench-v064-targeted\.audit-runtime\migrated.db').Path
$trialDir = Join-Path $env:LOCALAPPDATA 'InformationWorkbench\v064-local-trial'
New-Item -ItemType Directory -Path $trialDir -Force | Out-Null
$env:IW_DATA_DIR = $trialDir
$env:IW_DB_PATH = Join-Path $trialDir 'trial.db'
$env:IW_AI_ENABLED = 'false'
$env:IW_AI_API_KEY = ''
$env:IW_REGISTRY_JS_RENDER = 'false'
$env:IW_OPPORTUNITY_ENABLED = 'false'
$env:IW_SCHEDULER = 'false'
$env:IW_REGISTRY_SCHEDULER = 'false'
if (!(Test-Path -LiteralPath $env:IW_DB_PATH)) {
    & $python docs/v0.6.4/scripts/verify_review_corrections.py --snapshot $releasedCopy --output-copy $env:IW_DB_PATH
    if ($LASTEXITCODE -ne 0) { throw '副本验证失败，请使用新路径重新从备份恢复。' }
}
& $python -c "import os,sqlite3,pathlib; c=sqlite3.connect(pathlib.Path(os.environ['IW_DB_PATH']).resolve().as_uri()+'?mode=ro',uri=True); assert c.execute('select version_num from alembic_version').fetchone()==('0019_review_corrections',)"
if ($LASTEXITCODE -ne 0) { throw '试用库版本不符。' }
npm --prefix frontend run build
if ($LASTEXITCODE -ne 0) { throw '前端构建失败。' }
& $python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8099
```

打开 `http://127.0.0.1:8099`，在设置页确认“部署强制关闭”和实际关闭。允许在个人副本中阅读、检索、筛选和分页，检查原文链接，编辑个人笔记，查阅事件、带复核状态的历史简报及研究报告。待复核材料、身份未决的来源和旧结论保留其标识。真实 AI、JS 采集、机会生成、自动调度及第二轮候选继续关闭。此次批准限于本地个人副本。

**停止条件**：若服务监听到非回环地址、AI 或任一受限功能开启、候选被启用、笔记刷新后丢失、空壳重现为全文或无受控记录的具体主张显示已核实，按 Ctrl+C 停止服务，保存副本和日志，再从独立备份核对。端口已占用或启动校验失败时，先解决原因再启动。
