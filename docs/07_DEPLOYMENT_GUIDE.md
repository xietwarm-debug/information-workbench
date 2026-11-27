# 07 部署指南（Deployment Guide）

## 1. Windows 本地（推荐，已验证）

```powershell
# 首次
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
# 日常
powershell -ExecutionPolicy Bypass -File scripts\start.ps1          # 前台运行，Ctrl+C 停止
powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -Port 8080 -NoScheduler
powershell -ExecutionPolicy Bypass -File scripts\stop.ps1           # 或按端口强停
```

`setup.ps1` 会：检查 Python → 装后端依赖 → 生成 `.env` → 导入信源库 → 测试网页适配器 → 构建前端。
`start.ps1` 会在缺库/缺前端产物时自动补做，然后启动 uvicorn（默认 `127.0.0.1:8077`）。

**实测环境**：Windows 11 + Python 3.12.14 + Node 25.2.1；`npm run build` 产物 275 KB（gzip 84 KB）。

## 2. Docker Compose

```bash
cp .env.example .env       # 可选填 AI 密钥
docker compose up -d --build
docker compose logs -f workbench
docker compose down
```

- 端口映射为 `127.0.0.1:8077:8077`（**默认不暴露公网**）
- 数据卷：`./data/runtime:/data`（数据库、日志、备份、导出）
- 首次启动自动导入信源库（幂等）
- 容器内健康检查每 60s 打 `/api/v1/health`
- **实际验证情况**：本轮开发环境未安装 Docker，`docker compose` 配置已按官方 schema 编写但
  **未在本机实际构建运行** —— 这一点在 `docs/08_TEST_REPORT.md` 中如实标注为"未验证"。
  在装有 Docker 的机器上按上述命令即可（镜像基于 python:3.12-slim + node:22-slim 多阶段构建）。

## 3. 数据库与备份

```powershell
python scripts\backup.py                     # 备份到 data/runtime/backups/
python scripts\backup.py --list
python scripts\backup.py --restore <file>    # 恢复（先自动备份当前库）
```

也可以用 API：`POST /api/v1/backup`、`POST /api/v1/restore`。
备份使用 SQLite 在线备份 API，WAL 下安全（无需停机）。

## 4. 配置项（`.env`）

| 变量 | 默认 | 说明 |
|---|---|---|
| `IW_HOST` / `IW_PORT` | 127.0.0.1 / 8077 | 默认仅本地 |
| `IW_DB_PATH` / `IW_DATA_DIR` | data/runtime/... | 数据位置 |
| `IW_SCHEDULER` | true | 关闭则只提供 API |
| `IW_CONCURRENCY` / `IW_DOMAIN_INTERVAL` | 4 / 1.5 | 采集并发与单域限速 |
| `IW_HTTP_TIMEOUT` / `IW_MAX_RESPONSE_BYTES` | 25 / 5MB | 网络边界 |
| `IW_BLOCK_PRIVATE_NET` | true | SSRF 防护（禁止访问内网/元数据地址） |
| `IW_AI_ENABLED` / `IW_AI_API_KEY` / `IW_AI_BASE_URL` | false / 空 / openai | AI 开关与端点 |
| `IW_AI_MODEL_*` | gpt-4o-mini | 分任务模型 |
| `IW_AI_DAILY_TOKEN_LIMIT` / `IW_AI_DAILY_COST_LIMIT_USD` | 80 万 / 2.0 | 预算硬闸 |
| `IW_OBSIDIAN_DIR` | 空 | 导出目录 |

配置优先级：**环境变量 > `.env` > 代码默认值**；数据库里的 `app_settings` 覆盖预算/权重/采集参数等运行时可调项。

## 5. 迁移到 Linux 轻量服务器

1. 拷贝整个目录（含 `data/imports/`）或 `docker compose` 部署
2. 若手动部署：`python -m venv .venv && . .venv/bin/activate && pip install -r backend/requirements.txt`
3. 迁移数据库文件（连同 `-wal`/`-shm` 一起，或先备份再复制备份文件）
4. **远程访问前必须做两件事**（本系统默认不做）：反向代理加 Basic Auth 或 OAuth；
   防火墙只放行代理端口。切勿把 uvicorn 直接暴露到公网。

## 6. 定时与开机自启（Windows 任务计划）

```powershell
# 每天 08:00 生成简报（也可由内置调度器在 08:10 自动做）
schtasks /create /tn "IW-Brief" /tr "python E:\Work\search\information-workbench\scripts\collect_once.py --due --limit 10" /sc daily /st 08:00
```

## 7. 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| 页面显示"前端尚未构建" | 未 `npm run build` | `cd frontend; npm run build` 或运行 setup.ps1 |
| `database is locked` | 多个进程同时写 | 已用串行锁规避；确认没有重复启动 uvicorn（多 worker 会重复调度） |
| 采集全是 `RESTRICTED` | 对方 WAF 拦截脚本 UA | 属真实情况，按需人工访问；不要绕过 |
| `AI 未配置` | 未填 `IW_AI_API_KEY` | 填好后重启；无密钥也能正常用其余功能 |
| 端口被占用 | 上次未正常退出 | `scripts\stop.ps1`（按端口找进程） |
| 中文搜索无结果 | 关键词 <2 字或确实没有 | 用 ≥2 字子串；系统会回退 LIKE |
