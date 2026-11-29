"""Stage F 第 1 步：把融合后的 390 条登记表导入生产库（dry-run → commit）。"""
import json
import sys
from pathlib import Path

REPO = Path(r"E:\Work\search\information-workbench")
sys.path.insert(0, str(REPO / "backend"))

DATA = REPO / "research" / "v0.6.1" / "fusion" / "out" / "merged_registry_with_probes.json"


def main() -> int:
    from fastapi.testclient import TestClient
    from app.main import app

    payload = json.loads(DATA.read_text(encoding="utf-8"))
    body = json.dumps({"format": "json", "content": json.dumps(payload, ensure_ascii=False),
                       "mode": "merge", "filename": "merged_registry_with_probes.json"},
                      ensure_ascii=False)

    with TestClient(app) as c:
        r = c.post("/api/v1/registry/import/dry-run", json={"format": "json",
                                                           "content": json.loads(body)["content"],
                                                           "mode": "merge"},
                   timeout=600)
        print("dry-run status:", r.status_code)
        if r.status_code != 200:
            print(r.text[:2000])
            return 1
        j = r.json()
        print("summary:", json.dumps(j["summary"], ensure_ascii=False))
        errs = [i for i in j.get("issues", []) if i["severity"] == "error"]
        print("errors:", len(errs))
        for e in errs[:8]:
            print("   ", e["code"], e["candidate_id"], e["message"][:120])
        if errs:
            print("存在 error，按规矩不提交")
            return 2
        r2 = c.post("/api/v1/registry/import/%s/commit" % j["batch_id"], timeout=900)
        print("commit status:", r2.status_code, json.dumps(r2.json(), ensure_ascii=False)[:300])
        s = c.get("/api/v1/registry/sources?page_size=1", timeout=60)
        print("registry total:", s.json().get("total"))
        ind = c.get("/api/v1/registry/independence/summary", timeout=60).json()
        print("independence:", json.dumps({k: ind.get(k) for k in
                                           ("naive_source_count", "organization_count",
                                            "primary_only_organization_count", "inflation_ratio")},
                                          ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
