import io, sys
p = sys.argv[1]
s = io.open(p, encoding="utf-8").read()
a = 'payload["politeness"] = phase_politeness(a.records, n_requests=8,'
b = 'payload["politeness"] = phase_politeness(a.records, n_requests=5,'
c = 'cont = phase_scale(50, min_interval=a.min_interval, concurrency=a.concurrency,'
d = 'cont = phase_scale(25, min_interval=a.min_interval, concurrency=a.concurrency,'
print("count a", s.count(a), "count c", s.count(c))
s = s.replace(a, b).replace(c, d)
io.open(p, "w", encoding="utf-8", newline="").write(s)
print("patched")
