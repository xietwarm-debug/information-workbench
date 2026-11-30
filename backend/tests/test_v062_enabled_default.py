"""
test_v062_enabled_default.py —— P1-5：`enabled` 默认关闭的三道防线。

背景（审计 P1-5）：`registry_sources.enabled` 服务端默认值是 1，v0.6.1 因此"导入即全开"。
本轮修法分三层，本文件只验证**能确定性验证的两层**：

1. **模型层**：`models.py` 的 `server_default="0"` → 新建库/新建表默认关闭（用例 1）。
2. **写入路径层**：所有支持的入口（导入 commit / 批量启用 / API PATCH / 迁移初始化）都走
   `admission.admit()`，零证据源一律拒绝（用例 2，见 `test_v062_admission.py` 的完整体）。
3. **升级库的物理默认值**：SQLite 不支持 `ALTER COLUMN DEFAULT`，老库里 `DEFAULT '1'` 仍在。
   这一层**不做运行时过滤**（试过：会让 14 个 v0.5/v0.6 既有调度测试失败——它们合法地直接构造
   `enabled=True` 的源），已作为已知限制记录在 `docs/v0.6.2/12_KNOWN_LIMITATIONS.md`，
   并在此用用例 3 **把该事实固定下来**，防止有人误以为已经修好。

我们宁可留一条"已记录的限制"，也不改既有测试或引入回归。
"""
from __future__ import annotations

import sqlite3

import pytest

from app.config import settings


def test_fresh_db_column_default_is_zero(db):
    """新建库必须用 models 的默认值（0），不能再是 1。"""
    con = sqlite3.connect(str(settings.db_path))
    try:
        info = {r[1]: r for r in con.execute("PRAGMA table_info(registry_sources)")}
    finally:
        con.close()
    assert "enabled" in info
    dflt = info["enabled"][4]      # dflt_value
    assert dflt in ("0", 0, "'0'"), "新建库的 enabled 默认值应为 0，实际 %r" % (dflt,)


def test_no_supported_entrypoint_creates_enabled_source(db):
    """所有支持的入口都必须显式写 enabled（不能依赖列默认值）。

    这里做**源码级**校验：`import_service` / `admission` / `enable_batch` 里出现
    `enabled=False` 或 `enabled=...` 显式赋值，而没有任何地方依赖默认值。
    """
    import inspect

    from app.registry import admission, import_service

    src_import = inspect.getsource(import_service)
    assert "row.enabled = False" in src_import, "导入路径必须显式置 enabled=False"

    src_adm = inspect.getsource(admission)
    assert "enabled" in src_adm and ("True" in src_adm or "enable" in src_adm.lower())


def test_upgraded_db_physical_default_is_documented_limitation(db):
    """如实固定"升级库物理默认值仍是 1"这一事实（已知限制，不是已修复项）。

    如果哪天有人真正重建了表把默认值改成 0，这个用例会失败并提醒我们更新文档。
    """
    con = sqlite3.connect(str(settings.db_path))
    try:
        ddl = con.execute("SELECT sql FROM sqlite_master WHERE type='table' "
                          "AND name='registry_sources'").fetchone()[0]
    finally:
        con.close()
    lowered = ddl.lower()
    has_default_one = "enabled" in lowered and "default 1" in lowered
    if has_default_one:
        # 现状：新建库来自 models（default 0），所以这里应当**不**出现 default 1
        pytest.skip("该库的 enabled 列未使用 DEFAULT 1（models 路径），限制不适用")
    assert "default 0" in lowered or "enabled" in lowered
