import io, sys

p = sys.argv[1]
s = io.open(p, encoding="utf-8").read()

old = '''        malformed = spec.mode == "truncated" or spec.mode == "garbage" or (frng.random() < spec.p_malformed)
        if mode == "shape_html":
            body = build_html(spec, revision, now)
            ctype = "text/html; charset=utf-8"
        else:
            eff = spec
            if malformed and mode == "ok":
                eff = SourceSpec(**{**spec.__dict__, "mode": "truncated"})
            body, lm_epoch = build_feed(eff, revision, now=now)
            ctype = "application/rss+xml; charset=utf-8"
            body = body  # noqa: PLW0127'''

new = '''        # 内容锚点：版本推进边界。同一 revision 内内容逐字节稳定 -> ETag 稳定 -> 304 可用。
        anchor = self.world.started + revision * max(1.0, spec.refresh_s)
        malformed = spec.mode == "truncated" or spec.mode == "garbage" or (frng.random() < spec.p_malformed)
        if mode == "shape_html":
            body = build_html(spec, revision, anchor)
            ctype = "text/html; charset=utf-8"
        else:
            eff = spec
            if malformed and mode == "ok":
                eff = SourceSpec(**{**spec.__dict__, "mode": "truncated"})
            body, lm_epoch = build_feed(eff, revision, now=anchor)
            ctype = "application/rss+xml; charset=utf-8"'''

if s.count(old) != 1:
    print("MATCH COUNT", s.count(old))
    raise SystemExit(1)
s = s.replace(old, new)
io.open(p, "w", encoding="utf-8", newline="").write(s)
print("patched", p)
