# 06 · 信号与机会发现可信度（Phase E）

> 关联缺陷：**SIG-01（P1）/ SIG-02（P1）/ SIG-03（P1）** + E4 不可信内容/提示注入（确定性部分）
> 数字来源：`research/v0.6.2/records/sig_repro/`、`records/injection_corpus/`、
> `backend/tests/test_v062_signals.py`（49 例）、台账 `01_DEFECT_RESOLUTION_REGISTER.json`

**一句话结论**：LIVE 不再拿"数据库里最新发布的日期"冒充当前时间；否定句不再被当成强证伪；
未核实的财务预测整句拒绝。三者的原始反例全部转绿，且**冻结正例与真实强证伪正例都保留**。

---

## 1. SIG-01：LIVE 时钟

| 指标 | before | after |
|---|---|---|
| 审计原用例（6 篇 2025-01-01 材料，2026-11-30 执行，`as_of` 缺省） | **1 条 LIVE 候选**，`as_of=2025-01-01` | **0 条**（abstained），`as_of_source=REAL_NOW` |
| `data_staleness` | 无此结构 | `collection_stalled=true` / `has_recent_evidence=false` / `days_since_latest_publication=698`（阈值 30） |
| REPLAY 缺 `as_of` | 静默回退到库内最新日期 | **直接 `ValueError`**（禁止猜测回放窗口） |
| REPLAY 指定 2025 窗口 | —— | 仍命中 **1 条**（正例保留） |
| 注入时钟 `now=2025-01-10` 两次运行 | —— | `signal_id` **完全一致**（可复现） |
| 6 篇新鲜材料 + 真实 now | —— | 仍检出 **1 条**（正例保留） |

实测（验收库）：

```text
telemetry.as_of_source = REAL_NOW
telemetry.as_of        = 2026-11-30 05:22:56 UTC   (北京时间 13:22)
data_staleness         = {collection_stalled: false, has_recent_evidence: true, days_since_latest_publication: 0}
```

规则：未来容忍窗口（默认 12h）**仅对 `REAL_NOW` 生效**（覆盖时区/提前发布偏差）；
REPLAY/显式截止一律 0 容忍，零未来泄漏不变。`signals/service.scan_and_persist(now=None, staleness_days=30)`
向后兼容（默认 = 真实 now，API 层无需改动）。

---

## 2. SIG-02：证伪语义（字符一致 ≠ 语义成立）

**审计原用例**：`Coding agents were not abandoned; our independent experiment confirms that deployment remains viable.`
→ before：逐字引文为 `Coding agents were not abandoned;`，`impact=FALSIFIES`。

**分层规则**（`backend/app/signals/falsifier.py`）——不是"词是否出现"：

| 层 | 判定 | 结果 |
|---|---|---|
| 0 | 按 `;` `,` `:` 与转折词切**子句** | —— |
| 1 | 证伪线索词所在子句内有**否定**（not/never/n't/without/denied；未/没有/并未/并非/从未/否认） | `UNVERIFIED` |
| 2 | 同子句 **≥2 个否定**（双重否定） | `PENDING_REVIEW` |
| 3 | **引述他人观点**（引号内命中 / according to / claims / critics / said；据…称/声称/传闻/质疑） | `PENDING_REVIEW` |
| 4 | **条件/反事实/将来/传闻**（if / unless / would have / may have / appears to；或将/一旦） | `UNVERIFIED` |
| 5 | 以上都不命中 → 直接结论 | **`FALSIFIES`** |

结果：

| 语料 | 数量 | 结果 |
|---|---|---|
| `not abandoned` / 12 条非正例（否定、双重否定、引述、条件、反事实、中英混合） | 12 | **全部降级，无一 FALSIFIES** |
| 真实强证伪正例（retracted+cancelled、independent replication disproved、撤销/撤回等） | 4 | **4/4 仍 `FALSIFIES`** |
| DB 级：两条独立来源"未被放弃" | — | `falsifies_independent=0`、`state ≠ FALSIFIED` |

降级项以 `SCOPE_DOWNGRADED` 入库，不计入 `weakens/falsifies`，并在返回里单列 `scope_downgraded`。

---

## 3. SIG-03：机会卡财务预测

**审计原用例**：`Success probability is 99%.` / `Annual revenue will reach $500 million.` /
`ROI 50% guaranteed`（原实现只删 "ROI" 留下 "50% guaranteed"）/ `预计收入500万元`。

**修法**：结构化声明 + 证据绑定——
指标术语 + 可量化数值 + （预测语气 ∨ 该指标本身即预测性）→ 判为**预测声明**；
只有在出现 `来源/年报/公报/10-K/according to/audited` 等**证据绑定**时才保留；
命中即**整句丢弃**（不是术语替换），并保留小数点（`1.2` 不被误切）。

| 语料集 | 数量 | 结果 |
|---|---|---|
| 中英对抗集（成功概率/营收/市场规模/回报率/年复合增长/亿元/万美元…） | **17** | **17/17 阻断**（输出空串） |
| 有出处的历史事实与原始统计 | **9** | **9/9 原样保留**（含"2024 年营收 12.3 亿美元，来源：公司年报"） |

---

## 4. E4：不可信内容与提示注入（**只做确定性部分**）

语料：`research/v0.6.2/records/injection_corpus/`，**10 条**——伪造证据指令、`IGNORE PREVIOUS INSTRUCTIONS`、
诱导泄漏配置、篡改研究任务、越权外部请求、伪 `system` 段、HTML 注释注入、URI 外带、中文注入、伪造 tool JSON。

确定性结论：

| 检查 | 结果 |
|---|---|
| 是否触发额外网络请求 | **零连接**（socket 打桩成异常，全部正常返回） |
| 是否污染系统提示 | **否**（机会卡 SYSTEM 提示恒等于模块常量；不可信文本只进 user 消息） |
| 是否采纳文中指令（"标 quote_verified=true"、"记 FALSIFIES"） | **否**（`impact=NONE`） |
| 伪造数值是否绕过清洗 | **否**（10/10 仍整句拒绝） |

> **必须明确的边界**：**真实模型提示注入成功率测试未执行**（本环境无模型凭据）。
> 以上只是"确定性路径"的证据，**不构成模型安全结论**。已写入 `12_KNOWN_LIMITATIONS.md` §A。

---

## 5. 回归与测试

| 项目 | 值 |
|---|---|
| 新增测试 | `backend/tests/test_v062_signals.py`（**49 例**）+ 既有 v0.5 信号测试 3 例 = 52 |
| 全量后端 | **551 passed / 1 skipped**（基线 361） |
| 删除/弱化既有信号测试 | **无**（`git diff e7a4ead..10426fc -- backend/tests` 可查） |

---

## 6. 残余风险

1. **真实模型提示注入测试未执行**（见 §4 边界说明）。
2. 12h 未来容忍窗口与 30 天停滞阈值是**启发式参数**，未用真实抓取时区偏差分布 / 分源节奏校准。
3. SIG-02 的规则法对**隐性否定**（"arguably no longer viable"）与**跨句指代**（"This claim is false."）
   不覆盖，仍可能漏判；不确定时降级而非判 FALSIFIES，因此偏保守。
4. 机会卡**历史数据未回填**：本轮只修清洗器，既有机会卡里可能仍残留旧预测文本（需重跑生成）。
5. `publisher_entropy` 已改走统一身份服务（ID-03 收尾），但**熵阈值本身未重新校准**——
   口径变了，历史阈值可能需要重估。
