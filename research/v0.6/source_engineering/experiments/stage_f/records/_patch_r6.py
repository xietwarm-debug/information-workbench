import io, sys

p = sys.argv[1]
s = io.open(p, encoding="utf-8").read()

# 1) 观测里增加 XML 良构性
old1 = '''    dated = sum(1 for it in items if _DATE_RE.search(it))
    return {'''
new1 = '''    dated = sum(1 for it in items if _DATE_RE.search(it))
    xml_ok = None
    if body[:5].lstrip().startswith(b"<?xml") or text.lstrip().startswith("<"):
        try:
            import xml.etree.ElementTree as ET
            ET.fromstring(text)
            xml_ok = True
        except Exception:  # noqa: BLE001 - 解析失败本身就是信号
            xml_ok = False
    return {'''
assert s.count(old1) == 1, ("old1", s.count(old1))
s = s.replace(old1, new1)

old2 = '''        "date_ratio": (dated / n_items) if n_items else (0.0 if n_items == 0 else None),
        "dated": dated,'''
new2 = '''        "date_ratio": (dated / n_items) if n_items else (0.0 if n_items == 0 else None),
        "dated": dated,
        "xml_ok": xml_ok,'''
assert s.count(old2) == 1, ("old2", s.count(old2))
s = s.replace(old2, new2)

# 2) R6 规则
old3 = '''    "R5_error_streak": "连续 3 次 4xx 或连续 2 次 5xx → 立即标记",'''
new3 = '''    "R5_error_streak": "连续 3 次 4xx 或连续 2 次 5xx → 立即标记",
    "R6_xml_broken": "基线 XML 可解析、当前解析失败（截断/畸形）→ 立即标记（1 tick）",'''
assert s.count(old3) == 1, ("old3", s.count(old3))
s = s.replace(old3, new3)

# 3) 检测逻辑：R6 放在 R1 之前判断
old4 = '''        # R1 形态变化
        if b["is_feed"] and obs.get("ok") and obs.get("is_feed") is False:
            fired.append("R1_shape_change")'''
new4 = '''        # R6 XML 良构性（截断/畸形）
        if b.get("xml_ok", True) and obs.get("xml_ok") is False:
            fired.append("R6_xml_broken")
        # R1 形态变化
        if b["is_feed"] and obs.get("ok") and obs.get("is_feed") is False:
            fired.append("R1_shape_change")'''
assert s.count(old4) == 1, ("old4", s.count(old4))
s = s.replace(old4, new4)

# 4) 基线里记录 xml_ok
old5 = '''            "bytes": statistics.median(lens),
            "is_feed": all(r["is_feed"] for r in rows),'''
new5 = '''            "bytes": statistics.median(lens),
            "is_feed": all(r["is_feed"] for r in rows),
            "xml_ok": all(bool(r.get("xml_ok")) for r in rows),'''
assert s.count(old5) == 1, ("old5", s.count(old5))
s = s.replace(old5, new5)

io.open(p, "w", encoding="utf-8", newline="").write(s)
print("patched R6 into", p)
