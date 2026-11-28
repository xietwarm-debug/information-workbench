"""0007_research —— v0.4 主动研究数据模型 + 文章溯源字段 + FTS 触发器

只做新增：
  · 12 张新表（搜索服务/任务/计划/查询/结果、缺口、证据发现、候选信源、信源质量、用量、报告）
  · 给 articles 增加 9 个"发现溯源"列 + 2 个"原始材料身份"列（ADD COLUMN，不破坏旧数据）
  · 给 articles 增加 INSERT/UPDATE/DELETE 触发器保持 articles_fts 同步（含中文标题/摘要）
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007_research"
down_revision = "0006_events"
branch_labels = None
depends_on = None

TABLES = [
    ("search_providers", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("name", sa.String(40), dict(nullable=False, unique=True)),
        ("kind", sa.String(24), dict(server_default="api")),
        ("base_url", sa.String(300), {}),
        ("requires_credentials", sa.Boolean, dict(server_default=sa.text("0"))),
        ("enabled", sa.Boolean, dict(server_default=sa.text("1"))),
        ("daily_quota", sa.Integer, dict(server_default="100")),
        ("used_today", sa.Integer, dict(server_default="0")),
        ("cost_per_call", sa.Float, dict(server_default="0")),
        ("status", sa.String(20), dict(server_default="UNKNOWN")),
        ("last_error", sa.String(300), {}),
        ("last_ok_at", sa.DateTime, {}),
        ("cooldown_until", sa.DateTime, {}),
        ("consecutive_failures", sa.Integer, dict(server_default="0")),
        ("config", sa.JSON, {}),
        ("updated_at", sa.DateTime, {}),
    ]),
    ("search_usage_logs", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("task_id", sa.String(32), dict(index=True)),
        ("kind", sa.String(16), dict(server_default="SEARCH")),
        ("provider", sa.String(40), {}),
        ("units", sa.Integer, dict(server_default="1")),
        ("cost_usd", sa.Float, dict(server_default="0")),
        ("credits", sa.Float, dict(server_default="0")),
        ("ok", sa.Boolean, dict(server_default=sa.text("1"))),
        ("latency_ms", sa.Integer, {}),
        ("error", sa.String(400), {}),
        ("created_at", sa.DateTime, dict(index=True)),
    ]),
    ("search_tasks", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("task_id", sa.String(32), dict(nullable=False, unique=True, index=True)),
        ("task_type", sa.String(32), dict(server_default="GAP_FILL", index=True)),
        ("mode", sa.String(16), dict(server_default="STANDARD")),
        ("target_event_id", sa.String(24), dict(index=True)),
        ("target_topic_id", sa.Integer, dict(index=True)),
        ("target_gap_id", sa.String(32), dict(index=True)),
        ("question", sa.Text, {}),
        ("priority", sa.Integer, dict(server_default="3", index=True)),
        ("status", sa.String(20), dict(server_default="QUEUED", index=True)),
        ("budget_limit", sa.Float, dict(server_default="5")),
        ("actual_cost", sa.Float, dict(server_default="0")),
        ("max_iterations", sa.Integer, dict(server_default="3")),
        ("current_iteration", sa.Integer, dict(server_default="0")),
        ("queries_used", sa.Integer, dict(server_default="0")),
        ("pages_fetched", sa.Integer, dict(server_default="0")),
        ("new_articles", sa.Integer, dict(server_default="0")),
        ("new_evidence", sa.Integer, dict(server_default="0")),
        ("gaps_resolved", sa.Integer, dict(server_default="0")),
        ("params", sa.JSON, {}),
        ("summary", sa.Text, {}),
        ("error", sa.Text, {}),
        ("created_at", sa.DateTime, dict(index=True)),
        ("started_at", sa.DateTime, {}),
        ("completed_at", sa.DateTime, {}),
        ("next_run_at", sa.DateTime, dict(index=True)),
    ]),
    ("search_plans", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("plan_id", sa.String(32), dict(nullable=False, unique=True, index=True)),
        ("task_id", sa.String(32), dict(nullable=False, index=True)),
        ("version", sa.Integer, dict(server_default="1")),
        ("goal", sa.Text, {}),
        ("claims_to_verify", sa.JSON, {}),
        ("target_types", sa.JSON, {}),
        ("priority_domains", sa.JSON, {}),
        ("priority_orgs", sa.JSON, {}),
        ("keywords_zh", sa.JSON, {}),
        ("keywords_en", sa.JSON, {}),
        ("keywords_local", sa.JSON, {}),
        ("date_from", sa.String(20), {}),
        ("date_to", sa.String(20), {}),
        ("exclude", sa.JSON, {}),
        ("max_queries", sa.Integer, dict(server_default="5")),
        ("max_pages", sa.Integer, dict(server_default="6")),
        ("budget", sa.Float, dict(server_default="2")),
        ("success_criteria", sa.Text, {}),
        ("stop_criteria", sa.Text, {}),
        ("model", sa.String(80), {}),
        ("credits", sa.Float, dict(server_default="0")),
        ("created_at", sa.DateTime, {}),
    ]),
    ("search_queries", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("query_id", sa.String(32), dict(nullable=False, unique=True, index=True)),
        ("task_id", sa.String(32), dict(nullable=False, index=True)),
        ("plan_id", sa.String(32), dict(index=True)),
        ("iteration", sa.Integer, dict(server_default="1")),
        ("provider", sa.String(40), {}),
        ("query", sa.String(400), dict(nullable=False)),
        ("query_norm", sa.String(400), dict(index=True)),
        ("language", sa.String(12), {}),
        ("include_domains", sa.JSON, {}),
        ("exclude_domains", sa.JSON, {}),
        ("max_results", sa.Integer, dict(server_default="10")),
        ("status", sa.String(16), dict(server_default="PENDING", index=True)),
        ("results_count", sa.Integer, dict(server_default="0")),
        ("valid_results", sa.Integer, dict(server_default="0")),
        ("error", sa.String(400), {}),
        ("created_at", sa.DateTime, {}),
        ("executed_at", sa.DateTime, {}),
    ]),
    ("search_results", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("result_id", sa.String(32), dict(nullable=False, unique=True, index=True)),
        ("query_id", sa.String(32), dict(nullable=False, index=True)),
        ("task_id", sa.String(32), dict(nullable=False, index=True)),
        ("title", sa.String(400), {}),
        ("url", sa.String(800), dict(nullable=False)),
        ("canonical_url", sa.String(800), dict(index=True)),
        ("snippet", sa.Text, {}),
        ("provider", sa.String(40), {}),
        ("rank", sa.Integer, dict(server_default="0")),
        ("published_at", sa.String(30), {}),
        ("date_confidence", sa.String(12), dict(server_default="UNKNOWN")),
        ("domain", sa.String(120), dict(index=True)),
        ("content_type", sa.String(20), {}),
        ("accessible", sa.String(16), {}),
        ("relevance_score", sa.Float, {}),
        ("quality_score", sa.Float, {}),
        ("is_primary", sa.Boolean, dict(server_default=sa.text("0"))),
        ("is_duplicate", sa.Boolean, dict(server_default=sa.text("0"))),
        ("decision", sa.String(12), dict(server_default="PENDING", index=True)),
        ("reject_reason", sa.String(200), {}),
        ("article_id", sa.Integer, dict(index=True)),
        ("extra", sa.JSON, {}),
        ("fetched_at", sa.DateTime, {}),
    ]),
    ("research_gaps", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("gap_id", sa.String(32), dict(nullable=False, unique=True, index=True)),
        ("event_id", sa.String(24), dict(index=True)),
        ("topic_id", sa.Integer, dict(index=True)),
        ("gap_type", sa.String(40), dict(nullable=False, index=True)),
        ("description", sa.Text, dict(nullable=False)),
        ("why_matters", sa.Text, {}),
        ("existing_evidence", sa.JSON, {}),
        ("attempts", sa.JSON, {}),
        ("priority", sa.Integer, dict(server_default="3", index=True)),
        ("expected_sources", sa.JSON, {}),
        ("status", sa.String(28), dict(server_default="OPEN", index=True)),
        ("last_searched_at", sa.DateTime, {}),
        ("resolved_by_article_id", sa.Integer, {}),
        ("resolution_note", sa.Text, {}),
        ("created_at", sa.DateTime, {}),
        ("updated_at", sa.DateTime, {}),
    ]),
    ("evidence_discoveries", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("gap_id", sa.String(32), dict(index=True)),
        ("task_id", sa.String(32), dict(index=True)),
        ("article_id", sa.Integer, dict(nullable=False, index=True)),
        ("event_id", sa.String(24), dict(index=True)),
        ("discovery_type", sa.String(28), dict(server_default="NEW_EVIDENCE")),
        ("independence_group", sa.String(64), dict(index=True)),
        ("is_independent", sa.Boolean, dict(server_default=sa.text("0"))),
        ("note", sa.Text, {}),
        ("created_at", sa.DateTime, {}),
    ]),
    ("source_candidates", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("candidate_id", sa.String(32), dict(nullable=False, unique=True, index=True)),
        ("name", sa.String(200), dict(nullable=False)),
        ("domain", sa.String(160), dict(index=True)),
        ("homepage", sa.String(400), {}),
        ("country", sa.String(60), {}),
        ("domain_field", sa.String(80), {}),
        ("source_tier", sa.String(4), {}),
        ("discovered_from", sa.String(64), {}),
        ("discovered_ref", sa.String(64), {}),
        ("reason", sa.Text, {}),
        ("evidence_value", sa.Text, {}),
        ("status", sa.String(24), dict(server_default="DISCOVERED", index=True)),
        ("verification_log", sa.JSON, {}),
        ("quality_score", sa.Float, {}),
        ("duplicate_of", sa.String(32), {}),
        ("created_at", sa.DateTime, {}),
        ("updated_at", sa.DateTime, {}),
    ]),
    ("source_candidate_channels", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("candidate_id", sa.String(32), dict(nullable=False, index=True)),
        ("url", sa.String(600), dict(nullable=False)),
        ("kind", sa.String(24), dict(server_default="WEB")),
        ("name", sa.String(200), {}),
        ("reachable", sa.Boolean, {}),
        ("items_found", sa.Integer, {}),
        ("verified_at", sa.DateTime, {}),
        ("note", sa.String(300), {}),
    ]),
    ("source_quality_history", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("pub_id", sa.String(20), dict(nullable=False, index=True)),
        ("window_days", sa.Integer, dict(server_default="30")),
        ("articles", sa.Integer, dict(server_default="0")),
        ("valid_rate", sa.Float, {}),
        ("extract_rate", sa.Float, {}),
        ("high_value_ratio", sa.Float, {}),
        ("original_ratio", sa.Float, {}),
        ("evidence_contributions", sa.Integer, dict(server_default="0")),
        ("new_events", sa.Integer, dict(server_default="0")),
        ("updates_contributed", sa.Integer, dict(server_default="0")),
        ("duplicate_ratio", sa.Float, {}),
        ("stability", sa.Float, {}),
        ("ai_cost", sa.Float, dict(server_default="0")),
        ("static_score", sa.Float, {}),
        ("dynamic_score", sa.Float, {}),
        ("topic_relevance", sa.Float, {}),
        ("suggestion", sa.String(40), {}),
        ("created_at", sa.DateTime, {}),
    ]),
    ("research_reports", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("report_id", sa.String(32), dict(nullable=False, unique=True, index=True)),
        ("task_id", sa.String(32), dict(index=True)),
        ("event_id", sa.String(24), dict(index=True)),
        ("topic_id", sa.Integer, {}),
        ("title", sa.String(300), {}),
        ("question", sa.Text, {}),
        ("sections", sa.JSON, {}),
        ("markdown", sa.Text, {}),
        ("credits", sa.Float, dict(server_default="0")),
        ("created_at", sa.DateTime, {}),
    ]),
]

ARTICLE_COLUMNS = [
    ("discovery_method", sa.String(24), "SUBSCRIPTION"),
    # SUBSCRIPTION / EVENT_SEARCH / TOPIC_SEARCH / SOURCE_DISCOVERY / MANUAL / BACKFILL
    ("search_task_id", sa.String(32), None),
    ("search_query_id", sa.String(32), None),
    ("search_provider", sa.String(40), None),
    ("original_source_id", sa.String(64), None),
    ("acquisition_reason", sa.String(300), None),
    ("target_event_id", sa.String(24), None),
    ("evidence_gap_id", sa.String(32), None),
    ("search_discovered_at", sa.DateTime, None),
    # v0.4 证据独立性：同一原始材料（DOI/arXiv/通讯社稿/双仓储登记）归为一组
    ("source_identity", sa.String(64), None),
    ("source_identity_kind", sa.String(24), None),
]

INDEXES = [
    ("ix_task_status_priority", "search_tasks", ["status", "priority"]),
    ("ix_gap_event_status", "research_gaps", ["event_id", "status"]),
]

TRIGGERS = [
    # 新文章入库 / 更新 / 删除时同步 FTS（含中文标题与摘要）
    ("trg_articles_fts_ai", """
CREATE TRIGGER IF NOT EXISTS trg_articles_fts_ai AFTER INSERT ON articles BEGIN
  DELETE FROM articles_fts WHERE article_id = new.article_id;
  INSERT INTO articles_fts(article_id, title, title_zh, summary, content)
  VALUES(new.article_id, COALESCE(new.original_title,''), COALESCE(new.title_zh,''),
         COALESCE(new.summary_zh,''), substr(COALESCE(new.clean_content,''),1,20000));
END"""),
    ("trg_articles_fts_au", """
CREATE TRIGGER IF NOT EXISTS trg_articles_fts_au AFTER UPDATE OF
  original_title, title_zh, summary_zh, clean_content ON articles BEGIN
  DELETE FROM articles_fts WHERE article_id = new.article_id;
  INSERT INTO articles_fts(article_id, title, title_zh, summary, content)
  VALUES(new.article_id, COALESCE(new.original_title,''), COALESCE(new.title_zh,''),
         COALESCE(new.summary_zh,''), substr(COALESCE(new.clean_content,''),1,20000));
END"""),
    ("trg_articles_fts_ad", """
CREATE TRIGGER IF NOT EXISTS trg_articles_fts_ad AFTER DELETE ON articles BEGIN
  DELETE FROM articles_fts WHERE article_id = old.article_id;
END"""),
]


def upgrade() -> None:
    for name, cols in TABLES:
        op.create_table(name, *[sa.Column(c, t, **kw) for c, t, kw in cols])
    for idx, table, cols in INDEXES:
        op.create_index(idx, table, cols)
    for col, typ, default in ARTICLE_COLUMNS:
        op.execute("ALTER TABLE articles ADD COLUMN %s %s%s" % (
            col, "VARCHAR" if isinstance(typ, sa.String) else
            ("DATETIME" if isinstance(typ, sa.DateTime) else "TEXT"),
            (" DEFAULT '%s'" % default) if default else ""))
    op.create_index("ix_articles_source_identity", "articles", ["source_identity"])
    op.create_index("ix_articles_discovery", "articles", ["discovery_method"])
    for _name, sql in TRIGGERS:
        op.execute(sql)


def downgrade() -> None:
    for name, _sql in TRIGGERS:
        op.execute("DROP TRIGGER IF EXISTS %s" % name)
    op.drop_index("ix_articles_discovery", table_name="articles")
    op.drop_index("ix_articles_source_identity", table_name="articles")
    for col, _typ, _d in ARTICLE_COLUMNS:
        try:
            op.execute("ALTER TABLE articles DROP COLUMN %s" % col)
        except Exception:  # noqa: BLE001 —— 老 SQLite 不支持 DROP COLUMN，忽略
            pass
    for idx, table, _cols in INDEXES:
        op.drop_index(idx, table_name=table)
    for name, _cols in reversed(TABLES):
        op.drop_table(name)
