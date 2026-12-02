"""
conftest.py —— 测试环境：使用独立的临时数据库，绝不碰真实运行时库
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TMP = Path(tempfile.mkdtemp(prefix="iw_test_"))
os.environ["IW_DB_PATH"] = str(TMP / "test.db")
os.environ["IW_DATA_DIR"] = str(TMP)
os.environ["IW_SCHEDULER"] = "false"
os.environ["IW_AI_ENABLED"] = "false"
sys.path.insert(0, str(ROOT / "backend"))


@pytest.fixture(scope="session")
def db():
    from app.internal.schema import create_all, ensure_defaults
    create_all()
    ensure_defaults()
    return True


@pytest.fixture(scope="session")
def client(db):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture
def approve_material(monkeypatch):
    import hashlib
    from app.material_evidence import APPROVED_REVIEWS

    def approve(article, basis, **details):
        key = str(article.article_id)
        entry = dict(url=article.original_url, reviewer="test reviewer", basis=basis,
                     body_sha256=hashlib.sha256((article.clean_content or "").encode("utf-8")).hexdigest(),
                     **details)
        monkeypatch.setitem(APPROVED_REVIEWS, key, [*APPROVED_REVIEWS.get(key, []), entry])
    return approve
