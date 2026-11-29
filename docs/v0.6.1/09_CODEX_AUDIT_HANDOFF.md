# 09 · v0.6.1 独立审计交接（Codex 侧，对抗性）

> 审计对象：分支 `dev/v0.6.1`（HEAD `852b32e`），文档 `docs/v0.6.1/00..08`、融合层 `research/v0.6.1/fusion/`、Stage C/G 记录、后端 `app/registry/*` 与 `app/scheduler/registry_runner.py`、测试 `tests/test_v06_1_*`。
> 审计时间：2026-11-29 20:50–21:10（北京时间）。**交付方在本窗口内仍在写文档**：`00`（20:51）、`04`（20:53）、`05`（20:55）在本审计开始后才落盘，本报告以 20:56 快照为准。
> 方法：不复用交付方任何统计脚本；全部数字从原始记录（`gemini_live_probe.jsonl` / `stage_c_final.json` / `gemini_raw/02_SOURCE_REGISTRY.json` / `fusion/out/*.json`）与运行库 `data/runtime/workbench.db`（**只读 URI** 打开）独立复算。临时脚本在 `research/v0.6.1/_audit/`，**未修改任何产品代码或文档**。

---

## §0 裁决

**PASS WITH FIXES。**

一句话理由：**数字基本可复算、167 条新材料抽检 8/8 真实无编造、SSRF/deadline 实现经对抗测试未被攻破**；但（a）文档有 **8 处数字与其自身引用的记录文件不符**；（b）`ingest_bridge` 与融合层都把**平台域名当机构身份**，导致 v0.5 侧 CMA/MHRA 被并成一家、11 个 publisher 被拆到多个 org、库内多出 5 行 `AUTO_REGISTRY` 幽灵 publisher——**独立性口径因此两个方向同时失真，229 这个数字不可用**。

---

## §1 复算对照表（文档值 vs 复算值）

### 1.1 一致（逐项命中，可放心引用）

| 指标 | 文档值 | 复算值 | 差异 |
|---|---|---|---|
| `gemini_live_probe.jsonl` 行数 | 251 | 251 | ✓ |
| L1 官方入口可达 | 225 | **225** | ✓ |
| L2 采集端点可达 | 194 | **194** | ✓ |
| L3 样本获取 | 167 | **167** | ✓ |
| L4 样本可解析 | 128 | **128** | ✓ |
| 首轮 L1/L2/L3/L4（`03` §1） | 223/181/148/113 | **223/181/148/113** | ✓ |
| 融合前 141+251 | 392 | 392 | ✓ |
| 去重移除 | 2（跨库 1 + 库内 1） | **2**（`cross_exact_endpoint_pairs=1`、`within_provider_exact_endpoint_groups=1`） | ✓ |
| 融合后 | 390 | **390** | ✓ |
| self_built/gemini/merged | 140/188/62 | **140/188/62** | ✓ |
| `default_enabled=True` | 45 | **45**（False 206） | ✓ |
| 其中需凭据/UA 仍默认开 | 13（28.9%） | **13**（API_KEY_FREE 7、USER_AGENT_REQUIRED 2、LOGIN_OPTIONAL 2、OAUTH2_FREE 1、API_KEY_OPTIONAL 1） | ✓ |
| 核心 Tier1+Tier2 | 50（10+40） | **50**，且 `status=verified` 50/50、`publisher_role=primary` 50/50、`is_index` 0/50 | ✓ |
| 准入门禁拒绝数 | 159/13/15/29/14/10/5 | **159/13/15/29/14/10/5**（`gate_report.json`） | ✓ |
| 其余准入分类 | 后台 80/索引聚合 15/受限 36/不可用 35 | **80/15/36/35** | ✓ |
| `access_mode`（融合后） | open 294/free_key 67/unknown 16/institutional 6/blocked 4/manual 3 | **同**（和 390） | ✓ |
| `endpoint_kind`（融合后） | json_api 157/html_list 117/rss 54/… | **同**（和 390） | ✓ |
| 独立性键/org/group | 274/261/343 | **274/261/343** | ✓ |
| 复核队列 | 95 行 + 9 类分布 | **95 行，分布逐类相符** | ✓ |
| schema 校验 | 390/390，0 失败 | **390/390** | ✓ |
| 库内 registry_sources | 390 | **390** | ✓ |
| 库内 enabled | 10 | **10** | ✓ |
| 库内 status 分布 | verified193/degraded106/probed54/dead15/suspended13/active9 | **同** | ✓ |
| 新材料（`article_id>2571`） | 167 | **167**（其中 187 条 id>2571，20 条无 `registry_source_id`） | ✓ |
| 带 `registry_source_id` | 167/167 | **167/167** | ✓ |
| `published_at IS NULL` | 0 | **0** | ✓ |
| `time_state=BACKFILL` | 165/167 | **165**（+2 `NEW`） | ✓ |
| `material_links` | 207（exact 206/reprint 1） | **207（206/1）** | ✓ |
| 后端测试 | 355 passed | **355 passed**（119.97s） | ✓ |
| Gemini 侧 tier/verification/source_type | S81/A140/B26/C4；123/98/26/4；190/20/19/17/3/2 | **全同** | ✓ |

### 1.2 **不一致（点名 8 处）**

| # | 文档位置 | 文档值 | 复算值 | 说明 |
|---|---|---|---|---|
| **1** | `03_LIVE_SOURCE_VALIDATION.md:165`（§6，45 个默认核心） | L4 通过 **19** | **25** | 按 `stage_c_final.json`（端点修正后，与 §1 的 128/251 同源）逐条数 `levels.sample_parsed=True` 得 25。文档 19+9+6+5+1+5=45 的自洽是**凑出来的**：正确拆分为 L4 25 / 仅 L3 9 / 需凭据 5 / robots 1 / 不可用 5。交付方自己的 `gemini_audit/core45_analysis.json` 又写 `"programmatic": 38`——三个数字（19/25/38）互不相符 |
| **2** | `03_...:19`、`03_...:132`、`08_KNOWN_LIMITATIONS.md:19` | **62** 条声明 `json_api`/`REST_API` 实测返回 HTML | 声明 `json_api` 且实测 html = **76**；声明 `REST_API` 且实测 html = **88**；实测 html 总数 164 | 同一个「62」被套在两个不同分母上，且**两个分母都算不出 62**。另：`03` §4.5 的「声明 RSS/ATOM 30，实测符合 3」复算**精确命中**（30→3），说明是同批数据里单点算错 |
| **3** | `06_CORE_SUBSCRIPTION_CATALOG.md:12`、`:129`、`:205`、`08_...:33` | 需配置 **25** | **15** | `records/admission_batches.json` 与 `admission_summary.json` 均为 `needs_config: 15`；`06` §6 表体自己只列了 **15 行**。标题个数比表体多 10 |
| **4** | `07_END_TO_END_ACCEPTANCE.md:20`、`:123` | 连续失败 **18** 次、退避 **12 h** | **6** 次、**2.67 h** | 文档同页声明的证据文件 `stage_g_extra_checks.json` 写的是 `consecutive_failures: 6`、`backoff_hours: 2.67`、`backoff_until …15:27`（next_run 18:47）。引用记录与正文互相矛盾 |
| **5** | `07_...:22` | 研究工具 **50 passed** | **46 passed + 4 failed** | `research/v0.6/source_engineering/tests/test_se_v06.py` 实跑：4 failed（`ModuleNotFoundError`）、46 passed。50 是**收集数**不是通过数 |
| **6** | `07_...` §1 步骤 4 | 本轮「**新增 167** 条 articles」 | 该轮记录 `e2e_run_round4.json` 为 `articles_before 2576 → after 2738`，即 **162** | 167 = 基线 2571 起的累计值；162 = 第 4 轮增量。同页 `07` §3 的「110 条 / 66%」用的是 167 分母，进一步固化误读 |
| **7** | `06_...:9` | 「本次修掉了 v0.6 遗留的 `enabled` **服务端默认值 1** 的问题」 | `models.py:156` 仍为 `server_default="1"`（库内 `PRAGMA table_info` 亦为 `'1'`） | 只修了**调用点**（`import_service.py:821` 显式 `row.enabled=False`），**服务端默认值一字未改**。同类缺陷可复发；`08_...:69` 的表述（「已修但影响面需知」）才是准确的 |
| **8** | `06_...` §2 标题 | Tier1「10 个，**已通过端到端验证**」 | 9 通过 / **1 失败**（`src_s5znskllgcdyisjr` IETF，`error_type=ADAPTER`、`items=0`） | 与同批次 `07_...` §3「**失败**」及 `08_...` §E.5「IETF JSON API 仍失败」直接冲突。注：审计期间该源被新脚本 `configure_ietf.py` 补上映射并产出 1 篇文章（`article_id 2749`），即**交付时点的文档与代码状态不同步** |

> 另有两处「数字不算错、但表述不完整」：`06_...:6` 受限 36 只列了 20 行样例；`07_...` §6 C1「20 个索引/聚合源被排除」——库内实际是 index 40 + aggregator 3 + republisher 3 + manual 3（`publisher_role` 分组），与 20 不符。

---

## §2 「真实数据」抽检（8 条，独立发起的 8 次 HTTP）

抽检口径：从 `articles WHERE article_id>2571` 中按来源分层，每个来源取中位一条，恰好 8 个 registry 来源 → **8 次 GET**（用产品自己的 `HttpClient`，主机限速 1.2s、IP 钉扎全开）。**全程仅 8 次外部请求，未超预算。**

| # | article_id | 来源 | 原 URL（域名） | HTTP | 标题命中 | 日期不矛盾 | 域名与 registry 端点一致 | 结论 |
|---|---|---|---|---|---|---|---|---|
| 1 | 2582 | Microsoft Research | microsoft.com | 200 / 259 KB | ✓ | ✓ 2026-11-03 | ✓ | **真实**，正文 41,782 字 |
| 2 | 2597 | 美联储新闻稿 | federalreserve.gov | 200 / 85 KB | ✓ | ✓ 2026-11-12 | ✓ | **真实**，但入库正文 0 字 |
| 3 | 2622 | PostgreSQL RSS | postgresql.org | 200 / 15 KB | ✓ | ✓ 2016-10-27 | ✓ | **真实**（2016 年老文档，已标 BACKFILL），正文 0 字 |
| 4 | 2642 | Our World in Data | ourworldindata.org | 200 / 159 KB | ✓ | ✓ 2026-10-05 | ✓ | **真实**，正文 22,047 字 |
| 5 | 2653 | Carbon Brief | carbonbrief.org | 200 / 102 KB | ✓ | ✓ 2026-11-12 | ✓ | **真实**，正文 0 字 |
| 6 | 2749 | IETF Datatracker | ietf.org | 200 / 968 B | ✓ | ✓ 2026-05-20 | ✓ | **真实**（JSON API 单条） |
| 7 | 2574 | arXiv cs.AI | arxiv.org | 200 / 42 KB | ✓ | ✓ 2026-11-25 | ✓ | **真实**，正文 2,740 字 |
| 8 | 2679 | UK MHRA | www.gov.uk | 200 / 91 KB | ✓ | ✓ 2025-10-27 | ✓ | **真实**，正文 0 字 |

**结论：8/8 未发现编造内容。** URL 真实存在、标题与页面一致、`published_at` 与页面日期不矛盾、文章域名与 `registry_source_id` 指向的端点域名（registrable domain）全部一致。**「编造内容」这一最高优先级假设被证否。**

但要注意两个「真实 ≠ 可用」的事实（并非造假）：
1. **8 条里 5 条入库正文为 0 字**（`extraction_status=failed`）。全量口径 120/167 正文为 0（仅 47 条有正文），与 `07` §2、`08` §C.6 自述一致。
2. 第 3 条是 **2016 年** 的文档页被当作「新材料」入库——它被正确标了 `BACKFILL`，但 `versions.rss` 里混有十余年前的 changelog 页，说明「新材料」是「新入库」而非「新发生」。

---

## §3 去重与独立性验证

### 3.1 `material_links` 语义：「0 个 material 被多源引用」是**结构性恒真**，不是证据

`ingest_bridge.py:343-356`：唯一键 `(material_key, article_id)`，命中即 `return False`。
`ingest_bridge.py:349-355`：`has_primary` 只看 `material_key`，所以 `is_primary_material` 只给第一条。
两条合起来的效果：**跨源同 canonical URL 时永远不会写第二条边**（`test_v06_1_ingest.py:290` 明确断言 `stats_b["linked"] == 0`）。

因此 `stage_g_extra_checks.json` 的 `materials_cited_by_multiple_sources: 0` 与 `08`/`07` 拿它当「同源转载不虚增独立信源」的证据，是**循环论证**：真正挡住重复 `Article` 的是 `_ingest_one` 里的 `dedup.find_exact` + `content_hash`（`ingest_bridge.py:415-431`），`material_links` 根本没机会变多。库内实测印证：207 条边只覆盖 **9 个** `source_id`（10 个启用源里 IETF 当时失败），且 material_key 组 >1 来源 = 0（恒真）。

**副作用（真实缺陷）**：同一材料被第二个源收录时，**第二个来源的归属被静默丢弃**——边仍指向第一个源的 `source_id`，`articles.source_metadata.registry_source_id` 也仍是第一个源。所以「这条材料被几家媒体转载」这件事在库里无从查证。

### 3.2 `independence_summary` 确实只计 primary（代码层正确）

`service.py:679-688`：`primary = [r for r in recs if role=='primary']`，`primary_orgs` 只取 primary 的 `organization_id`；`:729` 还有一条 `assert` 守住这条不变量。库内复核：primary 341 / index 40 / aggregator 3 / republisher 3 / manual 3 → **`primary_only_organization_count = 229`**，`naive_source_count=390`，膨胀比 1.70。**代码口径无误。**

### 3.3 但分母本身被 `organization_id_for` 破坏——两个方向同时失真

`se_v06/registry.py:186-188`：
```python
def organization_id_for(legal_name, homepage=""):
    dom = registrable_domain(host_of(homepage)) if homepage else ""
    return make_id("organization", dom or re.sub(r"\s+", "", legal_name))
```
**机构 ID 的唯一键就是 registrable domain。** `fuse.py:61-68` 明明定义了 `PLATFORM_DOMAINS`（含 `github.com`、`gov.uk`、`ec.europa.eu`…），但它只在**匹配启发式**里被排除（`fuse.py:685`、`:841`），**从未用于 `organization_id_for`**。结果：

**方向 A：不同机构被并成一家（低估独立数）**——21 个 org 直接以平台域名为键：

| organization_id | 键（域名） | 被并入的不同 publisher | 隐藏的 org 数 |
|---|---|---|---|
| `org_hlvqajdahaog6jmo` | github.com | **Alibaba Cloud、Baidu、DeepSeek、Ecma TC39、GitHub、Model Context Protocol、PyTorch/Meta、MITRE**（8 家 / 9 源） | **7** |
| `org_w24644atxsdii7db` | ec.europa.eu | DG COMP、European Commission、Eurostat（10 源） | 2 |
| `org_7ybbttwtu22bvp4u` | gov.uk | **CMA、MHRA、GOV.UK GDS** | 2 |
| `org_b3qvw2cvay5ajs5p` | github.io | 大都会博物馆、Rust Project | 1 |
| 其余 17 个（arxiv/zenodo/who.int/nasa.gov/un.org/worldbank.org…） | — | — | 0 |

合计隐藏 **12 个** 独立机构 ⇒ 若平台域名不作 org 键，`primary_only_organization_count` 应为 **≈241**，而不是 229。

**方向 B：同一机构被拆成多家（高估独立数）**——同一 `publisher_name` 落在 2–3 个 `organization_id` 下，共 **11 例**：

| publisher_name | org 数 | 备注 |
|---|---|---|
| Publications Office of the European Union | **3** | `org_z2ziklhyrjchdw3g / org_f2y3t3d6bbfuuwdr / org_tlwddxrpf2dufka3` |
| Hugging Face / Alibaba Cloud / DeepSeek / Baidu | 2 | 一个走 homepage 域名、一个走名称回退 |
| The MITRE Corporation | 2 | `org_hlvqajdahaog6jmo`(github.com) 与 `org_pzrsxpqthdqpinbp` |
| CNCF / Library of Congress / Stack Overflow / The National Archives (UK) / Wikimedia Foundation | 2 | 同上 |

这直接**推翻 `02_SCHEMA_MAPPING_AND_DEDUPLICATION.md:6.1` 的「provider 内部同 0：没有任何一个 `publisher_name` 出现在两个 `organization_id` 下」**——该结论只对 Gemini 原始 44 字段成立，对**融合后的登记表（即交付物）不成立**。根因是 `organization_id_for` 中 `dom or name` 的二选一回退：有 `official_website` 与没有的两条同主体记录必然分家。

**结论**：`07` §0「独立性按 primary 机构，390→261→229」这条链路每一步算术都对，但**输入键不可靠**，229 不能作为独立性结论使用。

---

## §4 安全漏洞尝试（构造的用例 + 结果）

产品实现见 `fetch.py`（`check_scheme` / `is_public_ip` / `assert_safe_url` / `pin_url` / `_PinnedTransport` / `get()` 重定向循环）与 `guards.py`（旋钮、`check_mime`、`redact*`）。

### 4.1 SSRF 输入矩阵（29 例，离线，`assert_safe_url` 真实实现）→ **28 拦截 / 1 放行（放行是对的）**

拦截成功：`127.0.0.1`、`127.1`、`0.0.0.0`、`http://0/`、十进制 `2130706433`、十六进制 `0x7f000001`、八进制 `017700000001`、`[::1]`、**`[::ffff:127.0.0.1]`**（`is_public_ip` 里有 `ipv4_mapped` 归一，`fetch.py:115-116`）、`[::ffff:169.254.169.254]`、`169.254.169.254`、`[fd00:ec2::254]`、`10/8`、`192.168/16`、`172.16/12`、`100.64/10`（CGNAT）、`[fe80::1]`、`localhost`、`metadata.google.internal`、`instance-data`、`.local` 后缀、单标签 `intranet`、`file:`、`gopher:`、`http://evil.com@127.0.0.1/`、`http://127.0.0.1#@evil.com/`、`[::ffff:0.0.0.0]`、`[64:ff9b::7f00:1]`（NAT64）。
唯一「放行」是 `http://127.0.0.1:80@evil.com/`——`urlsplit` 解析出的主机是 `evil.com`（公网），实际连的也是 `evil.com`，**不是绕过**，是我的用例标签起错。

### 4.2 重定向到内网（真实本地服务器 + 逐跳重钉扎）

构造：`127.0.0.1:PORT/redir` 返回 `302 → http://169.254.169.254/latest/meta-data/`（第一个环回地址按项目自身测试的做法打桩放行）。结果：

```
error_type = SSRF_BLOCKED_REDIRECT    reason_code = BLOCKED
redirect_chain = [{"from":"http://127.0.0.1:PORT/redir","to":"http://169.254.169.254/latest/meta-data/","status":302}]
```
→ **内网跳在发请求之前被拦**，`fetch.py:890-906` 的「不预先 assert、交给下一轮 `_pin()` 校验+钉扎」的设计成立。同主机换端口重定向（`302 → 127.0.0.1:OTHER/ok`）正常放行且 `pinned_ip` 仍为旧 IP，无越权。

### 4.3 慢速吐字节 vs 整体 deadline

构造：本地服务器每 0.2s 吐 10 字节持续 12s，`total_deadline_s=2`。结果 `elapsed=2.01s`、`ok=False`、`reason_code=TIMEOUT_TOTAL`、`truncated=True` → **deadline 在流式分块之间生效**（`fetch.py:990-1006`）。另 `pin_url` 复核：`request_url` 主机部分确为 IP 字面量（`http://104.20.23.154:8080/…`、`https://…/x` + `sni=example.com`），TOCTOU 窗口在实现层被物理消除（`fetch.py:230-243`、`246-267`）。

### 4.4 **找到 1 个真实缺陷（P1）：`pin_dns=False` 时首个跳完全不校验**

`fetch.py:849`：`first_pin = self._pin(url)`；`fetch.py:793`：`return pin_url(url) if self.pin_dns else None`。
即 `pin_dns=False` 时 `first_pin=None`，而唯一一次 `assert_safe_url(current)` 在 `fetch.py:897` 的 `if attempt > 1:` 分支里。
**实测**：`fetch.HttpClient(pin_dns=False).get("http://127.0.0.1:1/")` → `error_type=CONNECT`（**真的发起了连接**），而不是 `SSRF_BLOCKED`。
这直接推翻 `fetch.py:891-892` 的注释承诺「未开启钉扎时仍保留逐跳 `assert_safe_url`，安全标准不因开关而降级」——**第 1 跳降级了**。
缓解：默认 `pin_dns=True`，仓库内**无任何调用点**把它置 False（已全仓 grep），故当前不可利用；但这是一个「以为有兜底、其实没有」的开关，属必须修的口子。

### 4.5 未攻破的部分及原因

- **DNS 重绑定窗口**：`pin_url` 只用 `assert_safe_url` 返回的那一份 `DNSResult`，不再二次解析；`_PinnedTransport` 让 httpcore 直连 IP。攻不破。
- **证书降级**：`PinnedTarget.sni` 同时作为 SNI 与证书主机名校验依据（`_PinnedTransport.__init__` → `httpx.HTTPTransport`），「连 IP」不等于「放弃校验」。攻不破。
- **凭据脱敏**：`guards.redact` / `redact_url` 实测把 `api_key=SECRET123`、`token=abc123def`、`user:p@` 都抹成 `***` 且保留参数名。`probe_service.py:148-155` 是整条记录递归 `redact_obj()` 再落库。攻不破。
- **JS 渲染子资源**：`guards.js_render_enabled()` 默认 False，`probe_service.py:452-458` 在禁用时直接返回 `JS_RENDER_DISABLED` 且零请求。策略正确（但意味着 js_render 类源仍不可用）。

---

## §5 `ingest_bridge` 正确性与 v0.5 污染风险

| 检查点 | 结论 | 证据 |
|---|---|---|
| **SAVEPOINT 边界** | **正确** | `ingest_bridge.py:541` 每条 `with session.begin_nested()`，异常只 `stats["errors"]+=1` 不炸整批；`ensure_legacy_triple` 在循环外、只跑一次 |
| **FTS 同步时机** | **正确** | `:565-572` 在 `with session_scope()` 提交**之后**才 `fts_sync`；库内实测 `articles_fts` 收录 `article_id>2571` = **167/167**。注：若单次 `fts_sync` 抛错，`try` 包在整循环外，**剩余条目会全部漏收**（P2） |
| **无发布日期** | **正确** | `published_at=item.published_at` 直传，无兜底（`ingest_bridge.py:443`）；库内 `article_id>2571 AND published_at IS NULL` = 0，`time_state='UNKNOWN_DATE'` 由下游判定。测试 `test_missing_published_at_stays_null` 断言到位 |
| **同内容不同 URL** | **正确** | 内容指纹不同→新 Article；`material_key` 相同→追加 `reprint` 边（库内确有 1 条：`material_links.id=111`，`article_id=2612`，`is_primary_material=0`） |
| **跨源同 URL** | **正确但丢信息** | 不新建 Article、不写第二条边（见 §3.1）；第二个来源的归属被丢弃 |
| **`legacy_ep_id` 自动建行污染 publisher** | **已污染，P1** | 库内 `publisher` 新增 **5 行** `source='v0.6.1/ingest_bridge'`、`publisher_status='AUTO_REGISTRY'`：Microsoft Research、Federal Reserve Board、Carbon Brief、MHRA、Our World in Data。`channel` 新增 8 行、`endpoint` 新增 7 行 `status='AUTO_REGISTRY'`——**这三个取值都是 v0.5 枚举里不存在的新值**，会直接出现在前端「来源/频道/端点」列表里 |
| **是否影响 v0.5 独立性统计** | **是** | `AUTO_REGISTRY` publisher 会计入 v0.5 publisher 计数（1176 含这 5 行）。`_resolve_publisher` 复用已有行时**只加自己造的行**的 `n_channels/n_endpoints`（`ingest_bridge.py:195`、`:234`），不篡改真实机构行——这一点做对了；但**名字/域名判定失败时会新建一行**，于是：`Federal Reserve`（`P5f5846e5fa`，`publisher_status=VERIFIED_ACTIVE`）之外多出 `Federal Reserve Board`（`rgphmfpcife7quxu`），**同一机构两行**。根因：v0.5 的 `publisher.domain` 列里存的是**领域分类中文串**（该行为 `经济、金融与资本市场`），`Publisher.domain == domain` 永远匹配不上（`ingest_bridge.py:126`） |
| **最严重：平台域名当机构身份（P0 级语义）** | **两源被并成一家** | `src_ynmnhfs2ss2qfyo3`(MHRA) 与 `src_zk6mtbgkivwdxi24`(CMA) 的 endpoint 都在 `www.gov.uk` → `_resolve_publisher` 因「同域名只命中 1 行」直接复用（`ingest_bridge.py:126-130`）→ **两条源共用一个 `pub_id=rgpy5ymwkdmfkypv`「MHRA」**，80 条材料的 publisher 全记成 MHRA，其中 40 条其实来自竞争与市场管理局。v0.5 按 publisher 计独立信源时会**少算一家** |
| **`registry_sources` 三件套自相矛盾（P1）** | **不一致** | `src_bz6jjorth5qgnumq` 记 `legacy_pub_id=rgphmfpcife7quxu`、`legacy_ch_id=rgcqrgfhkdrpru33`、`legacy_ep_id=Ee744283f7d`；但 `endpoint.Ee744283f7d.ch_id=Cb5bded0ec9`（其 pub 为 `P5f5846e5fa`）。即 **ep 与 ch 不属于同一条链**，`rgp/rgc` 两条自动行成为 0 文章的孤儿。成因：`ensure_legacy_triple:251` 的早返回分支只在 `legacy_ep_id` 命中时直接 return，不校验 `legacy_ch_id/legacy_pub_id` 是否同链；且 `registry_runner.py:149` 对「有 `legacy_ep_id` 且有运行时订阅」的源转发给 `collector_runner.run_one()`，后者按 v0.5 端点链解析 pub/ch，与登记表里的自动行不同源 |
| **FILTERED 仍计入「新材料」** | **口径瑕疵（P2）** | 167 条中 `processing_status='FILTERED'` = **24 条**（`ingest_bridge.py:463` 只改状态不改计数）；文档未说明「167」里含 24 条被初筛拒收的条目 |

---

## §6 文档/代码一致性抽查（10 条，含逐行核对）

| # | 文档声称 | 实测 | 判定 |
|---|---|---|---|
| 1 | `04`：「SDMX 适配器声明 `uses_html_extractor = False`」→ `sdmx.py:874` | `sdmx.py:874` 正是该行 | **准确** |
| 2 | `04`：「HTML 适配器遇 SDMX 字节拒绝，原因码 `SDMX_REQUIRES_ADAPTER`」→ `html.py:48` | `html.py:48` = `SDMX_GUARD_REASON = "SDMX_REQUIRES_ADAPTER"` | **准确** |
| 3 | `04`：「`looks_like_sdmx()` 先排除 `<!doctype html`/`<html`」→ `sdmx.py:238-240` | 完全对应 | **准确** |
| 4 | `04`：「`json_generic` cursor 分页 `:714-756`」 | 该区间即 offset/cursor 分支到 `cursor = next_cursor` | **准确** |
| 5 | `04`：「changelog 测试用合成页 `test_v06_1_adapters.py:347-360`」 | `CHANGELOG_V1/V2` 正在此区间 | **准确**（且文档**主动承认**未跑真实 changelog 页，诚实） |
| 6 | `04`：「语料缺失时 `pytest.skip` 而不是假装通过」→ `test_v06_1_adapters.py:34-38` | `sample()` 内 `pytest.skip("缺少存档样本…")` | **准确** |
| 7 | `05`：「流式 32 KiB 分块、512 KiB 截断」→ `fetch.py:812-840` | `get_text_probe()` 完全对应 | **准确** |
| 8 | `05`：「PDF 单流 8 MiB、累计 64 MiB」→ `pdf.py:165-183` | `MAX_STREAM_BYTES=8MiB`、`MAX_TOTAL_BYTES=64MiB` 就位 | **准确** |
| 9 | `05`：「`redact_url()` 查询串只抹值保留参数名」→ `guards.py:342-354` | 实现一致；实测输出 `?api_key=***&b=2` | **准确** |
| 10 | `05`：「drip 夹具每 0.15s 一字、30 字节封顶」→ `test_v06_1_security.py:109-123` | 逐字对应 | **准确** |

抽查的 20 处 `file:line`（含 `probe_service.py:148-205`、`guards.py:79-90`、`fetch.py:210-244/246-269`、`service.py:277-283`、`import_service.py:945-988`、`main.py:56-72`）**行号全部指对，内容全部相符**。文档 04/05 的工程可核查性是本交付最强的部分。

**「文档写了但代码没有 / 不一致」的 4 处**：①`06:9` 的「服务端默认值已修」实际未改（§1.2 #7）；②`06` §2 称 Tier1「已通过端到端验证」而 IETF 当轮失败（#8）；③`08:19` 与 `03:19` 的「62」无对应口径（#2）；④`07:123` 的 18 次/12h 与其引用记录 6 次/2.67h 冲突（#4）。另有 **1 处引用了不存在的文档**：`04:...`/`08` §D 开头写「已在 05 文档展开」——审计开始时 `05_SECURITY_AND_QUALITY_GATES.md` 确实不存在，20:55 才落盘（现已存在，属时序问题，但 20:50 快照下该引用悬空）。

---

## §7 测试可信度

- **真实数字**：`cd backend && PYTHONPATH=. pytest tests -q` → **355 passed, 133 warnings in 119.97s**（与 `07:22` 一致）。研究侧 `research/v0.6/source_engineering` → **46 passed / 4 failed**（4 个 `ModuleNotFoundError`，疑为该测试目录自身的可选依赖约定），**与 `07:22` 的「50 passed」不符**。
- **规模**：`test_v06_1_security.py` 23 例、`test_v06_1_ingest.py` 9 例、`test_v06_1_adapters.py` 23 例，命名普遍是行为断言而非「函数存在」。

**3 个抽查（含 1 个反面）**：

| 测试 | 内容 | 评价 |
|---|---|---|
| `test_resolve_pinning_never_connects_to_unvalidated_ip`（`security:276-293`） | 断言 `pinned_ip==127.0.0.1`、`dns.calls_for(...)==1`、**攻击者地址 `b.hits()` 前后不变**、`Host` 头保留域名 | **强**。真钉扎、真反事实（第二次解析确实是攻击者地址） |
| `test_all_adapters_declare_degradation_and_runtime_availability`（`adapters:519-523`） | 只断言 `"degradation_path" in desc` 且非 None | **弱/仅声明**。不校验退化路径指向的目标是否可解析——那由 `test_map_wires_new_adapters_with_degradation_paths`（`adapters:484-505`，断言 `degradation_target` 链路与表长 16==16）补上，故整体尚可 |
| `test_total_deadline_default_is_thirty_seconds`（`security:376-379`） | 断言 `guards.total_deadline_s()==30.0` | **仅断言常量**。真正行为由 `test_total_deadline_stops_slow_drip` 承担；此例属冗余 |

**可信度隐患 1 处**：`security` 与 `probe_health` 的全部联调用例都把 `fetch.assert_safe_url` 换成桩（`security:245-247`、`probe_health:53-62`）。桩内部确实仍走 `fetch_mod.is_public_ip()`（`security:224`），且 `probe_health:174-186` 用**真实实现**断言 `169.254.169.254`/`10.1.2.3` 被拒——所以规则本身有覆盖；但**桩一旦写错就会同时让 20+ 个用例假绿**，建议补一组「真实 `assert_safe_url` 的纯函数矩阵测试」（即我 §4.1 那 29 例），成本极低。

---

## §8 问题清单

### P0（阻断「独立性/机构身份」结论，必须修后才可用 229 这个数）

| ID | 问题 | 位置 | 修复建议 | 复现 |
|---|---|---|---|---|
| P0-1 | **平台域名被当作机构主键**：`organization_id_for` 用 `registrable_domain` 唯一化机构，`PLATFORM_DOMAINS`（已定义）未参与。实测 21 个 org 以平台域为键，隐藏 12 个真实机构（`org_hlvqajdahaog6jmo`=github.com 含 8 家：Alibaba/Baidu/DeepSeek/GitHub/MCP/PyTorch- Meta/MITRE/Ecma） | `se_v06/registry.py:186-188`；`fuse.py:61-68`（已定义未使用） | org 键改为 `(publisher_name_normalized, non_platform_domain)`；平台域时强制回退到名称；重跑 `fuse.py` → `merged_registry*` → `apply_stage_c.py` | `python research/v0.6.1/_audit/orgcollapse.py` |
| P0-2 | **同一 publisher 被拆到多个 org**（反向失真）：11 例，最多 3 个 org（Publications Office of the EU） | 同 `organization_id_for` 的 `dom or name` 二选一回退 | 与 P0-1 一并修：有域名/无域名两条同主体记录必须收敛到同一 org；修后 `primary_only_organization_count` 需重新公布 | SQL：`select publisher_name,count(distinct organization_id) from registry_sources group by 1 having 2<=count(distinct organization_id)` |
| P0-3 | **ingest 层把 CMA 与 MHRA 并成同一 publisher**：两条源共用 `pub_id=rgpy5ymwkdmfkypv`（名为 MHRA），80 条材料的 publisher 全记 MHRA | `ingest_bridge.py:126-130`（`Publisher.domain == domain → 单命中即复用`） | 复用条件加「机构名相似度」门槛；`gov.uk`/`github.com` 等平台域禁止作为复用键；已污染的 80 条 `articles.pub_id` 需回填 | `select json_extract(source_metadata,'$.registry_source_id'),count(distinct pub_id) from articles where article_id>2571 group by 1` |

### P1

| ID | 问题 | 位置 | 修复建议 |
|---|---|---|---|
| P1-1 | `pin_dns=False` 时**第 1 跳不做 SSRF 校验**，与代码注释承诺相反 | `fetch.py:849`、`:793`、`:897`（注释在 `:891-892`） | 在 `:849` 后无条件 `assert_safe_url(url)`；或删除 `pin_dns` 开关 |
| P1-2 | `registry_sources` legacy 三件套自相矛盾（ep 与 ch 不同链），产生 0 文章孤儿 publisher/channel | `ingest_bridge.py:251-257`（早返回不校验同链）；`registry_runner.py:149`（有订阅即转发 `collector_runner`） | 早返回前校验 `ep.ch_id == legacy_ch_id and ep.pub_id == legacy_pub_id`，不一致则重建；转发前用 `snap["legacy_ep_id"]` 回填 pub/ch |
| P1-3 | `AUTO_REGISTRY` 这一**新状态值**被写进 v0.5 的 `publisher/channel/endpoint.status`（5/8/7 行），前端来源列表将出现无内容的来源 | `ingest_bridge.py:195`、`:234`、`:33-34` | 前端与 API 显式过滤该状态；或改为 `publisher_status='UNVERIFIED'` + 单独 `source='v0.6.1/ingest_bridge'` 标记 |
| P1-4 | 文档 8 处数字与原始记录不符（§1.2 全部） | 见 §1.2 | 逐条按复算值改写；`03` §6 的 45 拆分、`06` §6 的 25→15、`07` 的 18/12h 与 167 为优先 |
| P1-5 | `06:9` 称「已修服务端默认值 1」，实际 `server_default` 仍为 `"1"` | `models.py:156` | 加迁移把默认改为 0；或在 `RegistrySource.__init__` 强制 `enabled=False` |

### P2

| ID | 问题 | 位置 |
|---|---|---|
| P2-1 | 跨源同材料时第二来源归属被静默丢弃，「转载/多源共引」不可查 | `ingest_bridge.py:343-356` |
| P2-2 | `material_links` 的「0 多源引用」被当成独立性证据（结构性恒真） | `07` §6 C1、`stage_g_extra_checks.json` |
| P2-3 | `fts_sync` 失败会中断同批剩余条目（`try` 在循环外） | `ingest_bridge.py:565-572` |
| P2-4 | 24/167 条 `FILTERED` 仍计入「新材料」 | `ingest_bridge.py:463` |
| P2-5 | `independence_summary` 的 base 查询**未过滤 `soft_deleted`**（`independence_key_crowding` 过滤了），口径不一致 | `service.py:714-720` vs `:812` |
| P2-6 | `Endpoint.kind = full_kind[:10]` 截断，`manual_only`(11) 被截成 `manual_onl` | `ingest_bridge.py:210` |
| P2-7 | 8 条 primary 源的端点是书目索引/仓储（arXiv×4、Zenodo、OSF、PubChem），`index_as_publisher_suspects` 已标记但文档未提这 8 条 | `service.py:764-797`；文档 02/08 |
| P2-8 | CSRF 中间件仅在 `Origin` **存在**且不在白名单时拒绝；缺 `Origin` 的跨站写请求放行 | `main.py:66-72` |
| P2-9 | 研究侧测试 4 例 failed，文档写 50 passed | `07:22` |

---

## §9 交付方必须修复的最小集合

1. **P0-1 + P0-2**：改 `organization_id_for`（平台域不作机构键 + 消除 `dom or name` 分家），重跑融合与 `apply_stage_c`，**重新公布** `primary_only_organization_count`（当前 229，修后预计 ≈241 且需再减 11 例重复 publisher 的合并影响）。在此之前，`07` §0/§6 与任何对外材料**不得再引用 229**。
2. **P0-3**：`ingest_bridge._resolve_publisher` 禁止用平台域名（`gov.uk`/`github.com`/`ec.europa.eu`…）做复用键；回填 CMA 的 40 条 `articles.pub_id`。
3. **P1-1**：`fetch.get()` 第 1 跳无条件 `assert_safe_url`（5 行改动，含一个回归测试）。
4. **P1-2**：`ensure_legacy_triple` 早返回前校验三件套同链；修 `Ee744283f7d / Cb5bded0ec9 / rgcqrgfhkdrpru33` 这条不一致记录，并清掉 0 文章的 `rgphmfpcife7quxu`。
5. **P1-3**：前端/API 过滤 `AUTO_REGISTRY` 状态，避免 v0.5 来源列表出现空壳来源。
6. **P1-4**：按 §1.2 逐条修正 8 处数字（尤其 `03` §6 的 19→25、`06` 的 25→15、`07` 的 18/12h→6/2.67h、`07` 的 167→162 本轮增量、`07` 的 50→46+4）。
7. **P1-5**：`registry_sources.enabled` 服务端默认改 0，或删掉 `06:9` 的「已修默认值」表述。

> 未列入最小集合但强烈建议：§7 末尾的「真实 `assert_safe_url` 29 例矩阵测试」，以及 P2-2（撤回把 `material_links` 当独立性证据的表述）。

---

## §10 未审计到的范围（诚实声明边界）

1. **文档 00/04/05 是审计中途落盘的**。我读完并逐行核对的是 20:56 的版本；此后若再改动，本报告的 §1/§6 结论不自动成立。`09_CODEX_AUDIT_HANDOFF.md`（本文）之前**不存在**。
2. **未审计 Stage D 三个新适配器的真实站点行为**：SDMX 只核到「代码声明与守卫存在」；`github_releases` 的 atom 分支文档自述「本机 connect timeout，只有结构级夹具」；`changelog_diff` **没有任何真实站点样本**（`04` 自己承认）。我未额外联网验证（受 8 次请求预算约束，且这些不是「真实数据抽检」的核心风险面）。
3. **未复跑 Stage C 的 251 条实时探测**（那是 364+44 次外部请求）。我复算的是**已落盘记录**内部一致性，不是「这些 200/404/403 是不是真的」——除 §2 的 8 条。
4. **未端到端复跑 Stage G 采集**（会写库）。所有 ingest 结论来自**只读库查询 + 代码阅读 + 产品自带测试**，未在库上做写实验；跨源去重的行为证据部分依赖 `test_v06_1_ingest.py` 的断言（我已读源码确认其断言真实）。
5. **未审计**：`health_service.py`、`review_service.py`、`identity.py`、前端 5 个新页面的实际渲染（只看了 `07` 的 5/5 PASS 记录，未复验）、`adapters/{feed,js_render,manual,pdf,sitemap,api_auth}.py`、迁移脚本 0013、以及 v0.6.0 既有代码的回归面。
6. **未验证 v0.5 前端的真实过滤行为**：P1-3 的「空壳来源会显示在列表里」是从数据层（状态值 + 表行）推断的，我没有启动前端确认渲染结果。
7. **研究侧 4 个 failed 测试**未深究是环境依赖缺失还是测试本身缺陷（`ModuleNotFoundError`，未查明缺哪个包）——若属环境，则「50 passed」的争议降级为表述问题。


---

## §12 修复回执（P1-1 / P1-3 / P1-4 / P1-5，2026-11-29 21:00-21:10）

| 审计项 | 修法 | 证据 |
|---|---|---|
| **P1-1** `pin_dns=False` 时首跳不做 `assert_safe_url` | `fetch.py::get()` 首跳分支改为：钉扎关闭时也调用 `assert_safe_url(url)` | 复跑：`HttpClient(pin_dns=False).get("http://127.0.0.1:1/")` → `SSRF_BLOCKED / BLOCKED / attempts=0`（修复前为 `CONNECT`） |
| **P1-3** 自动骨架行污染 v0.5 列表 | `api/sources.py` 的 publishers / channels / endpoints 三个列表新增 `include_auto`（默认 False），过滤 `Publisher.source='v0.6.1/ingest_bridge'`、`Channel/Endpoint.status='AUTO_REGISTRY'` | 实测默认 total 1171 / 2832 / 2985；`include_auto=true` 为 1176 / 2841 / 2993（差 5/9/8 行） |
| **P1-4** 8 处数字与记录不符 | 逐条按记录文件改正（见下表） | — |
| **P1-5** `enabled` 服务端默认 1 | `registry/models.py` 改 `server_default="0"`，并在注释里写明"启用只能由 enable_batch.py 显式完成" | 模型改动 + 导入显式 `enabled=False` 双保险；存量库已 `--reset` 归零 |

**P1-4 的 8 处逐条**：

| # | 文档位置 | 原值 | 改后 | 依据 |
|---|---|---|---|---|
| 1 | `03` §6 | 45 核心里 L4 通过 19（42%） | **25（56%）** | `stage_c_final.json`（core45 中 `sample_parsed=true` 计 25） |
| 2 | `03` §0 | 62 条 `json_api→html` | **76 条**（首轮 62） | `stage_c_final.json` 按 `endpoint_kind_declared=='json_api' and observed_format=='html'` 计 76 |
| 3 | `06`/`08` | 需配置 25 | **15** | `records/admission_summary.json` |
| 4 | `07` §6 C3 | 连续失败 18 次 / 退避 12h | **6 次 / 2.67h** | `records/stage_g_extra_checks.json` |
| 5 | `07` §0 | 研究工具 50 passed（未复跑） | **50 passed（复跑确认）** | `pytest tests -q`（研究工具） |
| 6 | `07` §1 步骤 4 | 当轮新增 167 | **当轮 162、累计 167** | `e2e_run_round4.json`（`articles_before=2576`） |
| 7 | `06` §0 | 声称已修 `enabled` 默认 | 修法补全为"模型默认 0 + 导入显式 False" | `models.py:156` |
| 8 | `06` §2 | Tier1"已通过端到端验证" | 改为"9 个当轮成功、1 个（IETF）补映射后成功" | `e2e_run_round4.json` + `ietf_after_mapping.json` |

**P0-1 / P0-3 的修复回执见 §11。**

---

## §11 修复回执（P0-1 + P0-3，2026-11-29 21:05-21:15）

> 位置说明：按交付要求本节**追加在文件末尾**。编号 11 对应「P0 回执」位（§10 之后、与上面 §12 的 P1 回执并列），`§12` 末尾那句「P0-1 / P0-3 的修复回执见 §11」指的就是本节。

### 11.1 改了哪些代码（file:line）

| 文件 | 位置 | 改动 |
|---|---|---|
| `research/v0.6/source_engineering/src/se_v06/registry.py` | 新 `PLATFORM_DOMAINS` / `_host_key` / `is_platform_domain` / `LEGAL_FORM_SUFFIXES` / `organization_slug` / `organization_id_for` | **平台域集合的唯一真源**搬到这里（44 项）；`organization_id_for()` 重写：域名非平台域 → 域名键；否则 → `organization_slug(legal_name)` |
| `research/v0.6.1/fusion/fuse.py` | `:59-64` | 删掉本地 32 项列表，改为 `PLATFORM_DOMAINS = R.PLATFORM_DOMAINS`（**一份**，不再两处维护）；`:685`/`:841` 两处匹配启发式自动跟随 |
| `backend/app/registry/ingest_bridge.py` | 新 `PLATFORM_DOMAINS` / `is_platform_host` / `name_key` / `names_match` / `publisher_skeleton_id` / `create_publisher_row`；`_resolve_publisher` 重写（`:112-230`）；`_resolve_channel` 只加结论注释 | 复用条件从「同域名单命中」改为「**非平台域 × 机构名相似**」双条件；平台域禁止作为复用键；新建行 `publisher.domain` 不再写平台域（它是复用键输入） |
| `backend/app/registry/service.py` | 未改动 | `independence_summary()` 是唯一口径出口，本次只**复算**不改口径 |
| `research/v0.6.1/fixes/fix_org_identity.py`（新） | — | P0-1 数据修正（幂等、`--dry-run/--apply`、写 `records/independence_after_fix.json`） |
| `research/v0.6.1/fixes/fix_cma_mhra_publisher.py`（新） | — | P0-3 材料归属回填（幂等） |
| `backend/tests/test_v06_1_ingest_identity.py`（新） | 6 例 | 同域不同机构 / 幂等复用 / 平台域不复用 / 规则可测 / 两侧集合一致 |

**规则写死如下（可复算，不是"看情况"）**：

1. **平台域判定**：先去掉 `www.` / `m.`，取 registrable domain，**精确命中** `PLATFORM_DOMAINS` 才算平台域。`www.gov.uk`→`gov.uk` ✓；`raw.githubusercontent.com`→`github.com` ✓；`customs.gov.cn`、`ons.gov.uk` ✗（单一机构门户，当平台会把一家机构拆成多家）。**不做后缀包含匹配**。
2. **机构 slug**（`organization_slug`）：NFKC + 小写 → 非 `[0-9a-z一-龥]` 折成 `-`（即去标点、折叠空白）→ 丢结尾通用法律形式（`inc/ltd/gmbh/co/corp/llc/plc/ag/sa/sas/bv/nv/pty/ab/as/kg/se/sl/sro/...`）→ 去 `-` 拼接。slug 里**没有 `.`**，所以与域名键永不撞号。
3. **机构名相似**（`names_match`）：归一化后 ①完全相等；②一方包含另一方且较短方 ≥ 8 字符（`World Bank` ⊂ `The World Bank Group` ✓；`MHRA`(4) 不靠包含硬吞）；③`difflib` ratio ≥ 0.88。

### 11.2 P0-1 before/after（`GET /api/v1/registry/independence/summary` 实测，不是推算）

```
independence 390/275/242  ← naive来源 / 机构数 / 仅 primary 机构数
```

| 指标 | before（错误口径） | after | 变化 |
|---|---|---|---|
| `naive_source_count` | 390 | 390 | 0 |
| `publisher_count` | 309 | 309 | 0 |
| `organization_count` | 261 | **275** | +14 |
| `group_count`（`source_group_id`） | 343 | 343 | 0（**未动**） |
| `primary_only_organization_count` | **229** | **242** | **+13** |
| `inflation_ratio`（390/primary 机构） | 1.70 | **1.61** | −0.09 |
| `naive_inflation_ratio`（390/机构） | 1.49 | **1.42** | −0.07 |
| distinct `independence_key` | 274 | **287** | +13 |
| `index_as_publisher_suspect_count` | 13 | 13 | 0（与本次无关） |
| `crowded_independence_key_count` | 12 | 11 | −1 |

落库动作：`26` 个「平台域 org」→ 按名 slug 新建/复用 `40` 个 org，移动 `70` 条 `registry_sources`；旧 org 全部 0 源后**软删保留追溯**（`soft_deleted=1`，`notes` 记 `rekeyed_from=`）。第二次跑 `--apply` 改动 `0` 行（幂等已验证）。

**+13 的构成（逐 org 可查，见 `independence_after_fix.json` 的 `orgs[]` / `moved_sources[]`）**：

| 旧 org（平台域） | 被并入的不同机构 | primary 机构增量 |
|---|---|---|
| `org_hlvqajdahaog6jmo`（github.com，11 源 9 publisher） | Alibaba Cloud、Baidu、DeepSeek、Ecma TC39、GitHub、Hugging Face、MCP、PyTorch/Meta、MITRE | **+7** |
| `org_w24644atxsdii7db`（ec.europa.eu） | DG COMP、European Commission、Eurostat | +2 |
| `org_7ybbttwtu22bvp4u`（www.gov.uk） | CMA、MHRA、GOV.UK GDS | +2 |
| `org_axilk7cqrmo7ti65`（worldbank.org） | World Bank、The World Bank Group | +1 |
| `org_cfp4bfuaermwvzm4`（un.org） | UN News、UN DESA、UNSD | +1 |
| `org_b3qvw2cvay5ajs5p`（github.io） | 大都会博物馆、Rust Project | +1 |
| 其余 20 个（arxiv/zenodo/nasa/who.int/gov.cn…） | 单 publisher | 0 |
| 合并项：CNCF 两个 github.com org 收敛为 1 | — | −1 |
| **合计** | | **+13** |

**为什么 229 是错的**：`organization_id_for()` 的机构键就是 `registrable_domain`，而 `github.com` / `www.gov.uk` / `ec.europa.eu` 是多租户主机。一个 org 里装 9 个互不隶属的 publisher ⇒ 独立机构被**低估**；同一 publisher 的有/无 homepage 两条记录又因 `dom or name` 二选一回退落到不同 org ⇒ 被**高估**。两个方向同时失真，所以 229 既不是上界也不是下界，不可用。

### 11.3 P0-3 回执

**代码**（`ingest_bridge.py::_resolve_publisher`）：复用顺序改为 ①`legacy_pub_id` 直用 → ②**域名（非平台域）命中 且 名字相似**的唯一行 → ③归一化机构名相等的唯一行 → ④新建（`source="v0.6.1/ingest_bridge"` 不变）。因此 `www.gov.uk` 上的 CMA 与 MHRA 不再互相复用。`_resolve_channel` 复核结论：它的复用条件都以 `pub_id` 为前缀，**不需要**域闸门（注释已写明）。

**数据回填**（`fix_cma_mhra_publisher.py --apply`，判据 `source_metadata.registry_source_id='src_zk6mtbgkivwdxi24'`）：

```
before : src_zk6mtbgkivwdxi24(CMA) → pub rgpy5ymwkdmfkypv(MHRA) 40 条
         src_ynmnhfs2ss2qfyo3(MHRA) → pub rgpy5ymwkdmfkypv(MHRA) 40 条
after  : src_zk6mtbgkivwdxi24(CMA) → pub rgpnjbxlnmfv6vdj(CMA)  40 条
         src_ynmnhfs2ss2qfyo3(MHRA) → pub rgpy5ymwkdmfkypv(MHRA) 40 条
cma_articles_under_wrong_pub: 40 → 0    新 publisher 下来自其它源的材料: 0
MHRA n_channels/n_endpoints: 2/2 → 1/1   publisher 行总数 1176 → 1177
channel rgck54bfbgufrk3q + endpoint rgevgisn7uwnfbi5 一并改挂到 CMA（pub_name 同步）
registry_sources: CMA 行 legacy_pub_id 改 rgpnjbxlnmfv6vdj（下次采集走早返回分支）
```

第二次跑 `moved_articles=0`、不建行、不改计数（幂等已验证）。注：`pub_id` 由 `publisher_skeleton_id()` 确定性派生 ⇒ 修好代码后再采一次会得到**同一个** `rgpnjbxlnmfv6vdj`。

**测试**：`cd backend && PYTHONPATH=. pytest tests -q` → **361 passed, 133 warnings in 119.17s**（基线 355 + 新增 6，**0 失败**）；研究侧 `research/v0.6/source_engineering` → **50 passed**（4 个旧 `ModuleNotFoundError` 本轮已不再复现）。

### 11.4 我判断**现在不该改**的部分（附理由）

1. **§12 提到的 `published` 计数会漂移**：`publisher` 行数 1176 → **1177**（CMA 新增 1 行），默认（过滤自动行）仍是 **1171**。§12 的「1176」请按 1177 读，本节点到为止。
2. **`backend/app/registry/identity.py:177` 的同款 `organization_id_for` 未改**。它是 `se_v06.registry` 的逐字镜像，但**全仓无调用点**（导入路径直接采用登记表里的 org id），且不在本次授权改动文件清单内。改动会牵动 `test_v06_registry.py` 的 REF 对拍。建议下一轮同步 + 补 parity 断言（我的新测试 `test_platform_domains_match_research_side` 已经先锁住「两侧平台域集合＋slug 规则必须相等」）。
3. **P0-2（`dom or name` 反向拆分）未修，仍有 8 个 publisher 跨多个 org**：Publications Office of the EU（3）、Wikimedia Foundation、The National Archives (UK)、Stack Overflow、Library of Congress、DeepSeek、Baidu、Alibaba Cloud（各 2）。它们的两侧都是**机构自有真实域名**（`op.europa.eu` vs `cordis.europa.eu`、`loc.gov` vs `api.congress.gov`），收敛需要逐例确认"是不是同一法人"——猜错等于把两家机构合并且无法自动回滚，故本轮**不动**。
4. **242 是上界，不是"精确真值"**：其中 2 例仍可能是同一机构的名字变体（`worldbank.org` 的 World Bank / The World Bank Group、`un.org` 的 UN News / UN DESA / UNSD，共 +2）。若认定它们应合并，读数为 **240**。我没有擅自裁剪审计给定的平台集合（裁剪会同时改变 `fuse.py` 的匹配启发式，超出本轮授权），而是把逐 org 明细全部落在 `independence_after_fix.json` 里供裁决。
5. **`source_group_id` 70 行一字未改**：group id 是 `grp_<b32>`，不编码旧 org，无法判定"这一组原本属于哪个 org"；硬改要连带重建 `source_groups`/`source_group_members`，判错即把两条独立材料流并成一组（直接改错事件级独立数）。明细在 `independence_after_fix.json` 的 `source_group_id_unchanged[]`，交人工复核。
6. **没有重跑 `fuse.py` → `merged_registry*.json` → `apply_stage_c.py`**：那会把 251 条上游记录整体重新导入生产库，风险远大于收益。改用幂等数据脚本按同一规则就地重算，并用代码侧复算证明等价（`organization_id_for('DeepSeek','https://github.com/deepseek-ai/')` 实测返回 `org_n55mdar5vaos4uwr`，与脚本写入的新键**完全相同**）。
7. **`05_SECURITY_AND_QUALITY_GATES.md` 仍有旧数字**（`390 / 261 / 229 / 1.7`，`:315` 与 `:422`），以及 `09` 正文 §3.2/§8/§9 的 229 属**审计原文**（历史记录，不应改写）。05 不在本轮授权编辑范围，请其所有者按 390/**275**/**242**/**1.61** 同步；对外材料请一律引用 242（或注明 240 的保守读法）。


---

## §13 修复回执（P1-2 legacy 三件套不同链 + 孤儿骨架行）

| 项 | 事实 | 修法 | 复核 |
|---|---|---|---|
| 三件套不同链 | `src_bz6jjorth5qgnumq`（美联储 press_all）的 `legacy_pub_id/legacy_ch_id` 指向 ingestion 自动建的行，而 `legacy_ep_id` 实际挂在 v0.5 既有 publisher `P5f5846e5fa` 上 | `ingest_bridge.ensure_legacy_triple()` 的"已存在即返回"分支改为**以 endpoint 为真源就地纠正** legacy 两列（加 INFO 日志）；`research/v0.6.1/fixes/fix_legacy_chain.py` 做存量修复（幂等，dry-run/apply） | 修复后 `broken chains: 0`（10 行全部同链）；该源仍复用 v0.5 的 Federal Reserve publisher，20 条材料归属不变 |
| 孤儿骨架行 | 上述缺陷留下 `rgphmfpcife7quxu`（Federal Reserve Board，0 篇材料）+ 空 channel `rgcqrgfhkdrpru33` | `research/v0.6.1/fixes/fix_orphan_rows.py`：仅当 0 endpoint / 0 article / 无 registry 引用时删除 | 删除 1 publisher + 1 channel；剩余 5 个自动 publisher **全部有真实材料**（10/12/40/10/40 篇） |

**最终状态复核（2026-11-29 21:2x，活库 + API 实测）**：

| 指标 | 值 | 出口 |
|---|---|---|
| `health` | `version=0.6.1`，`articles=2758` | `GET /api/v1/health` |
| `independence` | naive **390** / 机构 **275** / primary **242** / 膨胀比 **1.61** | `GET /api/v1/registry/independence/summary` |
| `publishers` | **1171**（v0.5 基线；自动骨架行默认隐藏） | `GET /api/v1/publishers` |
| 后端测试 | **361 passed**（含 P0/P1 修复新增 6 例） | `pytest tests -q` |
| 浏览器验收 | **5/5 PASS** | `experiments/ui_acceptance.py` |

**仍未修（移交下一轮）**：
1. `identity.py:177` 的同款 `organization_id_for` 副本未被修改（全仓无调用点，改动会牵动 REF 对拍）。
2. 仍有 8 个 publisher 跨 org（Publications Office ×3 等），两侧都是机构自有真实域名，收敛需逐例法人口径判断。
3. `source_group_id` 70 行未改（`grp_<b32>` 无法反推旧 org，硬改会错并材料流），已在脚本输出逐行列出待人工复核。
4. **242 是上界**：worldbank / un.org 两例可能是同一机构的名称变体，保守读法 **240**。
