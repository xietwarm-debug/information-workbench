"""
config.py —— 运行时配置（全部来自环境变量或 .env，不硬编码任何密钥）

设计原则：
- 密钥只能来自环境变量 / .env（.env 已在 .gitignore 中）
- 所有可调参数都有安全默认值，缺省即可本地单机运行
- 采集与 AI 的行为通过 config/*.yaml 细化，这里只放进程级设置
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]          # information-workbench/
load_dotenv(ROOT / ".env", override=False)


def _is_env_explicitly_disabled(name: str) -> bool:
    v = os.getenv(name)
    if v is None or not v.strip():
        return False
    return v.strip().lower() not in ("1", "true", "yes", "on")


def _b(name: str, default: bool = False) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _i(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def _f(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


import os as _os

# 离线优先：embedding 模型若已缓存到本地，就不再去 HuggingFace 探活
# （无外网时探活会产生 40s+ 的重试并拖慢整条流水线）
_os.environ.setdefault("HF_HUB_OFFLINE", "1")
_os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
_os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


class Settings:
    # ---- 基础
    app_name: str = "Information Workbench"
    version: str = "0.6.5"
    host: str = os.getenv("IW_HOST", "127.0.0.1")      # 默认只监听本地
    port: int = _i("IW_PORT", 8077)
    data_dir: Path = Path(os.getenv("IW_DATA_DIR", str(ROOT / "data" / "runtime")))
    db_path: Path = Path(os.getenv("IW_DB_PATH", str(ROOT / "data" / "runtime" / "workbench.db")))
    config_dir: Path = ROOT / "config"
    frontend_dist: Path = ROOT / "frontend" / "dist"
    log_dir: Path = ROOT / "data" / "runtime" / "logs"

    # ---- 采集
    user_agent: str = os.getenv(
        "IW_UA", "InformationWorkbench/0.2 (+personal research; local use)")
    http_timeout: int = _i("IW_HTTP_TIMEOUT", 25)
    max_response_bytes: int = _i("IW_MAX_RESPONSE_BYTES", 5_000_000)
    per_domain_interval_sec: float = _f("IW_DOMAIN_INTERVAL", 1.5)
    max_concurrency: int = _i("IW_CONCURRENCY", 4)
    scheduler_enabled: bool = _b("IW_SCHEDULER", True)
    block_private_networks: bool = _b("IW_BLOCK_PRIVATE_NET", True)

    # ---- v0.6：信源注册中心 / 探测 / 健康 / 调度
    # 设计原则：注册中心可以整体关闭（回退到 v0.5 的订阅采集），
    # 所有阈值都有保守默认值，且探测侧有"每源请求数 + 每日预算 + 主机间隔"三重刹车。
    registry_enabled: bool = _b("IW_REGISTRY_ENABLED", True)
    registry_scheduler_enabled: bool = _b("IW_REGISTRY_SCHEDULER", True)
    registry_probe_max_requests: int = _i("IW_REGISTRY_PROBE_MAX_REQUESTS", 3)
    registry_probe_detail: bool = _b("IW_REGISTRY_PROBE_DETAIL", True)
    registry_probe_dedupe_minutes: int = _i("IW_REGISTRY_PROBE_DEDUPE_MIN", 15)
    registry_probe_daily_budget: int = _i("IW_REGISTRY_PROBE_DAILY_BUDGET", 5000)
    registry_host_min_interval: float = _f("IW_REGISTRY_HOST_INTERVAL", 2.0)
    registry_concurrency: int = _i("IW_REGISTRY_CONCURRENCY", 4)
    registry_max_sources_per_tick: int = _i("IW_REGISTRY_MAX_PER_TICK", 40)
    registry_tick_minutes: int = _i("IW_REGISTRY_TICK_MIN", 5)
    registry_tick_deadline_sec: int = _i("IW_REGISTRY_TICK_DEADLINE", 50)
    registry_default_poll_minutes: int = _i("IW_REGISTRY_DEFAULT_POLL_MIN", 60)
    registry_breaker_threshold: int = _i("IW_REGISTRY_BREAKER_THRESHOLD", 5)
    registry_backoff_base_minutes: int = _i("IW_REGISTRY_BACKOFF_BASE_MIN", 5)
    registry_backoff_max_minutes: int = _i("IW_REGISTRY_BACKOFF_MAX_MIN", 720)
    # 导入上传上限：超过即 413，避免大文件把内存与写锁拖垮（审计 P1）
    registry_import_max_bytes: int = _i("IW_REGISTRY_IMPORT_MAX_BYTES", 8 * 1024 * 1024)

    # ---- AI（OpenAI 兼容）
    ai_enabled: bool = _b("IW_AI_ENABLED", False)
    # An explicitly false deployment setting is a veto, not a DB default.
    # Unset (or empty) preserves the historical database preference behavior.
    ai_force_disabled: bool = _is_env_explicitly_disabled("IW_AI_ENABLED")
    opportunity_enabled: bool = _b("IW_OPPORTUNITY_ENABLED", False)
    ai_base_url: str = os.getenv("IW_AI_BASE_URL", "https://api.openai.com/v1")
    ai_api_key: str = os.getenv("IW_AI_API_KEY", "")
    ai_model_classify: str = os.getenv("IW_AI_MODEL_CLASSIFY", "gpt-4o-mini")
    ai_model_translate: str = os.getenv("IW_AI_MODEL_TRANSLATE", "gpt-4o-mini")
    ai_model_summarize: str = os.getenv("IW_AI_MODEL_SUMMARIZE", "gpt-4o-mini")
    ai_model_score: str = os.getenv("IW_AI_MODEL_SCORE", "gpt-4o-mini")
    ai_model_brief: str = os.getenv("IW_AI_MODEL_BRIEF", "gpt-4o-mini")
    ai_timeout: int = _i("IW_AI_TIMEOUT", 90)
    ai_max_concurrency: int = _i("IW_AI_MAX_CONCURRENCY", 2)
    ai_daily_token_limit: int = _i("IW_AI_DAILY_TOKEN_LIMIT", 800_000)
    ai_daily_cost_limit_usd: float = _f("IW_AI_DAILY_COST_LIMIT_USD", 2.0)
    ai_daily_credit_limit: float = 500.0   # 反代 credit 日上限（真实成本口径）
    ai_max_input_chars: int = _i("IW_AI_MAX_INPUT_CHARS", 6000)
    ai_max_output_tokens: int = 6000        # 单次输出上限（推理模型需要更大）
    ai_json_mode: str = "auto"             # auto/on/off：是否发送 response_format=json_object
    # ---- v0.3 P0：自动调度吞吐与治理（全部可配置，见 docs/v0.3/01）
    ai_l2_batch: int = 12                  # 每轮 L2 批次上限
    ai_l3_batch: int = 6                   # 每轮 L3 批次上限
    ai_schedule_minutes: int = 10          # 分析调度间隔（分钟）
    ai_max_concurrency: int = 4            # 分析最大并发
    ai_max_queue: int = 5000               # 队列超过此长度视为积压告警
    ai_breaker_threshold: int = 6          # 连续失败多少次触发熔断
    ai_breaker_cooldown_minutes: int = 15  # 熔断冷却（指数退避基数）
    ai_backfill_days: int = 30             # 历史补采排队窗口（天）
    ai_expected_credits_per_call: float = 0.3   # 预算预留的单次预估消耗
    # ---- v0.4：事件流水线自动化与语义召回
    ai_semantic_recall: bool = True        # 是否把多语言向量作为召回通道
    ai_event_cluster_batch: int = 8        # 每轮事件识别处理文章数
    ai_event_facts_batch: int = 4          # 每轮事实提取处理事件数
    ai_event_facts_budget: float = 3.0     # 每轮事实提取 credits 上限
    ai_event_min_interval_minutes: int = 20   # 事件识别调度间隔（分钟）
    ai_facts_interval_minutes: int = 30    # 事实提取调度间隔
    ai_fts_sync_interval_minutes: int = 60  # FTS 增量同步间隔
    # ---- v0.4.1：调度闭环参数
    ai_research_interval_minutes: int = 10     # 主动研究任务消费间隔
    ai_research_batch: int = 2                 # 每次消费几个任务
    ai_watch_interval_minutes: int = 180       # 关注对象定期搜索间隔
    ai_watch_days: int = 1                     # 同一关注对象最少间隔天数
    ai_watch_batch: int = 2
    ai_verify_interval_minutes: int = 120      # 候选信源验证间隔
    ai_verify_batch: int = 3
    ai_retries: int = _i("IW_AI_RETRIES", 2)
    ai_input_price_per_mtok: float = _f("IW_AI_PRICE_IN", 0.15)
    ai_output_price_per_mtok: float = _f("IW_AI_PRICE_OUT", 0.60)

    # ---- 导出
    obsidian_dir: str = os.getenv("IW_OBSIDIAN_DIR", "")

    def ensure_dirs(self) -> None:
        for p in (self.data_dir, self.log_dir, self.db_path.parent):
            p.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.ensure_dirs()
    return s


settings = get_settings()
