# v0.6 信源注册中心 —— 独立安全与回归审计

- 审计对象：`E:\Work\search\information-workbench`，分支 `dev/v0.6`
- 审计范围（代码基线）：`e3001c6..a9c8586`（`a9c8586` = `fix(registry): 漂移事件表纳入正式迁移 0013`）
  - 说明：审计期间 HEAD 从 `b16773d` 前移到 `a9c8586`（父代理在此期间提交）。本报告的代码结论按 **`a9c8586`** 复核；`backend/` 侧对该区间新增文件无差异（仅新增 `0013_v06_drift_events.py`，见 §3.7）。
  - 工作树在审计期间另有未提交修改：`CHANGELOG.md` / `README.md` / `docs/v0.6/source_engineering/10_PRODUCTION_INTEGRATION_HANDOFF.md`（文档，不含代码路径）。
- 审计方式：只读 + 本地实测（18 个可复现脚本见 `_notes/audit_harness/`，命令见 §5）。**未修改任何产品代码**；对运行时 DB 只做 `mode=ro` 读取。
- 环境：Windows，`.venv`（仓库根，非 `backend/.venv`——任务书里的路径不存在，已按根 venv 执行）。

---

## §1 结论

**PASS WITH FIXES（有条件通过：P0-1 与 P1-1…P1-4 必须在任何发布/演示前修复）**

- 安全主轴（SSRF、密钥、SQL 注入、路径穿越、反序列化、XSS）**设计正确且实测有效**：全链路只有一个 SSRF 入口 `registry/fetch.py::assert_safe_url`，12 种适配器的所有出网路径都实测经过它；逐跳重定向（含 `file://`、协议相对、私网）全部拦截；`127.0.0.1 / 169.254.169.254 / [::1] / 解析到 10.x 的域名` 全部拒绝（端到端 probe 也是 policy 拦截、零出网）。
- 但存在 **1 个 P0（新功能主列表在正常运行后会 500）**、**7 个 P1**（资源耗尽 3 个、未授权暴露/CSRF 1 个、凭据落库 1 个、latent SSRF 1 个、robots 无上限读取 1 个），其中 P0-1 与 P1-4 会直接影响「能否交付」。
- 回归面干净：292 passed / 292 collected；v0.5 端点全部 200；`backend/app/events/` 与 `articles` 写入链路零 diff；前端既有页面零 diff、既有路由零增删；活库计数与 v0.5 基线一致。

统计：**P0 × 1、P1 × 7、P2 × 6、P3 × 3**。

---

## §2 严重问题

### P0-1 `GET /api/v1/registry/sources` 与详情页在「任一源进入退避」后必然 500（时区混用）

- **位置**：`backend/app/registry/service.py:263`（`health_payload`），调用点 `service.py:327`（`source_card` 内不带 `now`）；`now` 默认取 `app/models.py::utcnow()`（**aware**），而 `source_health.backoff_until` 从 SQLite 读回是 **naive**（写入口 `health_service.py:529 / 551 / 797` 全部是 naive）。
- **复现**（已实测，见 §5 的 `_audit_backoff_api.py` / `_audit_dtbug.py`）：
  1. 导入一个源（任意 `https://` 入口），`POST /api/v1/registry/sources/{id}/probe?force=true`，让它 **DNS/超时/5xx 失败**（`health_service.py:524-529`：`http_status is None` 也算 transient）；
  2. `GET /api/v1/registry/sources` → **500**，日志：
     `TypeError: can't compare offset-naive and offset-aware datetimes`（`service.py:263: elif backoff_until and backoff_until > now`）。
  3. 详情 `GET /api/v1/registry/sources/{id}`（`service.py:505` → `source_card`）同样 500。
- **影响**：注册中心列表页/详情页（v0.6 主界面）在**第一次普通失败后**就整页不可用；活库现有 41 个 `degraded`、8 个 `dead`，调度器 `registry_collect` 每 5 分钟一跑，**上线即触发**。审计时活库 `source_health.backoff_until` 恰好全为 NULL（`COUNT=0`），所以截图期侥幸没暴露——这是典型的「演示态可用、运行态崩塌」。
- **修复建议（最小改动）**：`health_payload`/`source_card` 内统一用 `_naive(now)`；或让 `health_payload` 的默认 `now = datetime.now(timezone.utc).replace(tzinfo=None)`；并在 `source_card` 调用处显式传 `now`。补一条回归测试：`backoff_until` 非空时列表/详情返回 200 且 `health.state == "backoff"`。

### P1-1 robots.txt 取回没有大小上限（读到内存后再截断）

- **位置**：`backend/app/registry/fetch.py:681-685`——`r = c.get(url, timeout=timeout); body = r.content[: 512*1024]`。
- **复现**：本地服务端返回 120 MiB 的 `/robots.txt`（`_audit_net2b.py`）：
  `code=200 returned_len=524288 rss_before=38.5 after=164.3 delta=+125.8 MiB 0.3s`。
- **影响**：注释声明的「固定 512KB 上限」是**事后切片**，实际把整个响应读进内存；每次 probe 都先取 robots（`probe_service.py:375`），调度器每 tick 每源都取 → 单个恶意/异常站点即可让常驻进程 RSS 翻倍甚至 OOM。对照：主取回路径是流式截断的（同一次实测 `bytes=16777216 truncated=True rss delta=+16.4 MiB`），说明缺口只在 `get_text_probe`。
- **修复建议**：`get_text_probe` 改用 `c.stream("GET", url)` 累计读取，超过 512 KiB 立即 `break`（与 `HttpClient.get` 同一模式）；顺带限制 `Content-Length`。

### P1-2 PDF 内置抽取器的 zlib 解压无上限（压缩炸弹）

- **位置**：`backend/app/registry/adapters/pdf.py:169`（`body = zlib.decompress(body)`），入口 `pdf.py:230 extract_pdf_text`，被 `probe_service.py:514-517`（详情页探测）与 `adapters/pdf.py` 的 `probe/collect` 调用。
- **复现**（`_audit_net2b.py`）：构造 122,289 字节的 PDF，内含 122,215 字节的压缩流，目标展开 80 MiB：
  `pdf_size=122289 compressed_stream=122215 expands_to=80 MiB (ratio 686x)` →
  `ok=True chars=50331647 rss delta=+5.6 MiB cpu=10.2s`（*输出 50 MB 文本、单次 10.2 秒 CPU*）。
- **影响**：单响应体上限 16 MiB（`fetch.py:35`），按 686–1030x 放大，**最坏可申请到 ~11–16 GiB** 内存并在探测线程里长时间占 CPU（> tick 50s 截止）；触发条件是「某源入口/详情页返回恶意 PDF」，无需任何凭据，属远程内容诱导的 DoS。
- **修复建议**：`zlib.decompressobj().decompress(data, max_length=…)` 限制输出（如 8 MiB）+ 限制循环次数（`pdf.py:165` 的 `[: max_pages*8]` 之外再加字节预算）；`fitz/pypdf` 分支已有 `max_pages`，同样加进程内时间/内存预算。

### P1-3 导入：上传无大小/条数上限，且 dry-run 把整份解析结果写进数据库；commit 单事务长持写锁

- **位置**：`backend/app/api/registry.py:397-409`（`_read_upload` 一次性 `await value.read()`）、`:448`；`import_service.py:683`（`payload=records` 写入 `import_batches`）、`:297-323 load_records`、`:603-622 plan()`（每记录一次 `find_existing` 查询）、`:781-830 commit_batch`（一个 `session_scope` 写完整个批次）。
- **实测**（`_audit_import2.py`，58.0 MiB / 20,000 条 JSON）：
  - dry-run：`4.8s`，RSS `+152.6 MiB`（≈2.6× 输入）；
  - 落库后 `import_batches.payload = 60,780,000 bytes`（**一次 dry-run 即写入 60 MB 行**），DB 文件 `236,052,480 bytes`；
  - commit：`42.3s`（created=20000）；
  - 并发写：另一连接的小 UPDATE **等待 10.19s**；换 20k 批次（commit 39.0s）时并发写直接
    `OperationalError: database is locked`（32.8s 后失败）→ API 500。
- **影响**：①无上限上传 + 全量 payload 落库 ⇒ 重复 dry-run 可把库撑爆（磁盘 DoS，且是**跨站可触发**，见 P1-4）；②导入期间所有写路径（采集入库、调度器、人工复核）被 SQLite 写锁堵到 `busy_timeout=30000` 后报错 500。
- **修复建议**：上传体积上限（如 8 MiB）+ 记录条数上限（如 5,000）；`import_batches.payload` 只存摘要/哈希与 diff，不存全量；commit 分批提交（每 500 条一个事务）；dry-run 用 `find_existing` 批量预取（一次 `IN` 查询）替代 N 次单查。

### P1-4 新端点无认证 + 无 CSRF 防护，`text/plain` 跨站即可触发写入（SSRF-as-a-service 的入口面）

- **位置**：`backend/app/main.py`（无任何认证/CSRF 中间件，CORS 只白名单 4 个本机 Origin 但**不阻止**简单请求）；`api/registry.py:418-454`（`import_dry_run` 对非 multipart/JSON 的请求**直接读取原始 body 当 JSON 解析**，`:448`）；`api/registry_health.py:53-150`（probe / probe-batch）。
- **实测**（`_audit_csrf.py`）：带 `Origin: https://evil.example`、`Content-Type: text/plain`（CORS 简单请求，**不触发预检**）POST 到 `/api/v1/registry/import/dry-run`：
  `text/plain import/dry-run -> 200 ...`，随后 `import_batches rows written by the cross-site POST: 1`。
  （`probe-batch` / `PATCH` 因需要 JSON body 返回 422；`probe` 为 POST 无 body，可被跨站触发但需已知 `source_id`。）
- **影响**：本机任意浏览器打开的恶意页面，可让本地服务**写入数据库/发起对外探测**（结合 P1-3 可放大为磁盘/内存 DoS）。整个应用 v0.5 起就无认证（`grep Depends/HTTPBearer` 结果为空，属设计选择），但 v0.6 新增的 `import` / `probe` / `probe-batch` 把「任意 URL 出网探测 + 大体积落库」暴露给了这条无鉴权面——**SSRF 本身被守卫挡住了**（实测见 §4.2），因此定性为「匿名可触发的写/探测服务」，而非直接读内网。
- **修复建议**：①`import_dry_run` 只接受 `multipart/form-data` 与 `application/json`（拒绝其他 content-type）；②对所有 `POST/PATCH` 校验 `Origin`/`Sec-Fetch-Site`（缺省拒绝），或要求自定义头 `X-IW-Client`（简单请求无法伪造）；③`IW_HOST` 非 127.0.0.1 时强制要求 token。

### P1-5 `api_auth` 的 `query_key` 把密钥写进 URL → 落进 `probe_runs.final_url`

- **位置**：`backend/app/registry/adapters/api_auth.py:74-83`（`endpoint_url = "%s%s%s=%s" % (…, extra_query, token)`）→ `fetch.py:759`（`out.final_url = str(resp.url)`，含 query）→ `probe_service.py:429`（`record["final_url"]`）→ `probe_service.py:162`（`final_url=(record.get("final_url")…` 写入 `probe_runs.final_url`，`registry/models.py:238 String(1000)`）。
- **实测**（`_audit_token_leak.py`，`AUDSRC_TOKEN=SUPERSECRET-TOKEN-1234567890`）：
  `server saw path: ['/api/items?api_key=SUPERSECRET-TOKEN-1234567890']`，
  `result.final_url = http://127.0.0.1:1370/api/items?api_key=SUPERSECRET-TOKEN-1234567890`，
  `token in final_url ? True`。
- **影响**：直接违反 `api_auth.py` 文件头声明的红线「密钥不落库、不进日志、不进 probe_runs」。凭据会以明文进入 SQLite（备份/导出/`GET /registry/sources/{id}/probes` 的 record 都可见）。当前 141 条源**没有** `query_key` 配置（实测 `sources with adapter_config.query_key: 0`），属 latent 缺陷。
- **修复建议**：禁止 `query_key` 模式（只允许请求头）；或在 `FetchOutcome`/`AdapterResult` 层统一做 `redact(url)`（把已知 `auth_env` 的值替换为 `***`），落库前再兜一层 `service.redact_secrets`。

### P1-6 `js_render`（Playwright）绕过逐跳 SSRF 与子资源控制（latent）

- **位置**：`backend/app/registry/adapters/js_render.py:40-65`（`page.goto(url, wait_until="networkidle")`），注释明确「SSRF 校验由调用方做，这里不再重复」（`:45-46`）。
- **影响**：`probe_service.py:358` 只校验**入口 URL**；Playwright 会自行跟随 30x（不再逐跳校验）并加载页面内 `<img>/<script>/<iframe>/fetch()` 指向的任意地址（含 `169.254.169.254`、内网段、`http://127.0.0.1:<port>`）。当前环境未安装 Playwright（`playwright_available()` 为 False，实测 `assert_calls=0 / ADAPTER`），因此**现在不可利用**；一旦按文档 `pip install playwright` 并 `adapter_config.enabled=true`，逐跳 SSRF 与「浏览器侧内网探测」立即回归。
- **修复建议**：渲染前后各校验一次 `page.url`；用 `route.abort()` 拦截所有非 `endpoint_url` 同源请求（或直接断网，只渲染首文档）；在 `js_render` 文档里把这条写成必须先实现的护栏，而不是「由调用方负责」。

### P1-7 `identity.source_id_for("")` 抛 ValueError → `import/dry-run` 500（无错误信封）

- **位置**：`backend/app/registry/import_service.py:333-335 record_key()` → `identity.py`（`raise ValueError("empty id key for %s" % kind)`），经 `/registry/import/dry-run`（任意缺少 `source_id`/`endpoint` 的记录）触发。
- **实测**：`Content-Type: text/plain` + `{"content":…}` 之类不含记录键的 body → 日志 `ValueError: empty id key for source`，客户端得到 **500 `INTERNAL_ERROR`**（应为 422 `IMPORT_FORMAT_ERROR`）。跨站简单请求因此也能稳定打出 500（日志噪音 + 异常路径）。
- **修复建议**：`record_key` 对空 key 返回 `None`/占位并在校验期报 `MISSING_FIELD`；`_do_dry_run` 外层捕获 `ValueError` 转 422。

---

## §3 中低风险与加固建议

| 编号 | 级别 | 位置 | 问题 | 建议 |
|---|---|---|---|---|
| P2-1 | P2 | `fetch.py:134-151` vs `:730` | DNS rebinding TOCTOU：`assert_safe_url` 解析一次，`httpx` 连接时**再解析一次**，两次之间可被换成内网 IP | 把校验得到的 IP 固定下来（`httpx` 自定义 transport / `--resolve` 等价物），或在校验与连接间复用同一 DNS 结果 |
| P2-2 | P2 | `fetch.py:415-451` | `HostRateLimiter` 是**每个 HttpClient 实例**各一份；`probe_many(concurrency=4)`、调度器 4 线程 → 同主机仍是并发打 | 改成进程级 `host -> next_allowed` 全局表（带锁），或按需串行化同 host 的源 |
| P2-3 | P2 | `import_service.py:785` | 同一批次并发 commit：两个请求都返回 `committed`（读-判-写跨 session），行级 diff 保证不重复建行，但状态守卫未生效 | `UPDATE import_batches SET status='committing' WHERE batch_id=? AND status='dry_run'` 再用 rowcount 判定 |
| P2-4 | P2 | `api/registry.py:214-230` + `:302-308` | 状态迁移的「预检」与「实际写入」在两个事务里：并发 PATCH 时 `service.transition` 会抛 `ValueError`（非 `RegistryError`）→ 未捕获 → 500 | 捕获 `ValueError` 转 409；或用 `BEGIN IMMEDIATE` 把预检+写入合成一个写事务 |
| P2-5 | P2 | `api/registry.py:371-394` | `_parse_multipart_fallback` 用 `email` 解析任意字节，无体积上限（与 P1-3 同源） | 与 P1-3 的体积上限一起做；或直接要求 `python-multipart` |
| P2-6 | P2 | `registry_runner.py:218-235` | `pool.map` 会把**全部**认领项跑完才返回；`deadline` 只在任务**开始前**判一次，已在跑的任务不被中断 → tick 可超过 50s（代码里已统计 `tick_overrun_count`，属已知） | 用 `future.cancel()` + 单请求级 `total_deadline_s`（已有 40s）收敛；或把 deadline 下传到适配器预算 |
| P3-1 | P3 | `service.py:816-820` | `search_clause` 用 `like = "%%%s%%" % q` 且未转义通配符：传 `q=%` 得到 `LIKE '%%%'`，语义上匹配**全部行**（`q=_` 同为单字符通配）。代码级判定（无注入风险，仅语义/口径问题：空/畸形搜索词会退化为全表扫描）。审计中 `q=%` 那次请求因 P0-1 先 500，未取得干净的对比数据 | `q.replace("%","\\%").replace("_","\\_")` + `.like(like, escape="\\")` |
| P3-2 | P3 | `api/registry_health.py:205-207` | `health/overview` 为拿「漂移未结数」构造 `drift_events(limit=500)` 全量列表再 `len()` | 用 `COUNT(*)` 查询 |
| P3-3 | P3 | `health_service.py:281-308` | `enqueue_review` 的 `evidence_refs=[str(evidence)[:800]]` 存 Python repr（单引号 dict），不可被机器解析 | 存 JSON 字符串 |

**已核对无问题的项（不作为缺陷）**：SQL 全部走 SQLAlchemy 绑定参数/`?` 占位（`fetch.py:504/522` 与 `health_service` 的字符串拼接只拼常量列名）；上传文件名 `filename` 只用于判断 `.csv` 后缀与审计字段，**从不用于拼路径**（`_decode_upload`），实测 `../../evil.json`、`..\..\evil.csv`、`/etc/passwd` 均无副作用；`git ls-files` 中**没有 `.env`**（只有 `.env.example`，密钥字段为空），新代码/`docs/v0.6`/`research` 中无 `sk-*/AIza*/ghp_*/AKIA*/Bearer <token>` 形态的硬编码凭据（全仓正则扫描 0 命中），`data/runtime/logs` 不存在、无凭据落盘；前端无 `dangerouslySetInnerHTML`/`innerHTML`/`eval`，新页面对外链统一 `rel="noreferrer noopener"`，`endpoint` 由导入校验限定 `^https?://`。`0013_v06_drift_events.py`（审计期间新增）纯 `CREATE TABLE IF NOT EXISTS` + 2 索引，无破坏性操作，与 `health_service._ensure_drift_table` 幂等共存。

---

## §4 回归结果

### 4.1 测试

```
$ cd backend && PYTHONPATH=. ..\.venv\Scripts\python.exe -m pytest tests -q
292 passed, 133 warnings in 18.13s

$ ... -m pytest tests -q -p no:randomly --co -q   (逐文件计数)
test_ai_v022 9 | test_api 7 | test_api_v021 7 | test_events_v030 29 | test_quality 15 |
test_research_v040 16 | test_stability_v023 12 | test_text 7 | test_v041_chain 4 |
test_v041_state_machine 98 | test_v042_evidence_gaps_dates 8 | test_v042_reliability_budget 7 |
test_v05_weak_signals 3 | test_v06_probe_health 20 | test_v06_registry 42 | test_v06_scheduler 8
= 292 collected
```

与预期（292 passed）一致，无新增失败。注意：现有 v0.6 测试**没有覆盖** P0-1（`backoff_until` 非空时的列表/详情），这是它逃过 292 条测试的原因——建议把 §2 P0-1 的复现用例补成正式测试。

### 4.2 既有行为与安全实测（详见 `_notes/audit_harness/`）

- v0.5 端点全 200：`/api/v1`、`/health`、`/home`、`/articles`、`/publishers`、`/endpoints`、`/channels`、`/subscriptions`、`/events`、`/topics`、`/signals`、`/briefs`、`/jobs`、`/settings`、`/quality/distribution`、`/collections`、`/research/overview`。
- v0.6 端点全 200（空库）：`/registry/sources`、`/health/overview`、`/health/drift`、`/organizations`、`/independence/summary`、`/groups`、`/review`、`/review/summary`、`/export?format=json`、`/import/batches`、`/probe-batch`。
- **SSRF 守卫（20 个目标全部拒绝）**：`127.0.0.1:<port>`、`127.0.0.1`、`169.254.169.254`、`[::1]`、`[::ffff:127.0.0.1]`、`localhost`、`metadata.google.internal`、`0.0.0.0`、`10.0.0.5`、`192.168.1.1`、`172.20.0.1`、`100.64.0.1`、`foo.local`、单标签 `server`、`file://`、`gopher://`、`http://allowed.example@127.0.0.1`、`127.0.0.1.nip.io`、`2130706433`、`0177.0.0.1`；DNS 解析到 `10.1.2.3` 的域名拒绝；**公网+私网混合解析结果也拒绝**；纯公网放行（sanity）。`is_public_ip` 对 `198.51.100/203.0.113/192.0.2/100.64/::ffff:10.x/fd00::/2001:db8::` 均判非公网。
- **逐跳重定向**：`public→169.254.169.254`、`public→public→10.0.0.5`、`public→file://`、`public→//127.0.0.1:9` 全部 `SSRF_BLOCKED_REDIRECT`，且**未发出第二跳请求**（server_hits=1/2）。
- **12 种适配器**（rss/atom/json_api/open_data/html_list/html_detail/pdf_doc/sitemap/calendar/api_auth/js_render/manual_only）直接驱动：出网型适配器 `assert_calls=1, server_hits=0`（全部经唯一入口）。
- **端到端 SSRF-as-a-service**：导入 `http://127.0.0.1:9/...` 与 `http://169.254.169.254/latest/meta-data/iam/` 两个源并 `POST …/probe` → 均 `failure={'stage':'policy','reason':'SSRF_BLOCKED'}`，无任何出网。
- **注入**：`q=' OR 1=1--`、`q='; DROP TABLE registry_sources;--` → 200（0 命中，表完好）；`sort=x;DROP TABLE` → 400 `BAD_FILTER`；`publisher_role="root'; DROP TABLE x;--"` → 422 `BAD_PUBLISHER_ROLE`；导入文件名穿越 → 无写入。
- **导入幂等**：同批次二次 commit → `IMPORT_ALREADY_COMMITTED`（refused）；同一文件再 dry-run → `{new:0, updated:0, skipped:20000}`。
- **调度认领原子性**：4 线程并发 `claim_due(10)` → 各得 10/10/10/0，`overlap=0`（无重复认领）。
- **git diff 核对**：`backend/app/events/` **零 diff**；`backend/app/api/articles.py`、`backend/app/services/`、`backend/app/collectors/` **零 diff**；`backend/` 变更仅 `main.py`（追加 2 个 router）、`config.py`（版本号 + 14 个 `registry_*` 配置）、`models.py`（追加 import）、`internal/schema.py`（追加 `ensure_v06_columns`）与新增目录/迁移。
- **前端**：`git diff --numstat` 显示既有页面文件**无改动**；`App.tsx` 仅新增 5 条 lazy import + 5 条路由 + 5 条 `ROUTE_TITLES`（且 `/sources/registry/` → `/sources/registry` → `/sources/import` → `/sources/health` → `/sources/review` 均排在 `/sources()` 之前），既有路由零删除零重排；唯一既有改动是侧栏版本号字符串（`Workbench v{version||"0.5"}` → `工作台 v{version||"未上报"}`）。`types.ts` 390/0、`labels.ts` 432/0、`sourceTabs.tsx` 146/0 纯新增；`api.ts` 50 增 1 改（FormData 时不再硬写 `Content-Type`，属必要修复）。

### 4.3 活库数据完整性（`mode=ro` 只读）

| 对象 | 实测 | v0.5 基线 / 期望 | 结论 |
|---|---|---|---|
| `registry_sources` | 141 | 141 | ✅ |
| `publisher_role` 分布 | primary 115 / index 20 / manual 3 / republisher 3 | 115/20/3/3 | ✅ |
| `role`（早期列） | primary 115 / index 20 / republisher 3 / manual 3 | 与 `publisher_role` 同步 | ✅ |
| `articles` | 2571 | 2571 | ✅ 未变 |
| `endpoint` | 2985 | 2985 | ✅ 未变 |
| `publisher` | 1171 | 1171 | ✅ 未变 |
| 其他 v0.6 表 | organizations 109 / source_groups 127 / probe_runs 142 / source_health 141 / import_batches 4 / review_queue 2 / source_status_history 141 / registry_channels 141 / material_links 0 / probe_issues 0 | — | 合理 |
| 状态分布 | verified 75 / degraded 41 / probed 13 / dead 8 / suspended 4；soft_deleted 0；claimed_at 非空 0 | — | 无脏认领 |
| schema | `registry_sources.publisher_role`、`quality_overrides` 存在；`publisher.runtime_*` 8 列齐；索引含 `ix_regsrc_role`；`app_settings.registry_request_budget={"date":"2026-11-29","used":2}` | — | ✅ 迁移已生效 |

> 注：审计期间父代理执行了「运行时库 stamp 到 v0.6 head」，活库 `alembic_version` 可能被写过；本审计本身只读。

---

## §5 复现命令

全部脚本在 `research/v0.6/source_engineering/_notes/audit_harness/`（只读审计工具，不修改产品代码；`tempfile` 建库，不触碰活库）。

```powershell
# 0) 环境（注意：venv 在仓库根，不在 backend/ 下）
cd E:\Work\search\information-workbench\backend
$env:PYTHONPATH="."
$py = "E:\Work\search\information-workbench\.venv\Scripts\python.exe"
$h  = "..\research\v0.6\source_engineering\_notes\audit_harness"

# 1) 回归（期望 292 passed）
& $py -m pytest tests -q
& $py -m pytest tests -q -p no:randomly --co -q      # 逐文件计数合计 292

# 2) P0-1 时区混用 → 列表/详情 500（最关键）
& $py $h\_audit_dtbug.py            # health_payload RAISES TypeError: can't compare offset-naive and offset-aware
& $py $h\_audit_backoff_api.py      # probe 失败后 GET /registry/sources → 500（日志给出 service.py:263）

# 3) SSRF / 网络安全
& $py $h\_audit_ssrf.py             # A: 20 个内网目标全拒绝; B: 12 适配器 assert_calls=1/hits=0; B2: 逐跳
& $py $h\_audit_net2.py             # 逐跳重定向 file:// / 私网 全部 SSRF_BLOCKED_REDIRECT
& $py $h\_audit_net2b.py            # P1-1 robots 无上限（+125.8MiB）; P1-2 PDF zlib 放大 686x / 10.2s CPU
& $py $h\_audit_api.py              # v0.5+v0.6 端点 200；导入内网 URL 后 probe → policy/SSRF_BLOCKED

# 4) 资源 / 导入（P1-3）
& $py $h\_audit_import2.py          # 58MiB/20k: dry-run 4.8s +152.6MiB; payload 60.78MB 行; commit 42.3s
& $py $h\_audit_lock.py             # 20k commit 39s 期间并发写 database is locked（500）
& $py $h\_audit_concurrency.py      # 双 commit / 双 claim（overlap=0）/ 状态 PATCH

# 5) 未授权 / CSRF（P1-4）+ 凭据落 URL（P1-5）
& $py $h\_audit_csrf.py             # Origin: evil + text/plain → 200 且写入 import_batches
& $py $h\_audit_token_leak.py       # final_url 里出现明文 token（→ probe_runs.final_url）
& $py $h\_audit_authcfg.py          # 活库 query_key 使用数 = 0（latent）

# 6) 注入 / 路径穿越 / 错误信封（P1-7 含在内）
& $py $h\_audit_api.py              # SQL 注入串 200/400，导入文件名穿越无副作用
& $py $h\_audit_import3.py          # 校验错误示例（枚举/必填）

# 7) 活库只读核对（141 / 115-20-3-3 / 2571 / 2985 / 1171）
& $py $h\_audit_db.py
& $py $h\_audit_backoff.py
```

手工复核 SQL（只读）：

```powershell
& $py -c "import sqlite3;c=sqlite3.connect('file:E:/Work/search/information-workbench/data/runtime/workbench.db?mode=ro',uri=True);print(c.execute('select publisher_role,count(*) from registry_sources group by 1').fetchall(), c.execute('select count(*) from registry_sources').fetchone(), c.execute('select count(*) from articles').fetchone(), c.execute('select count(*) from endpoint').fetchone(), c.execute('select count(*) from publisher').fetchone())"
```

---

### 附：优先级建议（不含修复动作，本报告不修改任何代码）

1. **发布前必须修**：P0-1（一行 `_naive`）、P1-3（上传/条数上限 + 不存全量 payload + 分批提交）、P1-4（content-type 白名单 + Origin 校验）。
2. **同批修复**：P1-1（robots 流式截断）、P1-2（zlib 输出上限）、P1-5（URL 脱敏）、P1-7（ValueError → 422）。
3. **开启 js_render 之前必须修**：P1-6（Playwright 同源拦截 + 渲染后校验）。
4. 其余 P2/P3 可进 v0.6.x 加固清单。
