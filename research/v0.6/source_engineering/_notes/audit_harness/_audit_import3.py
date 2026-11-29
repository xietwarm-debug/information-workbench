import json
import os
import sys
import tempfile

sys.path.insert(0, ".")
TMP = tempfile.mkdtemp(prefix="iw_audit3_")
os.environ["IW_DB_PATH"] = os.path.join(TMP, "a.db")
os.environ["IW_DATA_DIR"] = TMP

from app.internal.schema import create_all, ensure_defaults  # noqa: E402
create_all()
ensure_defaults()
from app.registry import import_service  # noqa: E402

ALPHABET = "abcdefghijklmnopqrstuvwxyz234567"


def sid(i):
    n, out = i, []
    for _ in range(16):
        out.append(ALPHABET[n % 32])
        n //= 32
    return "src_" + "".join(out)


rec = {
    "source_id": sid(1),
    "organization_id": "org_" + sid(1)[4:],
    "publisher_id": "pub_" + sid(1)[4:],
    "source_group_id": sid(1),
    "independence_key": "org_" + sid(1)[4:],
    "display_name": "Audit Source 1",
    "organization_name": "Audit Org 1",
    "publisher_name": "Audit Pub 1",
    "country": "US",
    "languages": ["en"],
    "domain_category": "audit",
    "endpoint": "https://audit1.example.com/feed.xml",
    "endpoint_kind": "rss",
    "access_mode": "open",
    "status": "candidate",
    "publisher_role": "primary",
    "group_reason": "single",
    "evidence": ["https://audit1.example.com/"],
    "notes": "x",
}
v = import_service.validate_records([rec])
for i in v["issues"][:8]:
    print(i["severity"], i["code"], i["field"], i["message"][:200])
