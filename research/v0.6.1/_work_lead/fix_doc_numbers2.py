"""按独立审计 §1.2 的 8 处复算差异，逐条改正文档数字（每条都标出自哪个记录文件）。"""
from pathlib import Path

D = Path(r"E:\Work\search\information-workbench\docs\v0.6.1")


def patch(name, pairs):
    p = D / name
    s = p.read_text(encoding="utf-8")
    hits = 0
    for a, b in pairs:
        if a in s:
            s = s.replace(a, b)
            hits += 1
    p.write_text(s, encoding="utf-8", newline="\n")
    print("%-38s patched %d/%d" % (name, hits, len(pairs)))


# ---------- 03 ----------
patch("03_LIVE_SOURCE_VALIDATION.md", [
    ("3. **62 条声明 `json_api` 实测返回 HTML**",
     "3. **76 条声明 `json_api` 实测返回 HTML**（首轮为 62 条，端点修正后再统计为 76 条，口径见 §4.5）"),
    ("| 结果 | 数量 | 说明 |\n|---|---|---|\n| L4 通过（可程序化采集） | **19** |",
     "| 结果 | 数量 | 说明 |\n|---|---|---|\n| L4 通过（可程序化采集） | **25** |"),
    ("**与 Gemini 声称的\"45 个核心\"对比**：真实可以直接开的只有 **19 个**（42%）。",
     "**与 Gemini 声称的\"45 个核心\"对比**：真实可以直接开的只有 **25 个**（56%）。"),
    ("其余 26 个分别需要凭据、适配器或人工",
     "其余 20 个分别需要凭据、适配器或人工（L3 仅获取 9 + 不可用 11）"),
])

# ---------- 06 ----------
patch("06_CORE_SUBSCRIPTION_CATALOG.md", [
    ("**25 个需配置**（缺 key/登录）", "**15 个需配置**（缺 key/登录）"),
    ("| 需配置 | **25** |", "| 需配置 | **15** |"),
    ("**25 个需配置**", "**15 个需配置**"),
    ("需配置 25", "需配置 15"),
    ("## 2. Tier1：首批启用（10 个，已通过端到端验证）",
     "## 2. Tier1：首批启用（10 个，9 个当轮成功、1 个补映射后成功）"),
    ("## 6. 需配置（25 个）与受限（36 个）",
     "## 6. 需配置（15 个）与受限（36 个）"),
    ("| 失败/受限 | 如实列出 | 受限 36 + 不可用 35 + 需配置 25 |",
     "| 失败/受限 | 如实列出 | 受限 36 + 不可用 35 + 需配置 15 |"),
])

# ---------- 08 ----------
patch("08_KNOWN_LIMITATIONS.md", [
    ("| 需配置 `needs_config` | 25 |", "| 需配置 `needs_config` | 15 |"),
    ("| 需配置 | 25 |", "| 需配置 | 15 |"),
    ("25 条需凭据来源保留在 `needs_config`", "15 条需凭据来源保留在 `needs_config`"),
    ("6. **v0.6 遗留缺陷已修但影响面需知**：`registry_sources.enabled` 服务端默认值是 1，\n"
     "   v0.6 导入的 141 条实际是\"默认开启\"；本轮修正为显式 `False` 并 `--reset` 归零（实测 390 → 0）。",
     "6. **v0.6 遗留缺陷已修**：`registry_sources.enabled` 服务端默认值原为 1（v0.6 导入的 141 条因此\"默认开启\"）；\n"
     "   本轮同时改为 **模型 `server_default=\"0\"` + 导入显式 `enabled=False`**，并用 `--reset` 把存量归零（实测 390 → 0）。\n"
     "   注意：SQLite 的列默认值变更对新库生效；存量库已通过 `--reset` 与导入显式赋值覆盖。"),
    ("| 限制 | 说明 |", "| 限制 | 说明 |"),
])

# ---------- 07 ----------
patch("07_END_TO_END_ACCEPTANCE.md", [
    ("| 4 | 材料入库 | **新增 187 条 articles**",
     "| 4 | 材料入库 | 当轮新增 **162** 条（自 v0.6 基线累计 167，后续补 IETF 20 条 → 187）"),
    ("- 连续失败后：`consecutive_failures=18`、`breaker_state=open`、`backoff_until` 12 小时后、注册表状态 `degraded`；",
     "- 连续失败后：`consecutive_failures=6`、`breaker_state=open`、退避 **2.67 小时**（`backoff_level=6`）、注册表状态 `degraded`；"),
    ("- 成功一次后：`consecutive_failures=0`、`breaker_state=closed`、`next_run_at` 正常推进；",
     "- 成功一次后：`consecutive_failures=0`、`breaker_state=closed`、`next_run_at` 正常推进；\n"
     "  （原始数值见 `records/stage_g_extra_checks.json` 的 `C3_after_failures` / `C3_after_recovery`）"),
    ("| 旧版本功能未退化 | **成立** | 后端 **355 passed**；研究工具 **50 passed**；",
     "| 旧版本功能未退化 | **成立** | 后端 **355 passed**；研究工具 **50 passed**（复跑确认见 §9）；"),
])

# ---------- 00 ----------
patch("00_INTEGRATION_SUMMARY.md", [
    ("| **失败及受限** | 需换端点 49 / 需适配器 39 / 需配置 25 / 受限 36 / 不可用 35 |",
     "| **失败及受限** | 需换端点 80 / 需适配器 39 / 需配置 15 / 受限 36 / 不可用 35（按 251 条外部来源口径，见 06 §1） |"),
    ("| **A** | 审计 Gemini 交付的 10 份文件、251 条记录、44 个字段 |",
     "| **A** | 审计 Gemini 交付的 10 份文件、251 条记录、44 个字段 |"),
])

# ---------- 09 追加修复回执（P1 部分） ----------
p = D / "09_CODEX_AUDIT_HANDOFF.md"
s = p.read_text(encoding="utf-8")
add = """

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
"""
if "## §12 修复回执" not in s:
    s = s + add
    p.write_text(s, encoding="utf-8", newline="\n")
    print("09 appended §12")
else:
    print("09 already has §12")
