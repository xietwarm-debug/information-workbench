"""
test_v06_security_fixes.py —— 独立安全审计发现问题的回归测试（本地、无外网）。

覆盖：
1. P0：`service.health_payload` 在"库内 naive backoff_until vs 代码 aware now"下不得抛 TypeError
2. P1：`probe_service.redact_url` 必须抹掉查询串中的凭据类参数
3. P1：导入体超过 `registry_import_max_bytes` → 413 IMPORT_TOO_LARGE
4. P1：`import_batches.payload` 有记录数上限（PAYLOAD_MAX_RECORDS）
5. P1：PDF 内置 Flate 提取有解压上限（zlib 炸弹不炸内存）
"""
from __future__ import annotations

import zlib
from datetime import datetime, timezone

import pytest

API = "/api/v1/registry"


# ---------------------------------------------------------------- 1. P0
def test_health_payload_handles_naive_vs_aware():
    from app.registry import models, service

    row = type("R", (), {"status": "degraded", "next_run_at": None})()
    health = models.SourceHealth(source_id="src_x", consecutive_failures=3,
                                 backoff_until=datetime(2026, 11, 29, 10, 0, 0))
    # aware now 与 naive backoff_until 比较：修复前抛 TypeError，修复后应判为 backoff
    payload = service.health_payload(row, health,
                                     datetime(2026, 11, 29, 9, 0, 0, tzinfo=timezone.utc))
    assert payload["state"] == "backoff"
    assert payload["consecutive_failures"] == 3


# ---------------------------------------------------------------- 2. P1
@pytest.mark.parametrize("url,expect_hidden", [
    ("https://api.example.com/v1?api_key=SECRET&q=1", "SECRET"),
    ("https://api.example.com/v1?token=abc123", "abc123"),
    ("https://api.example.com/v1?access_token=zzz&page=2", "zzz"),
])
def test_redact_url_hides_secrets(url, expect_hidden):
    from app.registry.probe_service import redact_url

    out = redact_url(url)
    assert expect_hidden not in out
    assert "***" in out


def test_redact_url_keeps_plain_urls():
    from app.registry.probe_service import redact_url

    url = "https://example.com/feed.xml"
    assert redact_url(url) == url


# ------------------------------------------------------------ 3 & 4. P1
def test_import_rejects_oversized_payload(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "registry_import_max_bytes", 2048, raising=False)
    big = '{"sources": [' + ",".join('{"endpoint":"https://a.example/%d"}' % i
                                     for i in range(200)) + "]}"
    r = client.post("%s/import/dry-run" % API, json={"format": "json", "content": big})
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "IMPORT_TOO_LARGE"


def test_payload_record_cap_constant():
    from app.registry import import_service

    assert import_service.PAYLOAD_MAX_RECORDS == 2000


# ---------------------------------------------------------------- 5. P1
def test_pdf_flate_bomb_is_bounded():
    """构造一个高压缩比流：80 MiB 的 'A' 压成几十 KB。

    修复前 `zlib.decompress(body)` 会一次性展开 80 MiB；
    修复后单流上限 8 MiB，且不得抛异常。
    """
    from app.registry.adapters import pdf

    bomb = zlib.compress(b"A" * (80 * 1024 * 1024), 9)
    assert len(bomb) < 1024 * 1024            # 压缩后才几十 KB
    header = b"%PDF-1.4\n1 0 obj\n<< /Length " + str(len(bomb)).encode() + b" /Filter /FlateDecode >>\nstream\n"
    fake_pdf = header + bomb + b"\nendstream\nendobj\n"
    result = pdf.extract_pdf_text(fake_pdf, max_pages=2)
    # 关键断言：不崩、不返回 80MB 级文本
    assert result is not None
    text = getattr(result, "text", "") or ""
    if not text and isinstance(result, dict):
        text = result.get("text", "")
    assert len(text) <= 8 * 1024 * 1024
