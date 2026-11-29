from pathlib import Path

p = Path(r"E:\Work\search\information-workbench\backend\app\scheduler\registry_runner.py")
s = p.read_text(encoding="utf-8")

old_def = "def _ingest(source_id: str, items, run_id: str) -> dict:"
new_def = '''def _detail_fetcher(client):
    """给 ingest_bridge 用的详情页抓取器：走同一个 HttpClient（SSRF 守卫 + 主机限速 + 预算）。"""
    def _fetch(url: str) -> str | None:
        try:
            out = client.get(url)
        except Exception:  # noqa: BLE001
            return None
        if not out.ok or not out.content:
            return None
        try:
            enc = (out.headers or {}).get("content-type", "") or ""
            return out.content.decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return None
    return _fetch


def _ingest(source_id: str, items, run_id: str, client=None) -> dict:'''

assert old_def in s
s = s.replace(old_def, new_def, 1)

old_call = "        return ingest_items(source_id, items, run_id=run_id)"
new_call = ("        return ingest_items(source_id, items, run_id=run_id,\n"
            "                            detail_fetcher=_detail_fetcher(client)\n"
            "                            if client is not None else None)")
assert old_call in s
s = s.replace(old_call, new_call, 1)

old_inv = "counts = _ingest(source_id, result.items, run_id)"
new_inv = "counts = _ingest(source_id, result.items, run_id, client)"
assert old_inv in s
s = s.replace(old_inv, new_inv, 1)

p.write_text(s, encoding="utf-8", newline="\n")
print("runner patched")
