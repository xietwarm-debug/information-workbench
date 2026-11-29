# 05 · 安全与质量门禁（v0.6.1）

> 分支：`dev/v0.6.1`　｜　基线：`docs/v0.6/source_engineering/11_KNOWN_LIMITATIONS.md` §G（v0.6 审计账本）
> 审计清单：`research/v0.6/source_engineering/_notes/audit_v06_security.md`（P0×1 / P1×7 / P2×6 / P3×3）
> 回归：`backend/tests/test_v06_1_security.py`（**23 passed in 11.23s**，全部本地 `http.server`，绝不出网）
> 与 `backend/tests/test_v06_security_fixes.py`（8 例）
> 本文写的是"做到了什么、没做到什么、凭什么"，不写"我们很安全"。

---

## §0 结论与口径

### 0.1 九项风险的当前状态

| # | 风险 | 状态 | 一句话证据（可指到文件/测试） |
|---|---|---|---|
| 1 | DNS TOCTOU（校验一次、连接再解析） | **关闭** | 一次取回只解析 1 次；攻击者地址 **0** 命中；重定向逐跳重钉 |
| 2 | 整体请求时长无上限（慢速吐字节） | **关闭** | deadline=1.5s 时实测 **1.532s** 结束，只收到 **11 字节** |
| 3 | 响应体积 / MIME 混装 | **部分关闭** | 16 MiB 硬截断；26 项 MIME 白名单 + magic 交叉校验；默认**只留痕不硬失败** |
| 4 | JS 渲染绕过 SSRF 与子资源控制 | **关闭（靠"未接线即禁用"）** | 默认 `False`；禁用时**零请求**；`route_guard` 判定已就绪但未接线 |
| 5 | 密钥写入 `probe_runs` / 日志 | **关闭** | 全列扫描 5 个字段 + 全表 dump，明文 **0** 命中 |
| 6 | 导入单事务长持写锁 | **关闭** | 2000 条 → 10 分片，`commit=5202ms`、`max_chunk=436ms`，并发写 36/36 成功 |
| 7 | 独立性口径被索引/多入口虚抬 | **关闭（只报告，不自动改库）** | `primary` 唯一分母 + 断言；实测 13 条索引误判入复核队列 |
| 8 | 导入默认启用（`enabled` 服务端默认 1） | **关闭** | 390/390 全开 → 显式 `False` → 实测 `enabled_before=0` |
| 9 | 质量门禁只写在文档里、没有可执行闸门 | **部分关闭** | §9 的 12 条闸门都有代码/测试落点；仍缺"跨日复测"这类时序门 |

### 0.2 对 §G 审计账本的逐条交割

| 审计项 | §G 原状态 | v0.6.1 现状 | 落点 |
|---|---|---|---|
| P0 `backoff_until` naive/aware 混比 | 已修复 | 仍修复，且有回归 | `service.py:277`（`_naive` 统一）；`test_health_payload_handles_naive_vs_aware` |
| P1-1 robots.txt 事后切片（+125 MiB RSS） | 已修复 | 仍修复：流式 32 KiB 分块、512 KiB 截断 | `fetch.py:812-840`（注释写明 120 MB 会整块进内存） |
| P1-2 PDF Flate 解压炸弹（686×） | 已修复 | 仍修复：单流 8 MiB、累计 64 MiB | `pdf.py:165-183`；`test_pdf_flate_bomb_is_bounded`（`len(text) <= 8 MiB`） |
| P1-3 导入无体积/条数上限 + 单事务持锁 42s | 已修复 | 仍修复 + 本期加分片短事务 | `config.py:92`（8 MiB）、`api/registry.py:454-456`（413）、`import_service.py:49`（2000 条）、`import_service.py:907-988` |
| P1-4 无鉴权 + `text/plain` 跨站可写 | 已修复 | 仍修复：Origin 白名单中间件（403） | `main.py:56-72`；**服务本身仍无账号体系** |
| P1-5 `query_key` 明文进 `final_url` | 已修复 | 仍修复：落库前统一 `redact_obj()` | `probe_service.py:148-205`、`guards.py:342-417` |
| P1-6 `js_render` 子资源/逐跳无守卫 | **未修复（登记）** | **仍未接线**，但补了判定函数 + 默认禁用 + 零请求证据 | `guards.py:79-90`、`probe_service.py:447-461` |
| P1-7 空 `source_id` → 500 | 已修复 | 仍修复（400 `IMPORT_FORMAT_ERROR`） | `import_service` 记录键校验 |
| P2/P3 大导入仍可能秒级阻塞写入 | **未修复（登记）** | **本期关闭**：分片提交 + 分片间隙 | `import_service.py:945-976`、`guards.py:107-124` |

---

## §1 DNS TOCTOU：IP 钉扎

**风险**：校验时解析一次 DNS，`httpx` 建立连接时**再解析一次**——两次之间的答案可以被换成内网地址，
于是"SSRF 校验通过"和"实际连到 10.x"同时成立（审计 P2-1）。

**攻击/失败形态**：
① 域名第一次解析到公网、第二次解析到 `169.254.169.254`（云元数据）或 `127.0.0.1`（本机其它服务）；
② 重定向链：第一跳公网、第二跳内网（`public → private`）；
③ 钉扎后目标不可达——若静默回落成"域名直连"，等于自己把窗口又打开。

**现在的实现**：

| 机制 | 位置 |
|---|---|
| `pin_url()`：一次解析 → 取一个地址 → 生成"连接目标 = IP、Host 头 = 域名、TLS `sni_hostname` = 域名" | `fetch.py:210-244`（`PinnedTarget` `:176`，`sni` 属性 `:197`） |
| `_PinnedTransport`：把 httpx 的连接目标固定为已校验 IP，使 httpx **不再解析域名** | `fetch.py:246-269` |
| `get()` 入口只 `_pin()` 一次（不先 `assert_safe_url` 再让 httpx 自己解析） | `fetch.py:848` |
| 每一跳重定向 / 每次重试**重新解析 + 重新钉扎**；且**不**在跳转处预先校验（否则同一跳会解析两次） | `fetch.py:890-906`、注释 `:938-942` |
| 钉扎后连不上 → 明确 `reason_code=PINNED_CONNECT_FAILED`（不回落域名直连） | `fetch.py:171`、`fetch.py:1010+` |
| A/AAAA 并存时默认 IPv4 优先；IPv6 字面量加方括号、Host 头保留端口 | `fetch.py:206-244` |
| 18 个私有/保留网段 + 单标签主机 + 8 个内部后缀一律拒绝 | `fetch.py:51-64` |

**测试证据（断言里的实测值）**：

| 用例 | 关键断言 |
|---|---|
| `test_resolve_pinning_never_connects_to_unvalidated_ip` | `pinned_ip=="127.0.0.1"`、`resolved_ips==["127.0.0.1"]`、`dns.calls_for(...)==1`（"一次取回只允许解析一次"）、反事实 `table[...][1]=="127.0.0.2"`、**`b.hits()==before_b`（攻击者地址 0 命中）**、`"host=feed.rebind.example:<port>" in content`（Host 头保留域名） |
| `test_redirect_chain_repins_each_hop` | `len(redirect_chain)==1`、`pinned_ip=="127.0.0.2"`（钉在**第二跳自己**的地址）、`dns.calls_for("hop2...")==1`、`final_url` 记逻辑 URL |
| `test_redirect_to_internal_address_is_blocked_before_connecting` | `error_type=="SSRF_BLOCKED_REDIRECT"`、`reason_code=="BLOCKED"`、**被拒的重定向 `b.hits()` 不变（没发第二跳）** |
| `test_pinned_connect_failed_reason_code` | `reason_code=="PINNED_CONNECT_FAILED"`、`pinned_ip=="127.0.0.2"` |
| `test_ipv6_and_host_header_shape` | `request_url=="https://[2001:4860:4860::8888]:8443/path?q=1"`、`host_header=="v6.example:8443"`、`sni=="v6.example"`；双栈时选 `93.184.216.34` |

本机独立复测（2026-11-29，脚本逻辑同测试）：`PIN ok=True pinned=127.0.0.1 resolved=['127.0.0.1']
dns_calls=1 attacker_hits=0 host_hdr_kept=True`；`REDIR hops=1 final_pin=127.0.0.2 hop2_dns_calls=1`。

**残余风险**：钉扎把"校验与连接"合成一次解析，但**解析结果本身**仍来自系统 resolver（可被上游投毒）；
DNS 应答没有 DNSSEC 校验；`pin_dns=False` 开关仍在（供本机 pipe/代理场景），关掉即恢复 TOCTOU——
生产路径不得关闭，但代码层没有阻止误用。

---

## §2 总请求时长（整体 deadline）

**风险**：单次 `read` 超时（30s）不是整体上限。对端每 0.15s 吐 1 字节可以无限长地"合法地慢"，
一个 tick 会被一个恶意站点拖死（审计 P1-3/P2-6 的同源问题）。

**形态**：慢速吐字节（slow drip）、重定向链 + 限速等待叠加、重试叠加。

**现在的实现**：

| 机制 | 位置 |
|---|---|
| 默认整体 deadline **30.0s**，可被 `IW_REGISTRY_FETCH_TOTAL_DEADLINE_S` 覆盖 | `guards.py:41,74-76`；`fetch.py:762` |
| 每轮重试前算 `remaining`，≤0 即 `TIMEOUT_TOTAL`（含限速等待后的二次判定） | `fetch.py:874-889` |
| 单次 `read` 超时取 `min(配置读超时, 本次剩余预算)`——否则 30s 读超时会突破整体 deadline | `fetch.py:915-917` |
| **每个流式分块之间**检查 wall-clock，超时即中断并记 `truncated=True` | `fetch.py:990-1006` |

**测试证据**：夹具 `/drip` 每 0.15s 吐 1 字节、30 字节封顶（≈4.5s，`test_v06_1_security.py:109-123`）；
客户端 `total_deadline_s=1.5`：

| 断言 | 实测 |
|---|---|
| `reason_code=="TIMEOUT_TOTAL"` / `error_type=="TIMEOUT"` | ✅ |
| `elapsed < 4.0`（"必须远小于把 30 字节读完的 4.5s"） | **1.532s** |
| `truncated is True`、`total_ms <= 4000` | 1531 ms |
| 已收字节 | **11 字节**（不是 30 字节） |
| `guards.total_deadline_s()==30.0` 且 `HttpClient().total_deadline_s==30.0` | ✅（`test_total_deadline_default_is_thirty_seconds`） |

**残余风险**：deadline 是**单次取回**的上限，不是单次探测的上限；一个源可能含
入口 + robots + 详情多次取回（各自 30s），最坏情况由调度器 tick 级 deadline 兜底（v0.6 已登记
`tick_overrun_count`）。另外 deadline 用 `time.monotonic()`，系统挂起/休眠期间的行为未测。

---

## §3 响应体积与 MIME

**风险**：① 超大响应把常驻进程内存打满；② 声明 `application/json` 实际返回 HTML（反之亦然），
使上层按错误格式解析；③ 声明 `application/pdf` 但字节不是 PDF，把二进制喂给 PDF 抽取器。

**形态**：`Content-Length` 撒谎或缺失、chunked 无上限、HTML 伪装 JSON（Stage C 里 62 条就是这个形态）、
Flash/二进制二类内容伪装成文档。

**现在的实现**：

| 机制 | 位置 |
|---|---|
| 单响应体 **16 MiB** 硬上限，边读边累计，超限即截断并记 `truncated` | `fetch.py:46`；`fetch.py:978-997` |
| MIME 白名单 **26** 项（`text/html`、`application/json`、`application/pdf`、`text/csv`…） | `guards.py:156`（`MIME_ALLOWLIST`）、`MIME_FAMILY` `:159` |
| `check_mime()`：声明 MIME 与"实测格式 + magic bytes"交叉校验；PDF 认 `%PDF-` | `guards.py:216-284`，`PDF_MAGIC` `:134`，`_body_magic` `:197` |
| 四种留痕码：`MIME_NOT_ALLOWED` / `MIME_MISMATCH` / `MIME_MAGIC_MISMATCH` / `MIME_MISSING` | `guards.py:165-168` |
| **默认只留痕不硬失败**（`IW_REGISTRY_MIME_STRICT=false`） | `guards.py:44,97-99` |
| probe 层只做比对，**不产生第二套格式结论**（格式唯一来源是 `sniff_format`） | `probe_service.py:503-515` |

**为什么不默认硬失败**：声明与实测不符时，**字节本身往往仍然可解析**（一批政府站把 JSON 端点指到 HTML
文档页，`json_generic` 按声明失败后仍能留下"端点选错"的证据）；硬失败会把"可诊断"变成"不可诊断"，
且会让 Stage C 这类验证任务本身失去全量数据。硬失败由 `IW_REGISTRY_MIME_STRICT=true` 显式选择——
这是**运维旋钮**，不是默认策略。

**测试证据**：

| 用例 | 断言 |
|---|---|
| `test_mime_json_declared_but_html_body` | `ok is True`（非严格模式仍可读）、`mime_issue=="MIME_MISMATCH"`、`mime["declared"]=="application/json"`、`"magic=html" in evidence` |
| `test_mime_pdf_without_magic_bytes` | 伪 PDF → `MIME_MAGIC_MISMATCH`；真 `%PDF-1.4` → `mime_ok is True and mime_issue is None` |
| `test_mime_allowlist_and_strict_mode` | Flash → `MIME_NOT_ALLOWED` 且 `ok is True`；设 `IW_REGISTRY_MIME_STRICT=true` 后 → `ok is False`、`reason_code=="MIME_MISMATCH"`、`error_type=="PARSE"`、**`content` 非空（证据必须保留）** |
| `test_probe_keeps_single_format_conclusion` | `mime_mismatch is True`、`observed_format=="html"`、`mime["sniffed_format"]=="html"`、**`levels["sample_parsed"] is False`**（声明与内容不符时不得声称已解析）、issue 含 `MIME_MISMATCH` |

**残余风险**：magic 校验只覆盖少数家族（PDF/HTML/JSON 首字符/ZIP 等），`text/*` 与
`application/octet-stream` 基本无法判真伪；16 MiB 上限对"合法的超大 CSV"会截断（标 `truncated`，
但下游若忽略该标志会得到不完整数据）；压缩炸弹类（gzip/zip 在 16 MiB 内放大）未在 `fetch` 层处理，
PDF 的 zlib 放大靠 `pdf.py` 自己的 8 MiB/64 MiB 预算。

---

## §4 JS 渲染

**风险**：Playwright 会自行跟随 30x、加载页面内 `<img>/<script>/<iframe>/fetch()` 指向的**任意地址**，
绕过 `probe_service` 只校验入口 URL 的 SSRF 边界（审计 P1-6，latent）。

**形态**：渲染一个公网页面，页面内嵌 `http://169.254.169.254/latest/meta-data/` 或
`http://127.0.0.1:<port>/admin`，浏览器侧完成内网探测；渲染后的 `page.url` 已跳到内网。

**现在的实现**：

| 机制 | 位置 |
|---|---|
| 总闸默认 **False**（`IW_REGISTRY_JS_RENDER`） | `guards.py:42,79-90` |
| 禁用时 probe **直接拒绝**：`reason_code=JS_RENDER_DISABLED`、`failure.stage="policy"`、`js_render.enabled=False`、`routed=False` | `probe_service.py:447-461` |
| 判定函数 `route_guard(url, allowed_origin, budget, allowed_hosts)` 返回 `allow/abort` + 4 个原因码：`SCHEME_BLOCKED` / `CROSS_ORIGIN_BLOCKED` / `SSRF_BLOCKED` / `SUBREQUEST_LIMIT` | `guards.py:421-486` |
| 子请求预算 `SubrequestBudget(limit)`，默认上限 **16**（`IW_REGISTRY_JS_MAX_SUBREQUESTS`） | `guards.py:430-445`、`:43,93-94` |

**明确一句**：`guards.route_guard()` 只是**判定**；真正把它接到 `page.route(...)` 的是
`adapters/js_render.py`（本分支未改动）。**未接线则保持禁用**——`guards.py:83-88` 把这条写成了代码注释，
`probe_service.py` 在闸门关闭时一步都不走到适配器。

**测试证据**：

| 用例 | 断言 |
|---|---|
| `test_js_render_is_disabled_by_default` | `guards.js_render_enabled() is False`、环境变量 ∈ (None,"false") |
| `test_probe_refuses_js_render_when_disabled` | `reason_code=="JS_RENDER_DISABLED"`、`failure.stage=="policy"`、**`a.hits("/ok.txt")==before`（禁用时零请求，"不渲染也不假装渲染"）**、issue 含同名码 |
| `test_route_guard_blocks_dangerous_subrequests` | `file:`/`data:`/`blob:`/`ftp:` 全部 `abort`+`SCHEME_BLOCKED`；跨源 `CROSS_ORIGIN_BLOCKED`；预算 `limit=2` 时第 3 次 `abort`+`SUBREQUEST_LIMIT` 且 `budget.used==1`→2；已在 `allowed_hosts` 里的内部域名仍被 `SSRF_BLOCKED` 拦下 |

**残余风险**：这是"用禁用换安全"，不是"渲染已经安全"。一旦有人 `pip install playwright` 并把
`IW_REGISTRY_JS_RENDER=true` 打开，`js_render.py` 里既有注释（"SSRF 校验由调用方做，这里不再重复"）
就会让逐跳与子资源控制回归。**开启前必须先看到 `page.route` 接线 + 渲染前后 `page.url` 校验的 diff**。

---

## §5 密钥泄漏面

**风险**：凭据以明文进入 `probe_runs`（`final_url` / `headers` / `error_message` / `failure.detail`）、
`probe_issues.message/evidence_ref`、日志与导出文件；备份/导出/API 都会把它带出去（审计 P1-5）。

**形态**：`?api_key=…` 进 URL；`Authorization: Bearer …` 进请求头；上游 401 响应把
`Bearer …` 回显进错误消息；导入文件里直接带真实 key。

**现在的实现**（单一实现，`guards.py`）：

| 覆盖面 | 位置 / 规模 |
|---|---|
| `redact_url()`：查询串里的凭据参数只抹值、保留参数名 | `guards.py:342-354`；`SENSITIVE_QUERY_KEYS` **22** 项（`:291-296`） |
| `redact()`：`Authorization:`/`Cookie:` 头、裸 `Bearer xxx`、`api_key=…` 文本配对、文本内嵌 URL；最多三轮直至稳定 | `guards.py:357-375` |
| `redact_headers()`：敏感头整值抹掉（键名保留，便于排查"这个源带没带凭据"） | `guards.py:378-384`；`SENSITIVE_HEADERS` **10** 项 |
| `redact_obj()`：**任意 JSON 结构**递归脱敏（深度上限 8，bytes 直接替换），专门覆盖 `final_url/url/endpoint/requested_url/robots_url/detail_url/homepage` 与 `headers/error_message/issues[].message/text_sample` 这类"逐字段挑必漏"的地方 | `guards.py:387-417` |
| 落库前整条 record 过 `redact_obj()`；`final_url` 再过 `redact_url()` 并截 1000 字符；issue 的 `message`/`evidence_ref` 也过 | `probe_service.py:148-205` |
| 导入侧：**真实凭据 → `error` 阻断 commit**；占位/演示值（`DEMO_KEY`）只记 warning | `import_service.py:369,444-457`；`BLOCKING_SECRET_QUERY_KEYS` **16** 项、`PLACEHOLDER_SECRET_HINTS`（`guards.py:307-328`） |

**payload 保留重放能力 vs 真实凭据阻断的取舍**（这是本节的判断题）：

- 导入批次要能"回看 + 重提交"，所以 `payload` **不能**整份抹掉（`import_service.py:376` 注释明确这条）；
- 但含**真实凭据**的记录已被判 `error`，`commit` 会以 `IMPORT_SCHEMA_ERROR` 拒绝，
  因此 payload 里的这类记录**只作证据**、永远不会变成调度配置；
- 所以策略是"**payload 里脱敏，准入上阻断**"：脱敏保证它不会以明文外泄，阻断保证它不会被启用。
  两侧用**不同宽度的键集合**（脱敏 22 项宽集合 vs 阻断 16 项窄集合），因为 `key=` / `code=` / `session=`
  在公开 API 里常是普通过滤参数，宽集合会把正当文件判死。

**测试证据**：

| 用例 | 断言 |
|---|---|
| `test_redact_covers_url_headers_text_and_objects` | `_SECRET`（`SUPERSECRET-TOKEN-1234567890`）在 `redact_url` 后消失而 `page=2` 保留；4 个头值全部不含密钥且 `content-type` 原样；文本 blob 里的 `Bearer` 与 `token=` 都消失；嵌套 obj 的 `final_url/headers/error_message/nested[].cookie` 序列化后搜不到明文 |
| `test_probe_record_secret_is_unsearchable_in_db` | 写入含 `Authorization: Bearer …` 的探测记录后，**逐列全表扫描 5 个字段**（`probe_runs.final_url`、`probe_runs.record`、`probe_runs.failure_detail`、`probe_issues.message`、`probe_issues.evidence_ref`）+ `group_concat(record)` 全表 dump，明文 **0 命中** |
| `test_import_payload_redacts_real_secret_and_blocks_commit` | issue 含 `SECRET_IN_ENDPOINT`；`real_key not in json.dumps(batch.payload)`；`commit_batch` 抛 `IMPORT_SCHEMA_ERROR` |

**残余风险**：脱敏是**模式匹配**，不是"知道所有密钥的价值"——自定义头名（如 `X-Acme-Auth`）、
非标准查询参数名、以及放在**路径**里的令牌（`/api/TOKEN/items`）都不在覆盖面上；
`redact_obj` 对 bytes 直接替换为 `***`（证据被牺牲）。真实凭据的最终防线仍是"不要把 key 写进配置文件"。

---

## §6 导入事务长持写锁

**风险**：一个 `session_scope` 写完整个批次 → SQLite 写锁被单请求占满整批时长，
期间采集入库/调度器/人工复核全部被堵到 `busy_timeout` 后报 500（审计 P1-3 / P2-3，实测原状 20k 条 commit 42.3s，
并发写等待 10.19s，另一次直接 `database is locked`）。

**形态**：大批量 dry-run→commit；两个请求同时 commit 同一批次；外部写者在导入期间抢不到锁。

**现在的实现**：

| 机制 | 位置 |
|---|---|
| 每 **200** 条一个**独立事务**（`session.commit()` 在分片边界），写锁立即释放 | `import_service.py:945,952-972`；`guards.py:45,102-104` |
| 分片之间**让出写锁 100ms**（SQLite busy handler 非 FIFO，零间隔会让外部写者连续十几轮抢不到） | `import_service.py:973-976`；`guards.py:107-124` |
| 进度写回 `import_batches.diff_summary.commit_progress`（`done/total/chunks/chunk_size`），支持断点判断 | `import_service.py:894-904` |
| 分片失败：已提交分片**保留**、状态置 `failed`、错误入 `import_batches.error`（不假装成功） | `import_service.py:977-986` |
| 幂等/并发守卫不变：`committing` 抢占 + `IMPORT_ALREADY_COMMITTED`/`IMPORT_COMMIT_IN_PROGRESS` | `import_service.py:907-943` |
| 附带：上传 8 MiB 上限（413 `IMPORT_TOO_LARGE`）+ payload 只留前 **2000** 条 | `config.py:92`、`api/registry.py:454-456`、`import_service.py:49,768-774` |

**分片间隙的实测代价（`guards.py:112-121` 原表）**：

| 分片间隙 | 导入总耗时 | 并发写者单次最长等待 |
|---|---|---|
| 0 ms | 3.8s | **3.9s**（锁被连续占用，等于没分批） |
| 10 ms | 3.8s | 3.7s（间隙太短，busy handler 采样错过） |
| 40 ms | 4.2s | 1.3s |
| **100 ms（默认）** | 4.8s | **0.75s（≈1 个分片事务）** |

**测试证据（`test_chunked_commit_keeps_write_lock_short_and_allows_concurrent_writer`，
本机实测 2026-11-29）**：

```
[v0.6.1] 2000 条导入：commit=5202ms chunks=10 max_chunk_ms=436；并发写 ok=36 fail=0 max_wait=453ms
```

| 断言 | 说明 |
|---|---|
| `res["chunks"]==10 and res["chunk_size"]==200` | 2000 条切成 10 片 |
| `res["max_chunk_ms"] < 2000` | 单分片持锁不得长时（实测 436 ms） |
| `stats["fail"]==0` 且 `stats["ok"]>=3` | "并发写者必须真的写成过（否则测试没有证明力）"——实测 36 次全成功 |
| `stats["max_ms"] < 2000` | 并发写单次等待收敛到一个分片量级（实测 453 ms） |
| `progress["done"]==2000 and progress["chunks"]==10` | 进度可观测 |
| `test_second_commit_is_rejected` | 第二次 commit → `IMPORT_ALREADY_COMMITTED`（分批不削弱幂等） |

**残余风险**：SQLite 单写者模型没变——**并发写仍会被短暂阻塞**（实测最长 453 ms，
分片 200 条 / 间隙 100 ms 时），高写入压力下 `busy_timeout` 仍可能触发；
分片失败后"已提交分片保留"意味着**批次不是全有或全无**（靠行级 diff 幂等重跑收敛，
但如果两次重跑之间源配置被人工改动，会得到混合状态）。

---

## §7 独立性口径（primary-only + 两项只读守卫）

**风险**：把书目索引库的入口声明成 `primary`、或把同一机构的多个栏目当成多个独立机构，
会让 `independent_source_count` 虚高，直接击穿弱信号独立性门禁（"多入口 ≠ 多独立信号"）。

**形态**：`api.crossref.org` / `pubmed` 类索引入口标 `primary`；同一 `independence_key` 下 5 个入口；
同一域名 4 个不同路径的 feed。

**现在的实现**：

| 机制 | 位置 |
|---|---|
| `independence_summary()` 是**唯一口径出口**：独立机构数只由 `publisher_role='primary'` 贡献 | `service.py:698-754` |
| **口径自证断言**：分母机构集合必须等于 primary 行集合，否则直接抛错（防止有人把角色过滤写丢） | `service.py:729-730` |
| `index_as_publisher_suspects()`：`primary` + 入口主机命中索引域名表 → 复核项 `INDEX_AS_PUBLISHER_SUSPECT`（**只报告，不自动改库**） | `service.py:764-797`；`guards.INDEX_DOMAINS` **40** 个域 |
| `independence_key_crowding()`：同一 key 源数 > **3** → `INDEPENDENCE_KEY_CROWDED`（主体是 group，一个拥挤 key 只出一条） | `service.py:800-830`；`guards.py:46,127-130` |
| `guards.assert_signal_safety()`：导入前的**只读**报告（不改任何计数），给 `eligible_primary`、`index_as_publisher`、`by_independence_key`、`same_domain_clusters`、`projected_independent_gain`、`risk_level`、`blocking` | `guards.py:539-660`；风险码 `:526-528`、`:500-501` |
| 导出/接口暴露两个只读结论：`index_as_publisher_suspect_count`、`crowded_independence_key_count` | `service.py:749-753` |

**测试证据**：

| 用例 | 断言（实测值） |
|---|---|
| `test_independence_summary_counts_only_primary` | `by_role["index"]>=1`、`primary_only_organization_count>=1` 且 `<=organization_count`、`independence_threshold_source_count==3`；**已正确标为 index 的入口不在 suspects 里**（不误杀） |
| `test_index_used_as_publisher_is_flagged` | `matched_index_domain=="crossref.org"`、`queued["index_as_publisher_suspect"]>=1`、复核项含 `INDEX_AS_PUBLISHER_SUSPECT` |
| `test_crowded_independence_key_is_flagged` | 同 key **5** 个源 → `sources==5`、`queued["independence_key_crowded"]>=1`、复核项**恰好** `{"INDEPENDENCE_KEY_CROWDED"}` 且 `subject_type=="group"` |
| `test_assert_signal_safety_reports_inflation_risk` | `sources==7`、**`eligible_primary==5`**（index 角色与索引域 suspect 都排除）、`excluded_non_primary` 长度 1、`index_as_publisher==["src_b1"]`（`ncbi.nlm.nih.gov`）、同 key 4 源 `crowded=True` 且 `same_group/same_org/same_domain` 全 True、`same_domain_clusters` 含 `agency.gov`、`projected_independent_keys==2`、`gain==2`、`risk_level=="high"` 且 `blocking is True`；传入 `existing_keys=["grp_same"]` 后 `gain==1`；干净批次 `risk_level=="low"` 且 `blocking is False` |

**真实批量实测**：390 条合并数据导入的 commit 回执里
`"independence_reviews": {"index_as_publisher_suspect": 13, …}`（`research/v0.6.1/_work_lead/import4.txt:35`）；
活库 `independence` 快照（**P0-1 修复后**）= `naive_source_count 390 / organization_count 275 /
primary_only_organization_count 242 / inflation_ratio 1.61`
（`research/v0.6.1/records/independence_after_fix.json`）——即**入口数比独立机构数虚高 1.61 倍**，
这正是本口径要暴露的东西。（旧值 390/261/229/1.70 因把平台域名当机构键已作废。）

**残余风险**：`INDEX_DOMAINS` 是**静态 40 域名白名单**，新型索引/聚合站不在表内即漏判；
`independence_key` 仍靠导入文件声明（人工），口径正确但**输入可被伪造**；
`assert_signal_safety` 只由 `service.signal_safety_report()` 包装暴露（`service.py:856-865`，
注释说明是给 Stage F 准入用的 service 侧入口），`api/` 下**没有**端点直接调用它——
它是"调用方主动去问"的门，不是自动拦门；`blocking=True` 也只是报告字段，不阻断任何写路径。

---

## §8 导入默认关闭（v0.6 遗留缺陷）

**风险**：v0.6 的 `registry_sources.enabled` 服务端默认值是 `1`，一次 390 条导入后
**390/390 全部处于启用状态**，调度器下一 tick 就会对全部入口发起采集——包括已判 `dead`、
`robots` 禁止、需凭据的源。这不是"多采集一点"，是**未经准入就对外发请求**。

**形态**：批量导入（dry-run→commit）后未做准入，`enabled=1` 直接把 390 个入口投入调度。

**现在的实现**：

| 机制 | 位置 |
|---|---|
| 新建源**显式** `enabled=False` + `next_run_at=None`（"导入不等于启用"铁律） | `import_service.py:819-822` |
| 只有准入流程（Stage F）显式置 `enabled=True` 才会被调度器认领 | `import_service.py:819-821` 注释（"导入不等于启用"） |
| 手动重跑采集用"把 `next_run_at` 归零"而不是"打开开关" | `research/v0.6.1/_work_lead/reset_due.py` |

**证据（改前 / 改后都在盘上）**：

| 时点 | 观测 | 记录 |
|---|---|---|
| 改前 | `total: 390` / **`enabled=1: 390`** / `next_run_at not null: 0` | `research/v0.6.1/_work_lead/enabled.txt` |
| 改后（端到端） | `[precondition] {"registry_total": 390, **"enabled_before": 0**, "articles_before": 2571}` → 只按 tier 开 10 条 → `[post_enable] {"enabled": 10}` | `research/v0.6.1/records/e2e_console.log` |

**残余风险**：`enabled` 仍是**单一布尔**，没有"准入层级/到期时间/试运行"语义——
错误开启只能靠人再关；`--reset`/`reset_due.py` 这类脚本直接写库，**不受导入校验约束**
（它们改变的是调度时点，不是准入结论，但没有任何审计表记录"谁在什么时候把 390 条改成 0"）。

---

## §9 质量门禁总表

| 门 | 阈值 / 判据 | 触发后行为 | 证据 |
|---|---|---|---|
| 单次取回整体时长 | 30.0s（`IW_REGISTRY_FETCH_TOTAL_DEADLINE_S`） | 中断 + `truncated=True` + `TIMEOUT_TOTAL` | 实测 1.532s / 11 字节；`fetch.py:990-1006` |
| 单响应体 | 16 MiB | 截断 + `truncated` | `fetch.py:46,978-997` |
| MIME 白名单 | 26 项 | 默认留痕 `MIME_NOT_ALLOWED`；`STRICT=true` 时硬失败 | `guards.py:97-99,156` |
| MIME magic 交叉校验 | PDF=`%PDF-`、JSON/HTML 首字符 | `MIME_MAGIC_MISMATCH` / `MIME_MISMATCH` | `guards.py:197-284` |
| 格式结论唯一性 | 只允许 `sniff_format` 产出 | 不符时 `sample_parsed=False` | `probe_service.py:503-515` |
| SSRF（入口） | 协议 http/https + 全部解析地址公网 + 非单标签 + 非内部后缀 | `SSRF_BLOCKED` / `BLOCKED`，零出网 | `fetch.py:51-64,848-855` |
| SSRF（每跳） | 每跳重新解析 + 钉扎 | `SSRF_BLOCKED_REDIRECT`，不发第二跳 | `fetch.py:890-906` |
| IP 钉扎 | 一次取回一次解析，连接目标=已校验 IP，Host/SNI 保留 | `PINNED_CONNECT_FAILED`（不回落） | `fetch.py:210-269` |
| JS 渲染 | 默认 `False`；子请求预算 16 | `JS_RENDER_DISABLED`（policy 阶段，零请求） | `guards.py:79-94`；`probe_service.py:447-461` |
| 子请求路由 | 同源 + 白名单主机 + 预算 | `SCHEME_BLOCKED`/`CROSS_ORIGIN_BLOCKED`/`SSRF_BLOCKED`/`SUBREQUEST_LIMIT` | `guards.py:447-486` |
| 密钥脱敏 | 22 项查询参数 / 10 项敏感头 / 16 项阻断参数 | 抹值为 `***`；真实凭据 → `SECRET_IN_ENDPOINT` 阻断 commit | `guards.py:291-417`；DB 全列扫描 0 命中 |
| 导入体积 / 条数 | 8 MiB / 2000 条 | 413 `IMPORT_TOO_LARGE`；payload 只留前 2000 | `config.py:92`；`import_service.py:49` |
| 导入写锁 | 分片 200 条 + 间隙 100 ms | 单分片 <2s（实测 436 ms） | `guards.py:107-124`；实测 5202 ms/10 片 |
| 导入幂等 | 二次 commit / 并发抢占 | 409 `IMPORT_ALREADY_COMMITTED` / `IMPORT_COMMIT_IN_PROGRESS` | `import_service.py:907-943` |
| 独立性口径 | 只数 `primary`（分母集合强行断言） | 断言失败即抛错（口径被改坏不允许静默） | `service.py:729-730` |
| 索引误判 | 40 个索引域名 + `primary` | 复核项 `INDEX_AS_PUBLISHER_SUSPECT`（只报告） | `service.py:764-797`；实测 13 条 |
| 独立性膨胀 | 同 key > 3 源 | 复核项 `INDEPENDENCE_KEY_CROWDED`（group 主体，幂等） | `service.py:800-830`；5 源用例 |
| 弱信号污染 | `assert_signal_safety(threshold=3)` | `risk_level=high` + `blocking=True`（报告，不改计数） | `guards.py:539-660`；7 记录 → 5 eligible |
| 导入启用 | 新建源 `enabled=False` | 需准入流程显式开启 | `import_service.py:819-822`；实测 `enabled_before=0` |
| 适配器登记一致性 | `len(kind_table())==len(SOURCE_KINDS)==16` | 不一致即测试失败 | `test_map_wires_new_adapters_with_degradation_paths` |

---

## §10 残余风险与不做的加固

| # | 残余风险 | 为什么本期不做 | 一旦要做的前置条件 |
|---|---|---|---|
| 1 | **本机无鉴权**：从 v0.5 起就没有账号体系，只加了 Origin 白名单。任何能访问端口的人都能调用导入/探测/配置接口 | 改鉴权是跨版本架构决定，不是加固项；且会破坏现有前端 | **不得把本服务暴露到公网/非可信网络**；若要暴露，先做 token + 反向代理 + TLS |
| 2 | `js_render` 的 `page.route` 未接线；判定函数已就绪但没接到 Playwright | 属另一文件（`adapters/js_render.py`）的改动，本期不改 | 接线 + 渲染前后 `page.url` 校验 + 同源 `route.abort()` + 打开开关的回归用例，缺一不开 |
| 3 | 脱敏是模式匹配：自定义头名、路径里的令牌、非标准参数名不在覆盖面 | 没有密钥清单就无法穷举；过度脱敏会破坏证据 | 引入"已知 `auth_env` 值精确抹除"通道（需要把凭据来源登记成结构化字段） |
| 4 | 索引域名表是静态 40 项；新聚合站漏判 | 需要持续维护的名单，属运营资产而非代码 | 定期从复核队列回流新域名 + 域名类别人工标注 |
| 5 | 出口相关的失败（22 个 403、10 个 transport）被记成"源的问题" | 本机出口无法代表生产出口；改出口不在代码范围 | 换出口复测；把"出口特征"写进探测记录，避免用一次失败判死源 |
| 6 | 全部结论都是**单次探测**（`lts_stable` 恒 null） | 跨日复测需要调度与时间，本期无窗口 | 连续 3 天探测无格式漂移/条目数不下塌 50% 才能升 `verified`（09 §6 第 5 条） |
| 7 | 并发写仍可能被短暂阻塞（实测最长 453 ms） | SQLite 单写者模型的固有代价；换库不是本期范围 | 若要硬保证，迁 WAL2/独立写库，或把导入放到独立进程 + 队列 |
| 8 | 分片提交不是全有或全无（已提交分片保留） | 这是**故意的**：长事务正是被审计否掉的东西；靠行级 diff 幂等重跑收敛 | 需要"批次级回滚"就得引入补偿日志，不在本期 |
| 9 | 16 MiB / 8 MiB 上限会截断合法的大响应 | 上限是防内存耗尽的第一道闸；合理解法是把"分批/分页"责任交给适配器 | 适配器侧分页（`json_generic` 已支持 offset/cursor/page）+ 明确 `truncated` 语义 |
| 10 | robots.txt 只做 512 KiB 截断读取；不解析 `Crawl-delay` 的语义 | 超限部分不采信比"读完再判"更安全；`Crawl-delay` 只作为提示 | 需要站点级限速配置时，走人工 `rate_policy` |

**一条不做的事，写明理由**：不做"自动修复式加固"——例如发现某个源声明 `primary` 实际是索引库就
**自动改库**成 `index`。理由：独立性口径是弱信号门禁的分母，自动改写会让"谁把它改错了"永远查不出来。
现在只产复核项（`INDEX_AS_PUBLISHER_SUSPECT` / `INDEPENDENCE_KEY_CROWDED`），由人决定。
这条和审计里"自动化不得绕过人工判断"（`service.py:65-66`）是同一条原则。

---

## 附录：实测数字汇总与复现命令

### A.1 本文引用的实测数字（每条都可回到落点）

| 数字 | 含义 | 落点 |
|---|---|---|
| 1 次 | 一次取回内的 DNS 解析次数 | `test_resolve_pinning_never_connects_to_unvalidated_ip`（`dns.calls_for(...)==1`） |
| 0 命中 | 攻击者地址被连接次数 | 同上（`b.hits()==before_b`） |
| 1.532s / 11 字节 | deadline=1.5s 时的实际耗时与已收字节 | `test_total_deadline_stops_slow_drip`（断言 `elapsed<4.0`、`total_ms<=4000`）+ 本机复测 |
| 30.0s | 整体 deadline 默认值 | `guards.total_deadline_s()`；`test_total_deadline_default_is_thirty_seconds` |
| 26 / 16 MiB | MIME 白名单项数 / 单响应体上限 | `guards.MIME_ALLOWLIST`、`fetch.MAX_BODY_BYTES` |
| 16 | JS 子请求预算默认值 | `guards.js_max_subrequests()` |
| 22 / 10 / 16 | 脱敏查询参数 / 敏感头 / 阻断参数 | `guards.py:291-311` |
| 5 列 + 1 dump | DB 全表扫描的脱敏验证范围 | `test_probe_record_secret_is_unsearchable_in_db` |
| 5202 ms / 10 / 436 ms | 2000 条导入的 commit 总时长 / 分片数 / 单分片最长 | `test_chunked_commit_keeps_write_lock_short_and_allows_concurrent_writer` 的 print |
| 36 / 0 / 453 ms | 并发写成功次数 / 失败次数 / 单次最长等待 | 同上 |
| 3.9s → 0.75s | 零间隙 vs 100ms 间隙下的并发写最长等待 | `guards.py:112-121` 的实测表 |
| 13 | `INDEX_AS_PUBLISHER_SUSPECT` 复核项数量 | `research/v0.6.1/_work_lead/import4.txt:35` |
| 390 / 275 / 242 / 1.61 | naive 源数 / 机构数 / 仅 primary 机构数 / 膨胀比（修复后） | `records/independence_after_fix.json`（旧值 390/261/229/1.70 因平台域名当机构键已作废） |
| 390/390 → 0 | 导入后默认启用数量（改前 → 改后） | `_work_lead/enabled.txt`、`records/e2e_console.log` |
| 8 MiB / 2000 | 导入体积上限 / payload 记录数上限 | `config.py:92`、`import_service.PAYLOAD_MAX_RECORDS` |
| 23 / 23 / 8 / 355 | 本期两个测试文件的用例数与全量通过数 | `pytest tests -q`（本机 2026-11-29） |

### A.2 复现命令（Windows / PowerShell，全部离线）

```powershell
cd E:\Work\search\information-workbench\backend
$env:PYTHONPATH = "."
$py = "E:\Work\search\information-workbench\.venv\Scripts\python.exe"

# 安全加固 23 例（本地 http.server，绝不出网；-s 可看到分片提交的实测行）
& $py -X utf8 -m pytest tests/test_v06_1_security.py -q -s
# 审计修复回归 8 例
& $py -X utf8 -m pytest tests/test_v06_security_fixes.py -q
# 全量（期望 355 passed）
& $py -X utf8 -m pytest tests -q
```

`-s` 下会打印一行：
`[v0.6.1] 2000 条导入：commit=…ms chunks=… max_chunk_ms=…；并发写 ok=… fail=… max_wait=…ms`——
本文 §6 的数字就是这一行（机器负载不同会有波动，断言给的是上界 `<2000ms`，不是固定值）。

### A.3 本文不主张的三件事

1. **不主张"已无 SSRF 风险"**：主张的是"生产路径只有一个出网入口，且每跳重新校验 + 钉扎"，
   加上 JS 渲染未接线；Playwright 一旦接线，边界要重新证。
2. **不主张"导入不会影响写入"**：主张的是"单次持锁从整批降到 ~436 ms 量级，并发写实测 36/36 成功"。
3. **不主张"凭据不会泄漏"**：主张的是"已知形态的凭据在落库前被抹除，且库里扫不到"；
   未登记的凭据形态（自定义头名、路径令牌）不在覆盖面上。
