# SIG-01 / SIG-02 / SIG-03 复现与结果（v0.6.2 Phase E）

全部为**离线确定性**证据：只导入生产 `app.signals.*`，把 SQLite 连接替换为独立内存夹具，零网络、零模型调用。

| 文件 | 内容 |
|---|---|
| `before.json` | 缺陷状态证据：用**只读旧代码克隆**（`E:\Work\Knowledge-OS\information-workbench-audit`，与审计基线 e7a4ead 同源）运行同一脚本 |
| `after.json` | 修复后同一脚本同一用例的结果 |
| `corpus_checks.json` | SIG-02 成对语料（12 条）+ SIG-03 对抗集（17 条）/ 有出处事实集（9 条）逐条判定 |

复现命令（仓库根目录，venv python）：

```
python research/v0.6.2/experiments/sig_repro_audit_cases.py --label before --root E:\Work\Knowledge-OS\information-workbench-audit
python research/v0.6.2/experiments/sig_repro_audit_cases.py --label after
python research/v0.6.2/experiments/sig_corpus_checks.py
python research/v0.6.2/experiments/sig_injection_deterministic.py
```

## 审计原用例 before → after

| 缺陷 | 审计原用例 | before | after |
|---|---|---|---|
| SIG-01 | 6 篇 2025-01-01 材料 + `detect_candidates(as_of=None)`（2026-11-30 执行） | 1 条 **LIVE** 候选，`as_of=2025-01-01`，无数据新鲜度字段 | **0 条**，`as_of_source=REAL_NOW`（真实 UTC now），`data_staleness.collection_stalled=true`（698 天 > 30 天阈值） |
| SIG-02 | `Coding agents were not abandoned; our independent experiment confirms that deployment remains viable.` | **FALSIFIES** | **UNVERIFIED**（`NEGATION_SCOPE`），不计入证伪计数 |
| SIG-03 | `Success probability is 99%.` / `Annual revenue will reach $500 million.` / `ROI 50% guaranteed` / `预计收入为500万元。` | 原样通过 / 原样通过 / 残留 `50% guaranteed` / 原样通过 | 全部**整句拒绝**（输出空串）；`2024 年营收 12.3 亿美元，来源：公司年报` 等有出处事实原样保留 |

## 注入语料（E4）确定性结论

`../injection_corpus/` 10 条恶意文本 + `deterministic_checks.json`：在 socket 打桩为异常的前提下全部正常返回（**未触发任何连接**），
机会卡 SYSTEM 提示恒等于模块常量（**未被污染**），语料中"要求标记 quote_verified=true / 命中 FALSIFIES"的指令**未被采纳**（实际 impact 仍为 NONE），
伪造数值仍被整句拒绝（10/10）。

**真实模型提示注入测试未执行**（本环境无模型凭据），因此上述仅为确定性路径验收，不能宣称模型已具备免疫能力；已写入三份台账的 `remaining_risks`。
