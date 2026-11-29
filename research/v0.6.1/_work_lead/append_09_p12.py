"""在 09 追加 §13 修复回执（P1-2 三件套同链 + 孤儿行清理），并补充最终验收数字。"""
from pathlib import Path

p = Path(r"E:\Work\search\information-workbench\docs\v0.6.1\09_CODEX_AUDIT_HANDOFF.md")
s = p.read_text(encoding="utf-8")
add = """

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
"""
if "## §13 修复回执" not in s:
    p.write_text(s + add, encoding="utf-8", newline="\n")
    print("09 appended §13")
else:
    print("09 already has §13")
