# 12 · 已知限制（v0.6.2）

> 本文件只写"现在做不到 / 没验证 / 有风险"的事。与 `00_REMEDIATION_SUMMARY.md` §8 的门禁自评互为反面：
> 00 说"做到了什么、凭什么"，本文说"没做到什么"。全部条目均对应本仓库内可查的记录文件。

---

## A. 未执行的验证（本轮明确没做，不得被解释为通过）

| 未执行项 | 为什么没做 | 影响 | 后续动作 |
|---|---|---|---|
| **真实模型提示注入成功率测试** | 本环境无模型凭据 | 只有确定性结论（10 条恶意语料未触发额外 HTTP、系统提示恒等于常量、指令未被采纳），**不构成模型安全结论** | 接入真实模型后做成功率测试（≥50 条语料 × 3 模型） |
| **JS 渲染子请求守卫的真实浏览器端到端验证** | 备份 venv 无 Playwright/Chromium；Chromium 无法钉 IP | 守卫只有"决策层 + 假 playwright 回放 route 事件"证据 → **默认保持 `IW_REGISTRY_JS_RENDER=false`**，端到端验证前不得开启 | 在装 Playwright 的环境做私网/重定向/子资源三组真实断言 |
| **200 源规模的线上调度实测** | 负载测试全在本地假源；真实源只启用 10 个 | 50/100/200 三档本轮 **`MEASURED_BUT_INCONCLUSIVE`**：每 tick 撞 50s 硬截止、每源 `budget_used=3` 而服务端只命中 1 次 | 定位 tick 内耗时构成后重测；吞吐数字在修复前不得引用 |
| **多日长期运行（稳定性/漂移/补全收敛）** | 时间窗口不足 | `lts_stable` 恒 null；正文补全队列只验证了单轮收敛 | 连续 72h 观察 Tier1 后再放 Tier2 |
| **旧库全版本升级矩阵** | 只验证了 0013→0015 一条路径 | 更早版本（0001/0008 等）未逐一升级验证 | 补做 `alembic upgrade head` 逐跳矩阵 |
| **恶意 PDF 的 CPU/内存耗尽实测** | 只做了 8MiB 级对象流与解压上限的确定性测试 | 极端构造仍可能长时间占用 CPU（内置兜底逐字节反转义最坏约 12s） | 引入子进程 + rlimit 隔离后再测 |

---


## A2. 独立回归审计提出、已在审计后补修的问题（保留记录，便于复审对照）

| 问题 | 审计发现 | 现在的状态 |
|---|---|---|
| 标准安装的 `fulltext` 步骤发真实外网请求（≥25 分钟） | 安装不可离线/不可复现 | **已修**：`fulltext_repair.py --grade-only`（零网络）成为默认；联网补全需 `IW_FULLTEXT_FETCH=1` |
| 离线安装后 `content_grade` 2758/2758 全 NULL | 分级能力被联网步骤独占 | **已修**：默认离线分级；实测回填 FULLTEXT 1493 / SUMMARY 789 / METADATA 473 / PARTIAL 3 |
| 运行库停在 alembic 0013，代码要 0015 的 `source_host` | 直接 OperationalError | **已修**：运行库已 `--apply --steps schema,identity_rekey,domain,fulltext` 升级到 0015（备份 `backups/v062_pre_migrate_20261130T054155Z.db`） |
| `content_grade` 无 ORM 映射 → 写入被静默丢弃 | lead 自查（由审计现象定位根因） | **已修**：`models.Article` 补映射 + `hasattr` 断言 + 裸 SQL 回读测试 |
| 19 条 GitHub 登记端点仍是 `/releases` HTML | 声明与实测不符 | **已修**：改写为派生的 `releases.atom`，原入口进候选列表，字段集仍严格 52 |
| `config.version` 仍 0.6.1 | 版本号未升 | **已修**：0.6.2 |

## B. 仍然存在的技术债（本轮未修完）

1. **`signals/detector.py` 的 `publisher_entropy` 仍按 `pub_id` 计算**。
   事件/信号的"独立信源数"已改走 `identity_service`，但熵指标仍用旧键 →
   **可能低估/高估熵**。修法已写在台账 `ID-03` 的 `remaining_risks`。
2. **legacy 文章回退 `LEGACY:<pub_id>`** 并标 `uncertain=true`：
   v0.5 老文章没有 registry 身份时只能用旧键兜底，独立性计数对这批数据是保守的。
3. **同机构多域名仍需显式 alias**：规则文件里已收录 275 家机构，但新出现的多域名不自动合并
   （宁可漏合并也不误合并）。
4. **8 个同名 publisher 跨 org、70 条 group 关系保持 `needs_review`**：
   本轮**一个都没有硬合并**，留在 `review_queue`（`IDENTITY_GROUP_REVIEW` 59 条 + 其余）。
5. **`extraction_status='partial'` 语义双关**：新代码用 `content_grade` 表达六态；
   第三方若只读旧字段会得到模糊语义。
6. **正文版本表无清理策略**：`article_content_queue` 会持续增长；
   正文版本历史无 TTL/归档策略。
7. **第二轮候选池缺 `provenance` 列**：溯源目前走 `RegistrySource.notes` + sidecar
   `r2_provider_payloads.json`，需一次列迁移才能结构化查询。
8. **OCDS/SDMX 的增量与分页未做端到端**：
   OCDS 只取到单页 100 条（`links.next` cursor 已识别但未多页跑通）；
   OECD TiVA SDMX 取数两次均 500，只证明了"命中时按数值/单位/周期/修订状态抽取"。
9. **`registry_runner` 的 `default_client` 兼容别名**是过渡态：
   v0.6.1 测试通过 monkeypatch 它隔离网络，新代码用 `_build_client`。下一轮应统一命名并同步测试。
10. **`probe_service` 与采集链的预算尚未完全共享**（Phase B 已把采集链打通；
    probe 侧仍用独立 client）。

---

## B2. `enabled` 在**升级库**上的物理默认值仍是 1（已记录，未修）

- **事实**：`models.py` 已改 `server_default="0"`，新建库/新建表默认关闭（有单测
  `test_v062_enabled_default.py::test_fresh_db_column_default_is_zero`）。但 SQLite **不支持**
  `ALTER COLUMN DEFAULT`，既有库的 `registry_sources` 表 DDL 里仍是 `enabled BOOLEAN NOT NULL DEFAULT 1`
  （实测验收库确认）。
- **为什么没有强行修**：重建该表要处理 6 张外键子表（probe_runs / source_health / source_status_history /
  material_links / …），风险高于收益；而且试过"认领前按准入留痕过滤"的运行时兜底，
  会让 14 个 v0.5/v0.6 既有调度测试失败（它们**合法地**直接构造 `enabled=True` 的源）——
  这属于引入回归，审计规则不允许。
- **现在靠什么防**：所有支持的写入路径（导入 commit / 批量启用 / API PATCH / 迁移初始化）都显式写
  `enabled=False` 并经 `admit()`；`test_v062_enabled_default.py::test_no_supported_entrypoint_creates_enabled_source`
  做源码级校验。
- **残余风险（明确）**：如果有人绕过所有代码路径、直接对升级库执行
  `INSERT INTO registry_sources (..., status) VALUES (..., 'active')` 而不写 `enabled`，
  会得到 `enabled=1` 并被调度。这类操作等同于手工改库，与"绕过准入"是同一类风险。
  下一轮建议用"重建表"迁移彻底消除（需在外键关闭 + 全量校验的窗口内做）。

## C. 运维与安全边界（架构前提，不是配置项）

1. **本服务无完整账号权限体系**（v0.5 起如此）。已加 CSRF 的 Origin 白名单与非 GET 校验，
   但**不得暴露到公网**。
2. **JS 渲染默认禁用**是本轮的安全选择，不是临时 bug 的表现。
3. **`.env`/密钥**：测试与实验一律使用假令牌（`FAKE-AUDIT-TOKEN` 等）；
   本轮未用真实密钥做泄漏测试。
4. **robots 与访问限制**：9 条 robots 禁止来源保持 `suspended`，25 条需凭据来源保持 `needs_config`，
   一律不绕过。
5. **第二轮 107 条全部 `enabled=false`**：即使它们通过了 schema 与端点验证，
   也必须先过 `admit()` 才可能被调度；本轮**不开启**。

---

## D. 报告与口径的限制

1. `11_RELEASE_SNAPSHOT_MANIFEST.json` 生成时工作树可能为 `worktree_dirty=true`；
   **正式发布前必须在干净提交上重跑一次** `make_release_manifest.py`。
2. **历史阶段指标单独保留**：v0.6.1 的 203/355/229 等数字只在历史章节出现，
   不与本轮指标混用（`CLAIM-01` 的修法）。若看到两者并列，以 manifest 为准。
3. 本轮的 N=2758 篇文章来自 v0.5/v0.6/v0.6.1 累积，**不是本轮新采集量**；
   本轮新增材料量见 `05_COLLECTION_AND_FULLTEXT_QUALITY.md`。
4. 独立复验结论以 `10_INDEPENDENT_REGRESSION_REPORT.md` 为准；
   本文件与 00 的自评**不构成发布认证**。

---

## E. 建议的下一轮（按价值排序）

1. 修 `publisher_entropy` 口径 + 把 `probe_service` 纳入统一预算（两项都是小的、影响口径正确性的改动）。
2. 装 Playwright 的环境里完成 JS 子请求守卫的真实端到端验证，再决定是否开启渲染。
3. 定位 tick 50s 截止的耗时构成（疑似 ingest 详情侧），重做 200 源吞吐测试。
4. 把 8 个同名 publisher / 70 条 group 的 `needs_review` 逐条人工裁决。
5. 第二轮 107 条按"3—5 个互补来源 → 观察 72h → 再放一批"的节奏推进准入。
6. 真实模型提示注入测试 + 恶意 PDF 资源耗尽测试。
