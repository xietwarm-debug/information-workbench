"""
test_v062_grade_mapping.py —— 防止"静默不落库"（独立审计新问题 2 的根因）。

背景：alembic 0014 建了 `articles.content_grade`，`ingest_bridge` 用裸 SQL 更新它，
但 `models.Article` 一度**没有映射**该列 → 任何 `art.content_grade = X` 只是设了个普通属性，
既不落库也不报错（实测"2758 changed / 实际 0 行"）。

本文件固定三件事：
1. ORM 必须映射 `content_grade` 与 `source_host`；
2. 通过 ORM 写入后**真的**能用裸 SQL 读回（不看 Python 属性）；
3. `fulltext_backfill.grade_of()` 的六态口径与落库值一致。
"""
from __future__ import annotations

import sqlite3

import pytest

from app.config import settings
from app.db import session_scope
from app.models import Article
from app.registry import fulltext_backfill as fb
from app.registry import ingest_bridge, service
from app.registry.models import RegistrySource

ORG_ID = "org_v062grade"
SID = "src_v062grade"


@pytest.fixture(scope="module", autouse=True)
def _cleanup(db):
    """本文件会建 source/article，模块结束后必须清干净——否则会污染
    `test_v06_registry` 里对"141 条来源/固定分面"的断言（实测 142 == 141 失败）。"""
    yield
    from sqlalchemy import text
    with session_scope() as s:
        s.execute(text("DELETE FROM material_links WHERE source_id=:sid"), {"sid": SID})
        s.execute(text("DELETE FROM article_content_queue WHERE source_id=:sid"), {"sid": SID})
        s.execute(text("DELETE FROM source_health WHERE source_id=:sid"), {"sid": SID})
        s.execute(text("DELETE FROM source_status_history WHERE source_id=:sid"), {"sid": SID})
        s.execute(text("DELETE FROM probe_runs WHERE source_id=:sid"), {"sid": SID})
        s.execute(text("DELETE FROM review_queue WHERE subject_id=:sid"), {"sid": SID})
        s.execute(text("DELETE FROM registry_sources WHERE source_id=:sid"), {"sid": SID})
        s.execute(text("DELETE FROM organizations WHERE organization_id=:oid "
                       "AND NOT EXISTS (SELECT 1 FROM registry_sources "
                       "WHERE organization_id=:oid)"), {"oid": ORG_ID})


def test_orm_maps_new_columns():
    """新列必须在 ORM 里映射，否则赋值会被静默丢弃。"""
    cols = set(Article.__table__.columns.keys())
    assert "content_grade" in cols, "Article.content_grade 未映射"
    assert "source_host" in cols, "Article.source_host 未映射"


def _ensure_article() -> int:
    """用生产同款路径造一条可入库文章：ensure_organization → RegistrySource →
    ingest_bridge.ensure_legacy_triple（它知道 pub/ch/ep 的必填列）→ Article。"""
    sid = "src_v062grade"
    with session_scope() as s:
        org = service.ensure_organization(s, organization_id=ORG_ID,
                                         display_name="grade 测试机构",
                                         endpoint="https://grade.test/")
        row = s.get(RegistrySource, sid)
        if row is None:
            row = RegistrySource(source_id=sid, organization_id=org.organization_id,
                                 publisher_key="pub_v062grade", publisher_name="Grade Test",
                                 independence_key=ORG_ID, display_name="grade 测试源",
                                 endpoint="https://grade.test/feed.xml",
                                 endpoint_url_key="//grade.test/feed.xml",
                                 endpoint_kind="rss", status="verified", enabled=False)
            s.add(row)
            s.flush()
        pub_id, ch_id, ep_id = ingest_bridge.ensure_legacy_triple(s, row)
        s.flush()
        existing = s.query(Article).order_by(Article.article_id).first()
        if existing is not None:
            return existing.article_id
        art = Article(pub_id=pub_id, ch_id=ch_id, ep_id=ep_id,
                      original_url="https://grade.test/a1",
                      canonical_url="https://grade.test/a1",
                      original_title="grade test article",
                      content_hash="h-grade-test-1",
                      clean_content="x" * 900,
                      extraction_status="ok", processing_status="NEW")
        s.add(art)
        s.flush()
        return art.article_id


def test_grade_write_is_persisted_via_raw_sql_readback(db):
    """通过 ORM 写 content_grade，必须能用**裸 SQL** 读回同一个值。"""
    aid = _ensure_article()
    with session_scope() as s:
        art = s.get(Article, aid)
        assert art is not None
        art.content_grade = "SUMMARY"

    con = sqlite3.connect(str(settings.db_path))
    try:
        val = con.execute("SELECT content_grade FROM articles WHERE article_id=?",
                          (aid,)).fetchone()[0]
    finally:
        con.close()
    assert val == "SUMMARY", "ORM 写入没有落库（读回 %r）" % (val,)


def test_grade_of_six_states():
    """唯一分级入口的六态口径（不允许别处再定义一套）。"""
    assert fb.grade_of(extraction_status="ok", chars=2000) == fb.GRADE_FULLTEXT
    assert fb.grade_of(extraction_status="partial", chars=800) == fb.GRADE_PARTIAL
    assert fb.grade_of(extraction_status="partial", chars=60, from_summary=True) == fb.GRADE_SUMMARY
    assert fb.grade_of(extraction_status="failed", chars=0, structured=True) == fb.GRADE_STRUCTURED
    assert fb.grade_of(extraction_status="failed", chars=0) == fb.GRADE_METADATA
    assert fb.grade_of(extraction_status="failed", chars=0, has_title=False) == fb.GRADE_MISSING
    assert set(fb.GRADES) == {"FULLTEXT", "PARTIAL", "SUMMARY", "STRUCTURED",
                              "METADATA", "MISSING"}
