# v0.6.2 安全与准入修复复核（AUD-SEC-01/02/03、AUD-ADM-01、AUD-SCH-01 接线侧）

**一句话结论**：六条 P1 里，安全侧三条（AUD-SEC-01/02/03）与准入一条（AUD-ADM-01）在同一份 before/after 脚本下已经看不到审计原反例，但 AUD-SEC-03 的守卫只做到判定层验证、AUD-SCH-01 的负载实验被标记为 `MEASURED_BUT_INCONCLUSIVE`，所以本文只能说"审计反例不再复现"，不能说"安全验收通过"。

关联 defect_id：**AUD-SEC-01、AUD-SEC-02、AUD-SEC-03、AUD-ADM-01**，以及 AUD-SCH-01 的接线/闸门部分（预算数字见 `03_SCHEDULER_AND_BUDGET_FIXES.md`）。

## 0. 数字来源（本文所有数字只出自这些文件）

| 简称 | 完整路径 |
|---|---|
| 台账 | `docs/v0.6.2/01_DEFECT_RESOLUTION_REGISTER.json`（22 条；totals：total=22 / p1=16 / p2=6；status_counts：FIXED=16 / IN_PROGRESS=6） |
| `AUD-SEC-01.json` | `research/v0.6.2/records/sec_repro/AUD-SEC-01.json`（脚本 `research/v0.6.2/experiments/sec_repro.py`，两个真实回环 socket，假令牌） |
| `AUD-SEC-02.json` | `research/v0.6.2/records/sec_repro/AUD-SEC-02.json` |
| `AUD-SEC-03.json` | `research/v0.6.2/records/sec_repro/AUD-SEC-03.json`（渲染器被 instrument，无真实浏览器） |
| `adm_before` / `adm_after` | `research/v0.6.2/records/adm_repro/before.json` / `after.json`（脚本 `research/v0.6.2/experiments/adm_repro.py`，同一库副本） |
| `lead_105828` / `lead_121510` | `research/v0.6.2/records/lead_probe_20261130_105828.json`（最早=before）/ `lead_probe_20261130_121510.json`（最新=after） |
| 审计原文 | `E:\Work\Knowledge-OS\information-workbench-audit\docs\audit\v0.6.1\{04_SECURITY_AUDIT.md,05_ADMISSION_AND_SCHEDULER_AUDIT.md,10_DEFECT_REGISTER.json}` |

代码事实来自本工作区分支 `dev/v0.6.2` 的当前文件；**根因行号**是台账记录的基线 `e7a4ead` 行号（我没有检出的基线副本可对照），**修法行号**是我在本工作区逐行读到的行号。

---

## 1. AUD-SEC-01 跨源重定向保留认证头

**审计原文（摘要）**：`04_SECURITY_AUDIT.md` 反例表——"认证 URL 跨源 302｜第二源仍收到 Authorization 假令牌｜AUD-SEC-01 P1"；`10_DEFECT_REGISTER.json` 记 `fetch.py:919`，期望结果"不同源跳转清除 Authorization、Cookie 及配置认证头；HTTPS 降级拒绝携带凭据"，声称根因"headers 在循环外初始化，每跳复制而不判断 origin"。

**复现 before**（`AUD-SEC-01.json#before`）：

| 场景 | 第 2 跳实际收到的头 | 判定字段 |
|---|---|---|
| 跨主机 302（127.0.0.1→127.0.0.2） | authorization=`Bearer FAKE-AUDIT-TOKEN`、cookie=`sid=FAKE-AUDIT-COOKIE`、x_api_key=`FAKE-AUDIT-KEY`（三个都到了） | `authorization_leaked=true`、`cookie_leaked=true`、`api_key_leaked=true`、`auth_headers_dropped=[]` |
| HTTPS→HTTP 降级（`https://93.184.216.34/start`→`http://93.184.216.34/ok`） | `hop2_authorization="Bearer FAKE-AUDIT-TOKEN"` | `authorization_leaked=true`、`auth_headers_dropped=[]` |
| 同源两跳（正例对照） | 三跳均保留三头 | `authorization_kept=true`、`auth_headers_dropped=[]` |

**根因（file:line）**：基线 `backend/app/registry/fetch.py:919` 的 `send_headers = dict(headers)` 位于重定向 `while` 循环**之外**，每一跳整体复制，从不比较 scheme / host / port（台账 `root_cause` 原文；行号属基线）。

**修法（file:line）**：

- `backend/app/registry/netguard.py:33` 定义 `CREDENTIAL_HEADERS`（authorization / cookie / proxy-authorization）；`:51 is_credential_header()` 名字词根 + 值形态（Bearer/Basic/Digest/Negotiate/Token）双重判定；`:65 origin_of_url()` 取 scheme+host+port 且缺省端口归一化（http=80 / https=443）；`:79 same_origin()`；`:83 scoped_headers()` 在不同 origin 时摘除凭据类头并返回被摘名单。
- `backend/app/registry/fetch.py:980` `auth_origin = url`（凭据作用域绑定**原始** URL）；`:1030` 每一跳重新计算 `send_headers, dropped = netguard.scoped_headers(headers, auth_origin=…, request_url=current)`；`:1034` 累加到 `out.auth_headers_dropped`；`:1037` 写进 `out.redirect_chain[-1]["auth_headers_dropped"]`——这就是证据字段 `redirect_chain.auth_headers_dropped`。
- 降级被覆盖的原因写在 `netguard.py:88-91`：scheme 从 https 变 http 必然落在"不同 origin"，不需要单独分支。
- **可审计字段**：`FetchOutcome.auth_headers_dropped`（字段定义 `fetch.py:755`，进 `as_record()` 在 `:772`）；单跳明细另写 `redirect_chain[-1]["auth_headers_dropped"]`。也就是说"哪些头在哪一跳被摘"是可取证的，不是只留一句日志。

**after 数字 + 相邻正例**（`AUD-SEC-01.json#after`）：

| 场景 | 第 2 跳 | 被摘带头 |
|---|---|---|
| 跨主机 302 | authorization / cookie / x_api_key **全为 null**，三类 `*_leaked=false` | `["Authorization","Cookie","X-Api-Key"]` |
| HTTPS→HTTP 降级 | `hop2_authorization=null`、`authorization_leaked=false` | `["Authorization","Cookie","X-Api-Key"]` |
| 同源两跳（**正例**） | 三头照样携带（`authorization_kept=true`、`cookie_kept=true`） | `[]`（同源不误删） |

Lead 独立复现同向：`lead_105828.R1_redirect_auth.leaked_to_other_host=true` → `lead_121510` 为 `false`，且 `calls[1].authorization/cookie` 从 `"Bearer LEAD_FAKE_TOKEN"/"sid=LEAD_FAKE"` 变 `null`。

**边界（台账 remaining_risks 原文要点）**：凭据头判定含名字启发式，极端自定义头名（如 `X-Cred-Info: abc`）可能漏判，漏判方向是"多带"而非"误删"；同源判定基于 URL 字面，不看 CNAME/CDN。**没有**做真实第三方泄漏实验。

---

## 2. AUD-SEC-02 错误响应绕过响应体上限与总 deadline

**审计原文（摘要）**：`04_SECURITY_AUDIT.md`——"404 错误体，max_bytes=1024｜读取并保留 32768 字节｜AUD-SEC-02 P1"；`10_DEFECT_REGISTER.json` 记 `fetch.py:973`，要求"统一成功/错误/robots 读取器；限制解压输出并隔离解析资源"。

**复现 before**（`AUD-SEC-02.json#before`，`reader_impl="httpx.iter_bytes（无统一读取器）"`）：

| 用例 | 配置上限 | 实际消费 | 实际保留 | truncated |
|---|---|---|---|---|
| 404（MockTransport，32768 字节） | 1024 | 32768 | **32768** | false |
| 404 回环服务器（32768 字节） | 1024 | — | **32768** | false |
| 404 巨体（服务器 4194304 字节） | 1024 | 0（未走原始字节计数） | 65536 | false |
| 慢速 500（总时限 1.0s） | — | elapsed **4.05s** | 40 | false，`reason_code=null` |
| gzip 炸弹（8 MiB 全零） | 4096 | `decompressed_bytes_pulled=8388608` | 4096 | true，`reader_result=null` |
| robots 大文件（1 MiB） | — | — | `returned_chars=524288` | `reader_result=null` |

**根因（file:line）**：基线 `fetch.py:972` 错误分支 `resp.read()[: 64 * 1024]` 先把整个响应体**无上限读完**再切片；成功分支用 httpx `iter_bytes()`（自动解压在应用层判断之前发生）；robots 分支另有第三份自己的循环——三条路径三套行为（台账 `root_cause` 原文；行号属基线）。

**修法（file:line）**：

- 统一读取器：`netguard.py:191 read_bounded(resp, *, max_bytes, deadline_at, clock, chunk_size, max_raw_bytes)`——输出上限 + 原始字节上限 + **分块之间**检查 deadline；`:225` 用 `resp.iter_raw(chunk_size)` 且 `chunk_size` 默认 `None`（注释 `:205-208` 写明理由：攒满 N 字节再交会吞掉分块间 deadline 检查）。
- 有界解压：`netguard.py:132 _BoundedDecoder`（gzip 用 `zlib.decompressobj(16+MAX_WBITS)`、deflate 失败回退 raw deflate）、`:149 decode(chunk, room)` 每次最多产出 `room` 字节；未识别编码（br/zstd）不解压，按不透明字节受上限并置 `encoding_unsupported`。
- 三条路径同一函数：`fetch.py:64 BODY_READER="netguard.read_bounded"`；`:937` robots（`max_bytes=ROBOTS_MAX_BYTES`，`:66`=512KiB）；`:1093` 错误路径（`max_bytes=min(MAX_ERROR_BODY_BYTES, self.max_bytes)`，`:65`=64KiB）；`:1119` 成功路径（`max_bytes=self.max_bytes`）。
- 解析上限：`fetch.py:67 MAX_PARSE_BYTES = 4 * 1024 * 1024`；`:441-455 sniff_format` 只识别前 4 MiB，超出时把差值写进 evidence：`det.evidence.append("parse_truncated_bytes=%d" % parse_truncated)`（`:455`）——即 `parse_truncated_bytes` 字段，不静默截断。
- **截断原因可区分**：`FetchOutcome.body_truncated_reason`（字段 `:758`）在错误路径 `:1101-1103`、成功路径 `:1128-1130` 取 `"deadline"` 或 `"max_bytes"`，配合 `raw_bytes` / `content_encoding` 一起落库，审计能区分"超字节上限"与"超总时限"两种截断。

**after 数字 + 相邻正例**（`AUD-SEC-02.json#after`，`reader_impl="netguard.read_bounded"`）：

| 用例 | after 数字 | 对比 before |
|---|---|---|
| 404 Mock | consumed **1024**、stored **1024**、truncated true | 32768→1024 |
| 404 回环 | stored **1024** | 32768→1024 |
| 404 巨体 | stored **1024**、服务器实际写出 196608、`raw_bytes_consumed=65536`（客户端提前断开） | stored 65536→1024 |
| 慢速 500 | elapsed **1.03s**、`reason_code=TIMEOUT_TOTAL` | 4.05s→1.03s |
| gzip 炸弹 | `decompressed_bytes_pulled=0`、`raw_bytes=8176`、`bytes_out=4096`、`decoded_total=4096`、truncated true | 解压产出 8388608→4096 |
| robots 1 MiB | `reader_result={raw_bytes:524288, bytes_out:524288, truncated:true, chunks:8}` | 现在与成功/错误同一结构 |

**相邻正例**：成功大响应不被错误上限误伤——robots 在 512KiB 上限内 524288 字符全部保留（同上表）；台账回归清单里有 `tests/test_v062_security.py::test_sec02_success_full_body_is_not_truncated` 与 `test_sec02_robots_uses_the_same_bounded_reader`（台账 `regression_tests`；**本轮我没有复跑测试**）。

**边界**：deadline 是"分块间检查 + 单次 read timeout"的组合，不是可抢占中断；`br/zstd` 不假装解压；`resolve_host()` 的同步 DNS 仍无 timeout（台账 remaining_risks 原文）。

---

## 3. AUD-SEC-03 采集路径绕过 JS 全局禁用且未接子请求守卫

**审计原文（摘要）**：`04_SECURITY_AUDIT.md`——"JS 全局 false、局部 enabled=true｜collect 仍调用 render，私网 URL 未拒绝｜AUD-SEC-03 P1"；`10_DEFECT_REGISTER.json` 记 `js_render.py:103`，根因"全局检查只在 probe_service；adapter 仅检查局部 enabled；page.goto 无 page.route"，验收条件是**真实本地浏览器测试**。

**复现 before**（`AUD-SEC-03.json#before`）：`global_enabled_env="false"`、`js_render_enabled=false`、`renderer_has_page_route=false`；`collect_with_global_off`：`render_called=["http://127.0.0.1/private"]`、`render_calls=1`、`private_url_reached_renderer=true`、`reason_code=ADAPTER_REQUIRED`；`render_with_global_off`：`launch_calls=0`、`navigations=0`（该环境无 playwright，错误为 `No module named 'playwright'`）；`route_decisions.implemented=false`。

**根因（file:line）**：全局门禁 `guards.js_render_enabled()` 只在基线 `probe_service.py:452` 检查；适配器自身只查 `adapter_config.enabled`（基线 `js_render.py:102`）；collect 不经过 probe_service；`render()` 直接 `page.goto()`，主文档与子资源全由浏览器自行请求。

**修法（file:line）**：

- **全局门禁下沉到适配器入口**：`backend/app/registry/adapters/js_render.py:255 _run()`，门禁顺序固定为 ①运行时缺失（`:257`）②全局 `guards.js_render_enabled()`（`:263`，probe/collect 共用同一入口）③局部 `ctx.cfg("enabled")`（`:269`）④`ctx.budget.take(1)`（`:275`）。
- **渲染器本身**也再查一次：`js_render.py:127` 首行 `if not guards.js_render_enabled(): return …JS_RENDER_DISABLED`（零导航）。
- **`page.route` 子请求守卫**：`:92 route_decision()`（`guards.route_guard()` + `fetch.pin_url()` 记 `pinned_ip`）→ `:185 page.route("**/*", _handler)`，每个子请求（含重定向每一跳）`abort()` 或 `continue_()`；`:196-201` 若守卫**一次都没被调用**则丢弃结果并返回 `JS_GUARD_UNVERIFIED`（fail-closed）；`:158` 主文档用 Chromium `--host-resolver-rules=MAP <host> <ip>` 尽力钉扎，启动失败则退回普通启动并记 `resolver_pinned=false`。
- **默认仍关闭**：`guards.py:42 JS_RENDER_DEFAULT = False`、`:90 js_render_enabled()` 读 `IW_REGISTRY_JS_RENDER`。台账 `remaining_risks` 原话："**未做真实浏览器端到端验收**：本 venv 没有 Playwright（`import playwright` → ModuleNotFoundError）"，并写"按工单要求'做不完整就保持禁用'，全局开关默认 false，且未实现端到端验证前**不建议运维开启**"。因此这一项的状态是"门禁已下沉 + 守卫已接线 + 默认关闭"，守卫在真实浏览器端到端验证之前不开启。
- **probe 侧口径同步**：`probe_service.py:454` 在全局关闭时仍直接返回 `JS_RENDER_DISABLED`（"Playwright 渲染默认禁用（IW_REGISTRY_JS_RENDER=false）"），与适配器入口一致，因此 probe 与 collect 两条路径对同一个开关给出同一个原因码。

**after 数字 + 相邻正例**（`AUD-SEC-03.json#after`）：`renderer_has_page_route=true`；`collect_with_global_off`：`render_calls=0`、`render_called=[]`、`private_url_reached_renderer=false`、`reason_code=JS_RENDER_DISABLED`；直接调 `render()`：`reason_code=JS_RENDER_DISABLED`、`launch_calls=0`、`navigations=0`。守卫判定表：

| 子请求 | 判定 | 原因 |
|---|---|---|
| `file:///etc/passwd` | abort | `SCHEME_BLOCKED` |
| `data:text/html,…` | abort | `SCHEME_BLOCKED` |
| `http://127.0.0.1:1/private.png` | abort | `CROSS_ORIGIN_BLOCKED`（`origin=http://127.0.0.1:1 allowed=http://origin.repro.example:4465`） |
| `http://other.repro.example:4466/x` | abort | `CROSS_ORIGIN_BLOCKED` |
| `http://origin.repro.example:4465/pixel.png`（**正例**） | allow | `pinned_ip=127.0.0.1`、`resolved_ips=[127.0.0.1]` |

Lead 复现同向：`lead_105828.R3_js_global_disable.render_calls=["http://127.0.0.1/private"]` → `lead_121510` 为 `render_calls=[]`（`global_enabled` 两次都是 false）。

---

## 4. AUD-ADM-01 人工状态迁移可绕过准入证据

**审计原文（摘要）**：`05_ADMISSION_AND_SCHEDULER_AUDIT.md`——"API 允许 enabled 直接修改；状态图只有相邻迁移约束……独立无 probe/质量 0 候选经过三次合法 PATCH 即可 active、enabled、进入 `_due_candidates`"；并写"`assert_signal_safety` 仅在 guards 定义与 service 只读包装中出现；生产启用/transition 未调用。研究准入脚本不是生产 API 的安全边界"。`10_DEFECT_REGISTER.json` 记 `api/registry.py:261`。

**复现 before**（`adm_before`）：五次 PATCH 全部 `http_status=200`（`[200,200,200,200,200]`，与台账 `before_after.before.chain_http_status` 一致），终态 `status=active`、`enabled=true`、`quality_score=0.0`，`probe_rows=0`，`in_due_candidates=true`；`only_enabled_on_candidate.http_status=200`、`changed=["enabled"]`（candidate 上单纯开 enabled 也成功）。

**根因（file:line）**：基线 `backend/app/api/registry.py:261` 的 PATCH 只校验状态图；`enabled` 在通用字段循环里被直接赋值；`guards.assert_signal_safety()` 没有生产调用点（台账 `root_cause` 原文；行号属基线）。

**修法（file:line）**：新增唯一生产准入服务 `backend/app/registry/admission.py`，`admit()`（`:185`）做 13 项结构化判定并返回 `AdmissionDecision`，`apply_admission()`（`:356`）是唯一写 `enabled` 的落库点，`enable_source()`（`:381`）供 API/CLI/批量共用，`enqueue_denial()`（`:404`）把拒绝写复核队列 `ADMISSION_DENIED`。

**`admit()` 的 13 项检查**（判据与失败码全部读自 `admission.py:215-343`；下表按执行顺序）：

| # | 检查项 | 判据 | 失败码 |
|---|---|---|---|
| 1 | `source_exists` | `session.get(RegistrySource, id)` 有行（`:215-221`） | `SOURCE_NOT_FOUND` |
| 2 | `not_deleted` | `not row.soft_deleted`（`:224`） | `SOURCE_DELETED` |
| 3 | `status_admittable` | `status ∈ {verified, active, degraded}`（`:60`、`:230`） | `STATUS_NOT_ADMITTABLE` |
| 4 | `probe_present` | `latest_probe()` 非空（`:239`） | `NO_PROBE` |
| 5 | `probe_fresh` | `age_hours ≤ registry_admission_probe_max_age_hours`，默认 168h（`:54`、`:246-253`） | `PROBE_STALE` |
| 6 | `sample_parsed` | `probe.sample_parsed` 为真且 `failure_reason` 为空（`:254`） | `NO_PARSED_SAMPLE` |
| 7 | `quality` | `score ≥ registry_admission_min_quality`（默认 50.0）且 `tier ≠ "E"`（`:271-273`） | `QUALITY_TOO_LOW` |
| 8 | `role_primary` | `service.role_of(row) == "primary"`（`:281-282`） | `NON_PRIMARY_ROLE` |
| 9 | `not_index_pseudo_primary` | 声明 primary 但 `guards.index_domain_of(endpoint)` 命中索引域名（`:287-289`） | `INDEX_PSEUDO_PRIMARY` |
| 10 | `organization` | `row.organization_id` 非空（`:294`） | `NO_ORGANIZATION` |
| 11 | `robots_allowed` | probe/legal 的 `robots_status` 不在 `(disallowed, blocked, denied)`（`:58`、`:300-302`） | `ROBOTS_DISALLOWED` |
| 12 | `access_mode` | 落在默认集合 `{open, free_key, public, rss, api_public}`（`:57`、`:308-309`） | `ACCESS_MODE_NOT_COLLECTABLE` |
| 13 | `signal_safety` | `guards.assert_signal_safety(...)` 的 `blocking` 为 False——**唯一生产调用点**（`:319-322`） | `SIGNAL_SAFETY_BLOCKED` |

第 14 项 `body_available` 是**条件项**：仅当 `require_text=True` 时追加，判据 `text_chars > 0` 且 `≥ registry_admission_min_text_chars`，失败码 `NO_BODY_TEXT`（`:336-343`）。`adm_after` 里默认路径产出的 `checks` 恰好是上表 13 条（`after.json` 的 `admission.steps[2].checks` 逐条可见）。

**全部调用点（文件:行）**：

| 调用点 | 位置 | 作用 |
|---|---|---|
| PATCH 准入闸门 | `backend/app/api/registry.py:250` | `enabled=false→true` 或 `status→active` 且确会变化时调 `admit(target_enabled=True)`（条件判定在 `:240-243`） |
| 拒绝留痕 | `backend/app/api/registry.py:254` | `enqueue_denial()` 写复核队列 |
| `enabled` 唯一落库 | `backend/app/api/registry.py:353` | `apply_admission()`；`enabled` 已被排除在通用字段循环外（`:276-277`） |
| 暂停缓存失效 | `backend/app/api/registry.py:372` | `note_pause()`（`enabled`/`status` 变化后立刻生效） |
| 只读预检 | `backend/app/api/registry.py:391` | `GET /registry/sources/{id}/admission` → `admit(target_enabled=False)` + `pause_state()` |
| 共用服务 | `backend/app/registry/admission.py:381` | `enable_source()` |
| 批量启用脚本 | `research/v0.6.2/scripts/enable_batch.py:83/87/93` | `admit()` → `enqueue_denial()` 或 `apply_admission()`；`:113` 结束调 `note_pause(None)` |
| 调度侧闸门 | `backend/app/scheduler/registry_runner.py:452 / 462 / 467 / 710` | `pause_state()`（暂停闸门；证据准入不在每 tick 重跑，见 remaining_risks） |

**四种反例被拒的响应码与原因码**：

| 反例 | 响应 | 原因码 | 出处 |
|---|---|---|---|
| 候选（candidate）直接 `enabled=true` | **422** `ADMISSION_DENIED` | `STATUS_NOT_ADMITTABLE`（`decision_code`） | `adm_after.admission.only_enabled_on_candidate`；`backend/tests/test_v062_admission.py:135-139` |
| 无正文（`require_text=True`，`text_chars=0`） | `admit()` 直接返回不通过（不产生 HTTP 响应） | `NO_BODY_TEXT` | `test_v062_admission.py:164-177`；同源在 `require_text=False` 下 `d2.ok` 为真（证明拒绝确实来自"正文"一项） |
| 索引伪 primary（`endpoint=https://api.crossref.org/works?query=ai`，`role=primary`） | **422** | `INDEX_PSEUDO_PRIMARY` | `test_v062_admission.py:143-152` |
| 过期 probe（40 天前，超 168h） | **422** | `PROBE_STALE` | `test_v062_admission.py:155-161` |

状态迁移冲突与纯属性写入的分流写死在 `api/registry.py:257-265`：`active_requested` → **409**，否则（只写 `enabled`）→ **422**，两者都带 `decision_code` / `failed_codes` / `checks`。

**after 数字 + 相邻正例**（`adm_after`）：五次 PATCH 的 `http_status` 为 `[200, 200, 409, 422, 409]`（与台账 `after.chain_http_status` 一致）；终态 `status=verified`、`enabled=false`、`quality_score=0.0`、`probe_rows=0`、`in_due_candidates=false`、`admitted_via_patch=false`；被拒那次 `failed_codes` 含 `NO_PROBE`、`PROBE_STALE`、`NO_PARSED_SAMPLE`、`QUALITY_TOO_LOW`，而 `signal_safety`、`role_primary`、`access_mode`、`robots_allowed`、`organization` 均为 `ok=true`（说明拒绝来自证据项而非"全关"）。**正例**：`test_v062_admission.py:206-239` 的合格源（quality 78.0 / tier B + 新 probe）预检 200、`admission.ok=true`、PATCH 200、`changed` 含 `enabled`、evidence 里出现 `kind=admission` 且 `code=ADMITTED` 的回执、`status→active` 有 `source_status_history` 行并进入 `_due_candidates`——**这是测试断言，本轮我没有复跑**。

---

## 5. Lead 独立复现 before/after 对照（不做任何加工）

| 项 | before（`lead_105828`） | after（`lead_121510`） | 读法 |
|---|---|---|---|
| R1 跨源认证头泄漏 | `leaked_to_other_host=true`、`cookie_leaked=true` | `false` / `false` | 第 2、3 跳 `authorization/cookie` 变 `null` |
| R1 预算（3 次请求扣账） | `budget_used_for_3_requests=1` | `3` | 见 03 文档的按 attempt 计账 |
| R2 错误体存储字节 | `stored_bytes=32768`（`configured_max=1024`） | `stored_bytes=1024`（`stream_consumed=4096`） | 上限生效 |
| R3 渲染调用次数 | `render_calls=["http://127.0.0.1/private"]`（1 次） | `render_calls=[]`（0 次） | 全局 false 在 collect 路径生效 |
| R4 状态迁移放行次数 | 3 次 transition 的 `blocked` 全为 `false`（即 **3 次全放行**） | 3 次全 `blocked=true`，`status_code` = 422 / 409 / 409（放行 **0 次**） | 见下方说明 |
| R4 `in_due_candidates` | `true`（零证据源当轮就进了到期候选） | `false`（重复复核仍为 false） | 源停在 `verified` 且 `enabled=false`，`admit()` 每次都拒，因此它永远不会再进入到期候选 |
| R5 暂停后是否执行适配器 | `executed_adapter=true`、`counts_as_new_request=true` | `false` / `false` | 与 03 文档的暂停闸门对应 |

R4 的口径必须说清：`lead_121510.R4_admission_bypass.transitions[*].changed` 三次都是 `null`、`blocked` 都是 `true`，即"零次改动被接受"；before 的 `changed` 分别是 `["enabled","status"]`、`["status"]`、`["status"]`。因此"3 次→0 次"指的是**被接受的迁移次数**；`research/v0.6.2/records/v062_final_metrics.json` 里 `R4_blocked_before=3` 与 `R4_blocked_after=3` 两个字段语义相反却数值相同，引用时应回到两份 `lead_probe` 原文件，不要引用该汇总字段。

（复核时我另看到一份更新的 `research/v0.6.2/records/lead_probe_20261130_132141.json`：R1 `leaked_to_other_host=false` / `budget_used_for_3_requests=3`、R2 `stored_bytes=1024`、R3 `render_calls=[]`、R4 三次 `blocked=true`（422/409/409）且 `in_due_candidates=false`、R5 `executed_adapter=false`，与 `lead_121510` 五项逐项相同，结论不因第三份复现而改变。）

---

## 6. 本文与台账不一致之处（如实记录）

1. **状态口径**：台账 22 条里 `AUD-ADM-01`、`AUD-SCH-01`、`AUD-SCH-02` 的 `resolution_status` 都是 `IN_PROGRESS`，`reproduction_status` 中 `AUD-ADM-01` 与 `AUD-SCH-02` 为 `OPEN`、`AUD-SCH-01` 为 `REPRODUCED_THEN_FIXED`；而修复方片段（`research/v0.6.2/register/*.json`）分别写 `FIXED_PENDING_VERIFY` / `FIXED_PARTIAL_PENDING_MERGE` / `FIXED_PENDING_VERIFY`。`v062_final_metrics.json` 的 `merge_report.status_raw` 保留了这三个原始值，说明台账是"合并后降级"的结果。本文按台账口径一律称"待验证"。
2. **检查项个数**：`admission.py:13` 的模块注释说"六项检查"，`research/v0.6.2/register/AUD-ADM-01.json` 的 `fix_summary` 说"八项结构化检查"，而 `checks` 数组与 `adm_after` 实测都是 **13 条**（外加 `require_text=True` 时才出现的第 14 条 `body_available`）。本文按代码与实测写 13 项。
3. **建库默认值**：台账称"迁移/建库默认值 `server_default=0`"，`backend/app/registry/models.py:158` 确实是 `server_default="0"`，但我在迁移后的验收库 `data/runtime/v062_acceptance.db`（`alembic_version = 0015_v062_data_migration_log`）里读到的 `registry_sources` DDL 仍是 `enabled BOOLEAN DEFAULT '1' NOT NULL`（该库 `enabled` 分布：0→380 行、1→10 行）。原因是列默认值走 ORM `create_all` 才生效、既有库迁移不改列默认；`tests/test_v062_admission.py:317` 的 `test_schema_default_enabled_is_zero` 用的是 `conftest.create_all()`，所以**不能**用该断言推断验收库里裸 INSERT 也默认 0。
4. **SEC-03 的"FIXED"边界**：台账 `resolution_status=FIXED`，但同一条 `remaining_risks` 第 1 条就写明未做真实浏览器端到端验收。本文只承认"判定层已验证 + 默认关闭"。
5. **合并时丢字段**：`AUD-SEC-01/02/03` 三条在台账里保留了 `modified_files[].key_lines` 与结构化 `reproduction_evidence[].before/after`；而 `AUD-ADM-01` 的台账条目**没有** `checks`、`call_sites`、`before_after` 三个键（这三个键只存在于 `research/v0.6.2/register/AUD-ADM-01.json`），其 `reproduction_evidence` 也退化成字符串列表。所以本文第 4 节的 13 项表与调用点表是我从 `admission.py` / `api/registry.py` 逐行重读 + 片段 + `adm_after.checks` 三方对齐得到的，不是从台账直接抄的。

**本文不主张的结论**：不主张"跨源跳转已经不可能带凭据"（自定义头名仍可能漏判）、不主张"任意压缩炸弹都不会爆内存"（只证明 `gzip/deflate` 有界，`br/zstd` 走不透明透传）、不主张"JS 渲染路径已安全"（守卫只经判定层与假 Playwright 回放验证，默认关闭）、也不主张"准入已无法被绕过"（直接改库绕过 PATCH 时，每 tick 只有暂停闸门兜底 `enabled/status`，证据准入不会重跑）。
