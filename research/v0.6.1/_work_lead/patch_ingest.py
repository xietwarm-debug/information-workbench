from pathlib import Path

p = Path(r"E:\Work\search\information-workbench\backend\app\registry\ingest_bridge.py")
s = p.read_text(encoding="utf-8")

pairs = [
    (
        'def _ingest_one(session: Session, src: RegistrySource, prov: dict,\n'
        '                ids: tuple[str, str, str], item: CollectedItem,\n'
        '                run_id: str | None) -> dict:',
        'def _ingest_one(session: Session, src: RegistrySource, prov: dict,\n'
        '                ids: tuple[str, str, str], item: CollectedItem,\n'
        '                run_id: str | None, *, detail_fetcher=None,\n'
        '                fetch_budget: list | None = None) -> dict:',
    ),
    (
        '    body_status, body, raw_html, note = _prepare_body(item)',
        '    body_status, body, raw_html, note = _prepare_body(item, detail_fetcher, fetch_budget)',
    ),
    (
        'def ingest_items(registry_source_id: str, items: list[CollectedItem],\n'
        '                 *, run_id: str | None = None) -> dict:',
        'def ingest_items(registry_source_id: str, items: list[CollectedItem],\n'
        '                 *, run_id: str | None = None, detail_fetcher=None,\n'
        '                 max_detail_fetches: int = 6) -> dict:',
    ),
    (
        '                    res = _ingest_one(session, src, prov, ids, item, run_id)',
        '                    res = _ingest_one(session, src, prov, ids, item, run_id,\n'
        '                                      detail_fetcher=detail_fetcher,\n'
        '                                      fetch_budget=fetch_budget)',
    ),
    (
        '        prov = provenance_shell(src)\n        keys: set[str] = set()',
        '        prov = provenance_shell(src)\n'
        '        fetch_budget: list = [max(0, int(max_detail_fetches or 0))]\n'
        '        keys: set[str] = set()',
    ),
]

for old, new in pairs:
    if old not in s:
        raise SystemExit("anchor not found:\n" + old[:120])
    s = s.replace(old, new, 1)

p.write_text(s, encoding="utf-8", newline="\n")
print("threaded detail_fetcher OK")
