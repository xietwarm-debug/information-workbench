# 01 AI 接入与凭据安全（v0.2.2）

> 对应任务 1、2：修复 `scripts/ai_eval.py` 的凭据外发风险；接通本地反代并确认可用模型。

---

## 1. 修复的凭据泄漏（真实缺陷，不是假设）

**v0.2.1 的代码**（`scripts/ai_eval.py`）：

```python
CANDIDATES = ["http://127.0.0.1:7863/v1", "http://127.0.0.1:7863",
              "http://127.0.0.1:11434/v1", "https://api.openai.com/v1"]   # ← 公网地址
targets = [base] if base else list(dict.fromkeys([settings.ai_base_url] + CANDIDATES))
results = [probe_one(b, key) for b in targets]          # probe_one 无条件带 Authorization
```

只要 `.env` 里配了真实密钥，运行 `python scripts/ai_eval.py --probe` 就会把
`Authorization: Bearer sk-…` **发给 `https://api.openai.com`**（以及任何写进候选列表的主机）。
v0.2.1 之所以没暴露，是因为当时没有密钥、探测直接 401。

**v0.2.2 的修法**：

| 措施 | 实现 |
|---|---|
| 移除公网地址 | `CANDIDATES` → `LOCAL_CANDIDATES`，只剩 `127.0.0.1` 上的 4 个常见端口 |
| 地址分类 | `host_is_local(url)`：回环 / 私网 / 链路本地 → 允许；域名先 DNS 解析，**所有** A/AAAA 记录都是私网才算本机 |
| 默认不带凭据 | `probe_one(base, key, allow_remote=False)`：非本机地址**不构造** `Authorization` 头 |
| 显式开关 | 需要连远程服务时必须 `--allow-remote`，且结果里标注 `credential_policy` |
| 可审计 | 每次探测记录 `credentials_sent` / `credentials_withheld`，汇总里给 `credentials_sent_to` 列表 |
| 评测同样受限 | `evaluate()` 在 `base_url` 非本机且未加 `--allow-remote` 时直接返回 `REMOTE_BASE_BLOCKED`，不发起调用 |
| 密钥不落盘 | 探测报告只写 `api_key_present` 与掩码 `sk-Fo…e8`；`ai_setup.py` 也不把 key 写进任何文件（除 `.env` 本身） |

`scripts/ai_setup.py` 复用同一套 `host_is_local()` 逻辑，避免第二个入口再犯同样的错。

**测试**（`backend/tests/test_ai_v022.py`）：
- `test_host_is_local_matrix`：本机/私网 true，`api.openai.com` / `example.com` false
- `test_probe_never_sends_key_to_remote`：把目标换成公网地址，断言**没有**任何请求带 `Authorization` 头，
  且结果标记 `credentials_withheld=True`；再对 `127.0.0.1` 验证"允许时确实携带"

## 2. 接通本地反代

用户在本地提供：`http://127.0.0.1:7863/v1` + 一把可用密钥。
凭据只写入项目根目录 `.env`（该文件在 `.gitignore` 里，不进 Git、不进交付包）：

```dotenv
IW_AI_ENABLED=true
IW_AI_BASE_URL=http://127.0.0.1:7863/v1
IW_AI_API_KEY=<用户提供的密钥>
IW_AI_MODEL_CLASSIFY=cn:deepseek-v4-flash
IW_AI_MODEL_SCORE=cn:deepseek-v4-pro
IW_AI_MODEL_BRIEF=cn:deepseek-v4-pro
IW_AI_MAX_OUTPUT_TOKENS=4096
IW_AI_DAILY_CREDIT_LIMIT=500
```

**关键细节**：`ai_runtime_config()` 的 `enabled` 是"数据库开关 AND 有密钥"。
v0.2.1 时数据库里 `ai.enabled=false`，所以即使 `.env` 全配好也不会真的调用。
v0.2.2 新增 `scripts/ai_setup.py --enable`，把数据库开关打开并设置预算：

```powershell
python scripts\ai_setup.py --probe      # 只探测本机模型清单
python scripts\ai_setup.py --enable --budget-credits 500
```

## 3. 可用模型（真实探测结果，20 个）

`GET http://127.0.0.1:7863/v1/models`（仅本机，凭据已发送）：

| 模型 id | 名称 | context | credits 倍率 | 推理 |
|---|---|---|---|---|
| `cn:kimi-k3.1-pro` | Kimi-K3.1-Pro | 1 000 000 | x0.97 | 是 |
| `cn:kimi-k3-1` | Kimi-K3 | 1 000 000 | x1.62 | 是 |
| `cn:kimi-k2.8-preview` | Kimi-K2.8-Preview | 1 000 000 | x0.77 | 是 |
| `cn:glm-5.4` | GLM-5.4 | 1 000 000 | x0.69 | 是 |
| `cn:glm-5.3` | GLM-5.3 | 1 000 000 | x0.69 | 是 |
| `cn:glm-5.2` | GLM-5.2 | 1 000 000 | x0.79 | — |
| `cn:glm-5.3-flash` | GLM-5.3-Flash | 1 000 000 | **x0.08** | 是 |
| `cn:deepseek-v4-flash` | Deepseek-V4-Flash | 1 000 000 | x0.17 | — |
| `cn:deepseek-v4-pro` | Deepseek-V4-Pro | 1 000 000 | x0.51 | — |
| `cn:deepseek-v4.1-flash` | Deepseek-V4.1-Flash | 1 000 000 | x0.11 | 是 |
| `cn:minimax-m3.1-flash` | MiniMax-M3.1-Flash | 1 000 000 | **x0.08** | 是 |
| `cn:mimo-v2.6-pro` | Xiaomi MiMo-V2.6-Pro | 1 000 000 | x0.13 | 是 |
| `cn:step-5-preview` | Step-5-Preview | 1 000 000 | x0.33 | 是 |
| `cn:hy4flash-free` / `cn:hy4flash` | Hy4 flash | 960 000 | **x0.03** | 是 |
| `cn:hy4std` | Hy4 | 960 000 | x0.29 | 是 |
| `cn:space-bunny` | Space-Bunny | 1 000 000 | x0.08 | 是 |
| `cn:wb-lite` | wb-lite | 1 000 000 | — | — |
| `cn:auto` | Auto | 256 000 | — | 是 |

（完整清单见 `evidence/v0.2.2/ai_setup.json`）

## 4. 接入过程中修复的三个真实问题

1. **推理模型吃光输出预算**：`max_tokens=700` 时，`completion_thinking_tokens=700`，
   `content` 为空且 `finish_reason=length` —— 看起来像"模型没回答"。
   → 客户端改为：空输出自动放大预算重试（上限 4096）、并记录 `reasoning_tokens`。
2. **`response_format=json_object` 会让部分反代返回空 content**（实测 `deepseek-v4-flash`）。
   → 新增 `IW_AI_JSON_MODE=auto|on|off`；空输出时第二次重试**去掉** `response_format`。
3. **非法 JSON**（字符串被截断）原本直接失败。
   → 现在无论 `finish_reason` 是什么，只要 JSON 不合法就放大预算重试（最多 2 次），
   仍失败才抛错；`reasoning_content` **绝不**当作答案使用。

## 5. 真实成本记账

反代在 `usage.credit` 里返回**真实扣费**（不是按 token 估算的美元）：

```json
"usage": {"prompt_tokens":69,"completion_tokens":10,"credit":0.01,"total_tokens":79}
```

v0.2.2 把它写进 `ai_usage_logs.credits`，并新增 `IW_AI_DAILY_CREDIT_LIMIT`（默认 500）硬闸；
`/api/v1/analysis/usage` 现在返回 `credits_today` / `credit_limit` / `remaining_credits`。

## 6. 如果你要自己配置

```powershell
# 1) 把密钥写进项目根目录 .env（不要提交到 Git）
#    IW_AI_ENABLED=true
#    IW_AI_BASE_URL=http://127.0.0.1:7863/v1
#    IW_AI_API_KEY=<你的 key>
python scripts\ai_setup.py --probe            # 确认能看到模型清单
python scripts\ai_setup.py --enable           # 打开数据库开关 + 预算
python scripts\ai_eval.py --probe             # 安全探测（远程地址不会带凭据）
```

若 `.env` 没有密钥：所有 AI 接口返回 `AI_NOT_CONFIGURED`，规则分析照常工作，**不会伪造任何 AI 结果**。
