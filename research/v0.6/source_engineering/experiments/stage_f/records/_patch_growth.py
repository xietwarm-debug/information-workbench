import io, sys

p = sys.argv[1]
s = io.open(p, encoding="utf-8").read()

old = '''        growth = {
            "gaps_s": [round(g, 3) for g in cg],'''
new = '''        growth = {
            "gaps_s_server_observed": [round(g, 3) for g in sg],
            "gaps_s_client_side": [round(g, 3) for g in cg],'''
assert s.count(old) == 1, s.count(old)
s = s.replace(old, new)

old2 = '''            "first_gap_s": round(cg[0], 3) if cg else None,
            "last_gap_s": round(cg[-1], 3) if cg else None,
            "max_over_first": round(max(cg) / cg[0], 2) if cg and cg[0] > 0 else None,'''
new2 = '''            "first_gap_s": round(sg[0], 3) if sg else None,
            "last_gap_s": round(sg[-1], 3) if sg else None,
            "max_over_first": round(max(sg) / sg[0], 2) if sg and sg[0] > 0 else None,
            "wait_ms_total": int(sum(r["waited_ms"] for r in results)),'''
assert s.count(old2) == 1, s.count(old2)
s = s.replace(old2, new2)

io.open(p, "w", encoding="utf-8", newline="").write(s)
print("patched growth metrics")
