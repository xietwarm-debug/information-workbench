# 从一篇文章开始

1. 打开「今日」。点一篇标题，先看来源、时间、摘要或正文节选。没有合适材料时，选择「全部文章」或「获取新信息」。
2. 在「发现」输入关键词后按回车，或选择一个领域。打开预览后用上一篇、下一篇切换。按 Esc 回到原来的列表位置。
3. 点「打开阅读器」阅读全文。在「阅读设置」里调整字号、行距、栏宽，或查找正文。点发布机构旁的原文链接可核对 PDF、数据集、图表或完整政策文件。
4. 值得保留的文章点「收藏」，准备以后读的点「稍后阅读」。再次点击可以撤销。在正文中选中文字可划线或引用到笔记。点「笔记」写下自己的判断，再点「保存笔记」。
5. 到「知识库」查找收藏、笔记和最近阅读。首页的「继续阅读」可恢复当前浏览器里最近一次未读完的文章。换设备后本机的划线、位置和阅读历史不会随数据库迁移。
6. 在「研究」打开历史报告，可顺着报告进入所属任务核对证据。「我的关注」展示跟踪事件在指定时间内的进展。模型关闭时仍可查看历史成果。
7. 点「设置」调整外观和音效，试听后可关闭音效。手动获取只检查当时已获准且到期的来源，逐项结果会说明新增、重复、跳过或失败。

## 连接模型

在「设置 → 模型连接」选择服务商文档对应的接口协议。

| 协议 | 地址示例 | 服务端密钥 |
|---|---|---|
| OpenAI Chat Completions | `https://api.openai.com/v1` | `OPENAI_API_KEY` |
| OpenAI Responses | `https://api.openai.com/v1` | `OPENAI_API_KEY` |
| Anthropic Messages | `https://api.anthropic.com/v1` | `ANTHROPIC_API_KEY` |
| Gemini generateContent | `https://generativelanguage.googleapis.com/v1beta` | `GEMINI_API_KEY` |
| Ollama | `http://127.0.0.1:11434` | 本机可免密 |

DeepSeek 和通义千问的 OpenAI 兼容接口选 Chat Completions，再选择或填写对应服务根地址。LM Studio 本地兼容服务也可选该协议。自建网关或其他兼容平台请将服务端 `.env` 的 `IW_AI_BASE_URL` 和 `IW_AI_API_KEY` 配成一对。修改环境变量后重启后端。

填写该账户或本地实例上实际可用的模型标识，点「保存模型连接」。需要按任务区分时，展开「分任务模型与 JSON 输出」。五个任务的空白项沿用默认模型。「调用开关与每日预算」独立保存。部署明确设置 `IW_AI_ENABLED=false` 时仍可编辑连接，实际调用保持关闭。

## 本地启动

在配置好项目 Python 依赖的环境中，从仓库根目录运行以下 PowerShell 命令。首次安装可先按仓库说明运行 `scripts/setup.ps1`。验收时使用独立数据库副本。

```powershell
Push-Location frontend
npm ci
npm run build
Pop-Location
$env:IW_AI_ENABLED = 'false'
$env:IW_REGISTRY_SCHEDULER = 'false'
.\scripts\start.ps1 -NoScheduler
```

打开 [本机工作台](http://127.0.0.1:8077)。个人笔记保存在工作台数据库，设置中的备份可用于保留这些资料。
