# 独立验收（第二轮）问题修复记录

> 对应报告：`evidence/v0.2.1/acceptance_round2.md`（独立评审子代理，12 项清单 / P0 3 条 / P1 若干）
> 本文件记录**每一条问题的处理结果与验证方式**，不复述评审原文。

---

## P0-1：`docs/v0.2.1/05_EXTRACTION_OPTIMIZATION.md` 不存在（被 5 处引用）

**原因**：该文件原计划由提取专项子任务产出，评审时该子任务尚未写出文档，导致 00/06/09/10/README 引用了空文档。

**处理**：
- 已补齐 `docs/v0.2.1/05_EXTRACTION_OPTIMIZATION.md`，全部数字取自真实证据文件：
  - `evidence/v0.2.1/extraction_failure_analysis.json`（原因分类：RSS 只有摘要 631 · 本身无正文 90 · API 只给摘要 56 · 页面解析失败 46 · PDF 24）
  - `evidence/v0.2.1/extraction_improvement.json`（120 条样本回测：`ok` 0→72，平均正文字符 408→3 740；全库 44.8%→53.4%）
  - `evidence/v0.2.1/extraction_layer_selftest.json`（分层自测）
- 文档里**明确写了"没有达到 70%"**，并解释分母结构（41% 的缺失来自 feed 只给摘要，站点侧 JS/付费墙不可绕过），
  同时给出"可访问样本内 72/83=86.7%"这个更严格口径，但**不把它当产品指标**。

**验证**：`Test-Path docs\v0.2.1\05_EXTRACTION_OPTIMIZATION.md` → True；zip 内含该文件。

---

## P0-2：打包缺 `frontend/dist/assets`（解包即白屏）

**原因**：`scripts/package.py` 的 `EXCLUDE_DIRS` 里包含 `"dist"`，把整个前端产物排除了。

**处理**：
- 从排除列表移除 `dist`，保留 `frontend/dist/**`（含 `assets/*.js` 与 `*.css`）；
- 同时修正排除项写法（fnmatch 需要 `**/scheduler.lock` 这类模式），把
  `.env` / `data/runtime/scheduler.lock` / `data/runtime/exports/**` / `data/runtime/backups/**` / `__pycache__` 全部排除。

**验证**（真实解包检查）：
```
zip entries: 206
frontend/dist/assets → 2 个文件（index-DoOgT3A0.js / index-KBmtXfuV.css）
.env → 0（只有 .env.example）
scheduler.lock → 0
data/runtime/exports → 0
__pycache__ → 0
05_EXTRACTION → 1
```

---

## P0-3：测试在 00:00–02:00 必红（`test_home_contract_and_backfill_exclusion`）

**原因**：测试数据用 `now - 2h`，而首页只看"本地自然日"窗口；凌晨 0–2 点时 `now-2h` 落到昨天 → 断言失败。
评审同时指出：当时的修法是"加条件跳过"，属于**掩盖问题**。

**处理（已改成确定性断言，不含任何跳过）**：
- 新增 `_in_today_window(minutes_after_start=5)`：用 `time_model.brief_window(None, "Asia/Shanghai")`
  取"本地今天窗口起点 + 5 分钟"，任何时刻运行都落在当天窗口内且在现在之前/之后 6 小时容差内；
- 所有 `_mk(...)` 用例改为显式 `published_at=_in_today_window(n)`；
- 删掉 `if ws <= pub < we:` 这样的条件跳过，恢复强断言 `assert a_new in ids`。

**验证**：
```
cd backend; python -X utf8 -m pytest tests -q -p no:cacheprovider
36 passed, 6 warnings in 0.81s
```
并在 00:12（凌晨，原来必红的时段）实际跑过，通过。

---

## P1 处理情况

| # | 问题 | 处理 | 验证 |
|---|---|---|---|
| 1 | 版本号仍 0.2.0 | `backend/app/config.py` → `version="0.2.1"`；前端版本从 `/health` 读取，构建后自动显示 0.2.1 | `GET /api/v1/health` → `version: 0.2.1` |
| 2 | 文档数字打架（09 写 54.0/40.5/36.0/69.5/83.3） | 全部重算并统一：领域 **53.5%**、内容类型 **42.0%**、时间 **76.0%**、语言 **99.4%**、层级严格/相邻 **32.5%/71.5%**、首页值得读 **75%–100%** | `evidence/v0.2.1/regression_compare.json`（已重新生成） |
| 3 | `regression_compare.json` 里 v0.2.1 快照复现不出（+6.0 先验旧读数） | 用最终代码（先验 +3.0）重新生成该文件 | 同上；文件内 `v0_2_1` 段即当前库 |
| 4 | `baseline_after.json` 自相矛盾（`articles_has_content_kind=false` 等） | 修 `scripts/baseline_audit.py`：`content_kind_v2` → `content_kind`；`has_time_state_field` 改为真实列检查并附时间状态分布；语言部分改为真实读取 `lang_method/lang_confidence`；分类部分新增 `domain_method` 分布与"内容判定率" | 重新生成 `baseline_after.json`，四项均已正确 |
| 5 | 全库 S 级 = 0，而 doc 03 写 S 1 | 文档改为真实分布（C650/B522/U301/A58/D4/**S0**），并单列一节解释"S=0 是规则版如实结果，不造假 S" | `docs/v0.2.1/03` §2 末段 |
| 6 | `topics/topic_matches = 0` | 不是升级丢数据（`baseline_before.json` 也是 0，v0.2.0 验收时清理了测试数据）。本轮 smoke test 重新创建过主题（匹配 1455 条命中），报告里如实注明 | `evidence/smoke_test_result.json` |
| 7 | 截图未覆盖 evidence（评审存到 %TEMP%） | 本轮已重新截图到 `evidence/v0.2.1/screenshots_after/`（15 张，68–261 KB） | 文件列表 + `docs/v0.2.1/07` §8 清单 |
| 8 | zip 含 .env / scheduler.lock / 个人导出 | 已在打包规则中排除（见 P0-2 验证） | zip 内容检查 |
| 9 | 内容判定对非英语（ja/es/pt/zh）几乎全部回退 inherited | **未修**，已写入 `10_KNOWN_LIMITATIONS.md`（关键词表只有中英文；需要多语词表或 AI） | — |

## 未修复并明确记录

1. **一级领域准确率 53.5% vs 目标 90%** —— 纯规则上限，需语义模型（AI 未接通）。
2. **非英语内容领域判定退化**（`inherited` 为主）。
3. **AI 全部指标未验证**（无密钥）。
4. **Docker 镜像未构建**（本机无 Docker）。

以上四条均在 `docs/v0.2.1/10_KNOWN_LIMITATIONS.md` 中有对应条目与改进路径。
