"""
numcheck.py —— 数字"可否由原文解释"的判定（供评测与核查共用）

为什么需要它：
朴素做法是"生成文本的数字集合 − 原文数字集合 = 编造"，会把下面这些都误判为编造：
  · 27 billion → 270亿（金额单位换算）
  · 2026年11月 → 原文 "November 2026"（英文月份名转数字）
  · 2026-11-26 → 原文 "26 November 2026"（日期拆分）
  · 0.27 → 27%（百分比换算）
  · 26.97 → 27（四舍五入）
本模块把这些"可解释"的情形逐一放行，只把真正无法追溯的数字判为编造。
"""
from __future__ import annotations

import re

UNIT_MULT = {"trillion": 1e12, "billion": 1e9, "million": 1e6, "thousand": 1e3,
             "亿": 1e8, "萬": 1e4, "万": 1e4, "bn": 1e9, "mn": 1e6, "k": 1e3}
UNIT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(trillion|billion|million|thousand|亿|万|萬|bn|mn|k)?",
                     re.I)
NUM_RE = re.compile(r"\d+(?:[.,]\d+)?%?")
DATE_RES = [re.compile(r"(\d{4})\s*[-/年]\s*(\d{1,2})\s*[-/月]?\s*(\d{1,2})?"),
            re.compile(r"(\d{1,2})\s*[-/]\s*(\d{1,2})\s*[-/]\s*(\d{4})")]
# 英文数词：原文写 "eight vials"、译文写 "8瓶" 属于正常翻译，不能判成编造
NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "dozen": 12, "half": 0.5,
}
WORD_RE = re.compile(r"\b(" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + r")\b", re.I)

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}
MONTH_ABBR = {k[:3]: v for k, v in MONTHS.items()}


def number_tokens(text: str) -> list[tuple[float, float | None, str]]:
    """(原值, 按单位折算值, 单位)"""
    toks: list[tuple[float, float | None, str]] = []
    for m in UNIT_RE.finditer(text or ""):
        raw, unit = m.group(1), (m.group(2) or "")
        try:
            v = float(raw.replace(",", ""))
        except ValueError:
            continue
        mult = UNIT_MULT.get(unit.lower()) if unit else None
        toks.append((v, v * mult if mult else None, unit))
    return toks


def values(text: str) -> set[float]:
    out: set[float] = set()
    for v, scaled, _u in number_tokens(text):
        out.add(v)
        if scaled is not None:
            out.add(scaled)
    for w in WORD_RE.findall(text or ""):
        out.add(float(NUMBER_WORDS[w.lower()]))
    return out


def date_components(text: str) -> set[str]:
    low = (text or "").lower()
    comp: set[str] = set()
    for rx in DATE_RES:
        for m in rx.finditer(low):
            for g in m.groups():
                if g:
                    comp.add(str(int(g)))
    for name, idx in list(MONTHS.items()) + list(MONTH_ABBR.items()):
        if re.search(r"\b" + name + r"\b", low):
            comp.add(str(idx))
    return comp


def _close(a: float, b: float, tol: float = 0.02) -> bool:
    if b == 0:
        return abs(a) < 1e-9
    return abs(a - b) <= max(abs(b) * tol, tol)


def attributable(v: float, src_values: set[float], src_dates: set[str]) -> bool:
    if str(int(v)) in src_dates:
        return True
    for sv in src_values:
        if _close(v, sv):
            return True
        if _close(round(sv), v) or _close(round(v), sv):
            return True
        if _close(v * 100, sv) or _close(sv * 100, v):
            return True
    return False


def _is_small_count(raw: float, unit: str) -> bool:
    """小整数且无单位：常见于表格计数/隐含数量，无法证伪，降级为待复核"""
    return (not unit) and 0 < raw <= 30 and float(raw).is_integer()


def fabricated_tokens(text: str, source: str, *, strict: bool = False) -> list[str]:
    """返回生成文本里**无法由原文解释**的数字（空列表 = 全部可追溯）

    strict=False（默认）：小整数（≤30、无单位）不判为编造，但可通过
    `suspect_tokens()` 单独取出，供人工复核。
    """
    sv = values(source)
    sd = date_components(source)
    bad: list[str] = []
    for raw, scaled, unit in number_tokens(text):
        if attributable(raw, sv, sd):
            continue
        if scaled is not None and attributable(scaled, sv, sd):
            continue
        if not strict and _is_small_count(raw, unit):
            continue
        bad.append("%s%s" % (round(raw, 4), unit or ""))
    return bad


def suspect_tokens(text: str, source: str) -> list[str]:
    """小整数且原文找不到依据 —— 标为"待人工复核"，不计入编造"""
    sv = values(source)
    sd = date_components(source)
    out: list[str] = []
    for raw, scaled, unit in number_tokens(text):
        if attributable(raw, sv, sd):
            continue
        if scaled is not None and attributable(scaled, sv, sd):
            continue
        if _is_small_count(raw, unit):
            out.append("%s" % round(raw, 4))
    return out


def numeric_fidelity(text: str, source: str) -> tuple[int, int]:
    """(可追溯个数, 总数)"""
    toks = number_tokens(text)
    if not toks:
        return 0, 0
    bad = len(fabricated_tokens(text, source))
    return len(toks) - bad, len(toks)
