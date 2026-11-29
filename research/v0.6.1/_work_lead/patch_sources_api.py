"""P1-3：v0.5 的机构/频道/端点列表默认过滤掉 v0.6.1 自动创建的骨架行。

背景（独立审计 P1-3）：`ingest_bridge.ensure_legacy_triple()` 为了让 registry 源能写 articles，
会自动建 publisher/channel/endpoint 骨架行（`Publisher.source='v0.6.1/ingest_bridge'`、
`Channel.status / Endpoint.status='AUTO_REGISTRY'`）。这些行不是 v0.5 的订阅对象，
出现在「机构/频道/端点」列表里会让用户看到 5/9/8 条空壳来源。
默认隐藏，但保留 `include_auto=true` 以便排障。
"""
from pathlib import Path

p = Path(r"E:\Work\search\information-workbench\backend\app\api\sources.py")
s = p.read_text(encoding="utf-8")

# --- publishers ---
old = ('                    tier: str | None = None, sort: str = Query("score"),\n'
       '                    subscribed: bool | None = None):\n'
       '    """机构列表。subscribed=True/False 会在 SQL 层过滤（分页前），避免分页后过滤造成页内为空。"""\n'
       '    with session_scope() as s:\n'
       '        base = select(Publisher)\n')
new = ('                    tier: str | None = None, sort: str = Query("score"),\n'
       '                    subscribed: bool | None = None,\n'
       '                    include_auto: bool = Query(False, description="是否包含 v0.6.1 自动创建的骨架机构")):\n'
       '    """机构列表。subscribed=True/False 会在 SQL 层过滤（分页前），避免分页后过滤造成页内为空。\n\n'
       '    v0.6.1：默认隐藏 `ingest_bridge` 自动创建的骨架机构（它们不是 v0.5 的订阅对象）。\n'
       '    """\n'
       '    with session_scope() as s:\n'
       '        base = select(Publisher)\n'
       '        if not include_auto:\n'
       '            base = base.where(or_(Publisher.source.is_(None),\n'
       '                                  Publisher.source != AUTO_REGISTRY_SOURCE))\n')
assert old in s, "publishers anchor missing"
s = s.replace(old, new, 1)

# --- channels ---
old = ('                  tier: str | None = None, content_type: str | None = None,\n'
       '                  collectable: bool | None = None):\n'
       '    with session_scope() as s:\n'
       '        base = select(Channel)\n')
new = ('                  tier: str | None = None, content_type: str | None = None,\n'
       '                  collectable: bool | None = None,\n'
       '                  include_auto: bool = Query(False)):\n'
       '    with session_scope() as s:\n'
       '        base = select(Channel)\n'
       '        if not include_auto:\n'
       '            base = base.where(or_(Channel.status.is_(None),\n'
       '                                  Channel.status != AUTO_REGISTRY_STATUS))\n')
assert old in s, "channels anchor missing"
s = s.replace(old, new, 1)

# --- endpoints ---
old = ('                   pub_id: str | None = None, q: str | None = None):\n'
       '    with session_scope() as s:\n'
       '        base = select(Endpoint)\n')
new = ('                   pub_id: str | None = None, q: str | None = None,\n'
       '                   include_auto: bool = Query(False)):\n'
       '    with session_scope() as s:\n'
       '        base = select(Endpoint)\n'
       '        if not include_auto:\n'
       '            base = base.where(or_(Endpoint.status.is_(None),\n'
       '                                  Endpoint.status != AUTO_REGISTRY_STATUS))\n')
assert old in s, "endpoints anchor missing"
s = s.replace(old, new, 1)

# 常量定义（放在 import 之后、第一个路由之前）
marker = '@router.get("/publishers")'
consts = ('# v0.6.1 自动创建行的标记（ingest_bridge.ensure_legacy_triple 写入）\n'
          'AUTO_REGISTRY_SOURCE = "v0.6.1/ingest_bridge"\n'
          'AUTO_REGISTRY_STATUS = "AUTO_REGISTRY"\n\n\n')
assert marker in s
s = s.replace(marker, consts + marker, 1)

p.write_text(s, encoding="utf-8", newline="\n")
print("api/sources.py patched for AUTO_REGISTRY filtering")
