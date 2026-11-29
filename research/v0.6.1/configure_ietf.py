"""
configure_ietf.py — 给 IETF Datatracker 这条 Gemini 来源填字段映射，验证"配一下就能采"。

背景：Stage G 第 4 轮里 `src_s5znskllgcdyisjr` 失败，`reason_code=ADAPTER_REQUIRED`
（HTTP 200、有 JSON、但 json_generic 不知道该把哪个字段当标题/日期/URL）。
这是"需适配器"类失败的典型形态：不是源不可用，是我们没告诉它怎么解析。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(r"E:\Work\search\information-workbench")
sys.path.insert(0, str(REPO / "backend"))

SID = "src_s5znskllgcdyisjr"
CONFIG = {
    "mapping": {
        "record_path": "objects",
        "title_field": "title",
        "date_field": "time",
        "url_field": "resource_uri",
        "id_field": "name",
    }
}


def main() -> int:
    from datetime import UTC, datetime
    from app.db import session_scope
    from app.registry.models import RegistrySource
    from app.scheduler import registry_runner

    with session_scope() as s:
        row = s.get(RegistrySource, SID)
        if row is None:
            print("source not found:", SID)
            return 1
        row.adapter_config = CONFIG
        row.next_run_at = datetime.now(UTC).replace(tzinfo=None)
        row.request_budget_per_run = 6
        print("config set:", json.dumps(CONFIG, ensure_ascii=False))

    out = registry_runner.execute_source(SID)
    print("execute_source:", json.dumps({k: out.get(k) for k in
                                         ("ok", "items", "error_type", "reason_code",
                                          "http_status", "new_articles", "duplicates",
                                          "skipped", "note")}, ensure_ascii=False))
    (REPO / "research/v0.6.1/records/ietf_after_mapping.json").write_text(
        json.dumps({"source_id": SID, "adapter_config": CONFIG, "outcome": out},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
