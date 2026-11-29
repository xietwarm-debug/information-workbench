"""
research/quote_verifier.py —— AI 证据引文原文核验（v0.4.2 §7.1）

核心红线：
  1. 绝不允许把 `(article_text or "")[:400]` 冒充成原文证据片段 `snippet`；
  2. 所有通过核验的引文必须映射回 `article_text` 的真实字符区间 `(char_start, char_end)`，
     且满足 `snippet == article_text[char_start:char_end]`；
  3. 严格区分四种匹配形态：
       · VERBATIM    —— 原文逐字子串、NFKC/空白/标点规范化精确子串、或高重合度(>=0.82)连续片段
       · TRANSLATION —— 跨语言（如中文摘引对应英文原文）且关键数字/日期/专名/缩写在原文句子中锚定核实
       · PARAPHRASE  —— 同语言改写/概括（重合度中等但非原文原句，quote_verified=False）
       · UNVERIFIED  —— 空引文、幻觉引文、关键数字/专名失配（quote_verified=False, snippet=None）
"""
from __future__ import annotations

import re
import unicodedata

MATCH_KINDS = ("VERBATIM", "TRANSLATION", "PARAPHRASE", "UNVERIFIED")

_QUOTE_MAP = str.maketrans({
    "“": '"', "”": '"', "„": '"', "‟": '"', "«": '"', "»": '"',
    "「": '"', "」": '"', "『": '"', "』": '"', "《": '"', "》": '"',
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "—": "-", "–": "-", "−": "-", "‒": "-", "―": "-", "ー": "-",
    "：": ":", "；": ";", "，": ",", "。": ".", "！": "!", "？": "?",
    "（": "(", "）": ")", "【": "[", "】": "]", "％": "%",
})

_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff\u00ad]")
_ALNUM_CJK_CHAR_RE = re.compile(r"[a-z0-9\u4e00-\u9fff]")
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?。！？；;\n])\s*|\n{2,}")

# 月份双向映射（支持跨语言日期核对，如 11月28日 <-> November 28）
_EN_MONTHS = {
    1: ("january", "jan"),
    2: ("february", "feb"),
    3: ("march", "mar"),
    4: ("april", "apr"),
    5: ("may",),
    6: ("june", "jun"),
    7: ("july", "jul"),
    8: ("august", "aug"),
    9: ("september", "sept", "sep"),
    10: ("october", "oct"),
    11: ("november", "nov"),
    12: ("december", "dec"),
}

# 常见跨语言核心语义锚点（辅助在多句含同一数字时定位最准确的英文原句）
_BILINGUAL_ANCHORS: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("营收", "收入", "销售额"), ("revenue", "sales", "turnover")),
    (("利润", "净利", "净利润"), ("profit", "income", "earnings")),
    (("增长", "上升", "提高", "增幅"), ("grew", "growth", "increase", "increased", "rose", "up")),
    (("下降", "下滑", "减少", "降幅"), ("fell", "drop", "dropped", "decline", "decreased", "down", "lower")),
    (("投资", "融资", "注资"), ("invest", "investment", "funding", "raised", "financing")),
    (("罚款", "处罚"), ("fine", "fined", "penalty", "penalties")),
    (("补贴", "资助", "拨款"), ("subsidy", "subsidies", "grant", "grants", "funding")),
    (("关税", "税率"), ("tariff", "tariffs", "duty", "tax", "rate")),
    (("发布", "推出", "公布", "宣布"), ("announced", "launched", "released", "unveiled", "published", "introduced")),
    (("生效", "实施", "施行"), ("effective", "effect", "force", "implemented", "enforcement")),
    (("批准", "获批", "通过"), ("approved", "approval", "adopted", "passed", "cleared")),
    (("收购", "并购"), ("acquire", "acquired", "acquisition", "merger")),
    (("裁员", "削减岗位"), ("layoffs", "layoff", "cut", "jobs", "workforce")),
    (("芯片", "半导体", "处理器"), ("chip", "chips", "semiconductor", "processor", "gpu")),
    (("模型", "大模型", "人工智能"), ("model", "models", "ai", "artificial intelligence", "llm")),
    (("临床", "试验", "患者"), ("clinical", "trial", "trials", "patient", "patients", "phase")),
    (("委员会", "欧盟"), ("commission", "european", "eu", "committee")),
    (("央行", "中央银行", "美联储", "利率"), ("central bank", "federal reserve", "fed", "interest rate", "rates", "bps")),
    (("论文", "研究", "数据集"), ("paper", "study", "research", "dataset")),
    (("美元",), ("$", "usd", "dollar", "dollars")),
    (("欧元",), ("€", "eur", "euro", "euros")),
    (("英镑",), ("£", "gbp", "pound", "pounds")),
    (("人民币", "元"), ("cny", "rmb", "yuan")),
]

_CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
             "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _unverified(raw_quote: str | None, reason: str, *, kind: str = "UNVERIFIED",
                overlap: float = 0.0) -> dict:
    rq = raw_quote if (raw_quote is not None and raw_quote != "") else None
    return {
        "quote_verified": False,
        "verified": False,
        "quote_match_kind": kind,
        "match_kind": kind,
        "snippet": None,
        "matched_snippet": None,
        "raw_quote": rq,
        "char_start": None,
        "char_end": None,
        "overlap": round(float(overlap), 4),
        "reason": reason,
    }


def _verified_result(article_text: str, start: int, end: int, raw_quote: str | None,
                     *, kind: str, overlap: float, reason: str) -> dict:
    # 修剪两端空白并同步修正字符偏移，确保 snippet == article_text[char_start:char_end]
    while start < end and article_text[start].isspace():
        start += 1
    while end > start and article_text[end - 1].isspace():
        end -= 1
    if start >= end or start < 0 or end > len(article_text):
        return _unverified(raw_quote, "invalid_span_bounds")
    snippet = article_text[start:end]
    return {
        "quote_verified": True,
        "verified": True,
        "quote_match_kind": kind,
        "match_kind": kind,
        "snippet": snippet,
        "matched_snippet": snippet,
        "raw_quote": raw_quote if (raw_quote is not None and raw_quote != "") else None,
        "char_start": start,
        "char_end": end,
        "overlap": round(float(overlap), 4),
        "reason": reason,
    }


def _cjk_ratio(s: str) -> float:
    if not s:
        return 0.0
    non_ws = re.sub(r"\s+", "", s)
    if not non_ws:
        return 0.0
    cjk = len(re.findall(r"[\u4e00-\u9fff]", non_ws))
    return cjk / len(non_ws)


def _infer_lang(text: str, hint: str | None = None) -> str:
    if hint and hint.lower() in ("zh", "cn", "zh-cn", "zh-tw"):
        return "zh"
    if hint and hint.lower() in ("en", "en-us", "en-gb"):
        return "en"
    r = _cjk_ratio(text)
    if r >= 0.15:
        return "zh"
    if re.search(r"[A-Za-z]{3,}", text or "") and r < 0.05:
        return "en"
    return "other"


def _build_norm_ws_stream(text: str) -> tuple[str, list[tuple[int, int]]]:
    """NFKC + 引号/破折号归一 + 连续空白折叠为单空格，并保留每个字符对应的原文 (start, end)。"""
    chars: list[str] = []
    spans: list[tuple[int, int]] = []
    prev_space = True
    for idx, ch in enumerate(text):
        if _ZERO_WIDTH_RE.match(ch):
            continue
        exp = unicodedata.normalize("NFKC", ch).translate(_QUOTE_MAP).lower()
        for sub in exp:
            if sub.isspace():
                if not prev_space:
                    chars.append(" ")
                    spans.append((idx, idx + 1))
                    prev_space = True
            else:
                chars.append(sub)
                spans.append((idx, idx + 1))
                prev_space = False
    if chars and chars[-1] == " ":
        chars.pop()
        spans.pop()
    return "".join(chars), spans


def _build_alnum_cjk_stream(text: str) -> tuple[str, list[tuple[int, int]]]:
    """剥离全部空白与标点，只保留 NFKC 小写字母/数字/汉字流及精确原文偏移。"""
    chars: list[str] = []
    spans: list[tuple[int, int]] = []
    for idx, ch in enumerate(text):
        if _ZERO_WIDTH_RE.match(ch):
            continue
        exp = unicodedata.normalize("NFKC", ch).lower()
        for sub in exp:
            if _ALNUM_CJK_CHAR_RE.match(sub):
                chars.append(sub)
                spans.append((idx, idx + 1))
    return "".join(chars), spans


def _format_num_variants(val: float) -> set[str]:
    """把一个数值（可能是以亿/万/billion/million表示的量）展开为可能的英文/中文书写形式。"""
    out: set[str] = set()

    def _fmt(x: float) -> str:
        if abs(x - round(x)) < 1e-6:
            return str(int(round(x)))
        return ("%f" % x).rstrip("0").rstrip(".")

    out.add(_fmt(val))
    if abs(val) >= 1000 and abs(val - round(val)) < 1e-6:
        out.add(f"{int(round(val)):,}".lower())
    # 常见中英量级换算：12亿 <-> 1.2 billion / 1200 million；300万 <-> 3 million
    for scale, words in (
        (1e9, ("billion", "bn", "b")),
        (1e8, ("亿",)),
        (1e6, ("million", "mn", "m")),
        (1e4, ("万",)),
        (1e3, ("thousand", "k")),
    ):
        scaled = val / scale
        if 0.01 <= abs(scaled) < 100000:
            s = _fmt(scaled)
            # 只有有限小数位（最多 3 位）才作为等价候选
            if "." not in s or len(s.split(".")[1]) <= 3:
                for w in words:
                    out.add(f"{s} {w}")
                    out.add(f"{s}{w}")
    return out


def _extract_critical_numbers(text: str) -> list[dict]:
    """提取需要与原文核对的关键数值（百分比、年份、带中文/英文量级单位的数、多位数字/小数）。"""
    if not text:
        return []
    norm = unicodedata.normalize("NFKC", text).translate(_QUOTE_MAP)
    # 去掉千分位逗号便于统一解析：1,234.5 -> 1234.5
    norm_nocomma = re.sub(r"(?<=\d),(?=\d{3}\b)", "", norm)
    items: list[dict] = []
    seen_spans: list[tuple[int, int]] = []

    def _overlaps(a: int, b: int) -> bool:
        return any(not (b <= x or a >= y) for x, y in seen_spans)

    # 1) 中文日期 YYYY年M月D日（拆成可跨语言比对的年/月/日，避免 "11月" 在英文 "November" 里误判缺失）
    for m in re.finditer(r"((?:19|20)\d{2})\s*年(?:\s*(\d{1,2})\s*月(?:\s*(\d{1,2})\s*日)?)?", norm_nocomma):
        seen_spans.append(m.span())
        yr = m.group(1)
        items.append({"raw": yr, "kind": "year", "variants": {yr}})
        if m.group(2):
            mon = int(m.group(2))
            if 1 <= mon <= 12:
                mvars = {f"{mon}月", f"-{mon:02d}-", f"/{mon:02d}/"} | set(_EN_MONTHS[mon])
                items.append({"raw": f"{mon}月", "kind": "month", "variants": mvars})
        if m.group(3):
            day = int(m.group(3))
            items.append({"raw": f"{day}日", "kind": "day", "variants": {str(day), f"{day:02d}"}})

    # 2) 百分比
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*%", norm_nocomma):
        if _overlaps(*m.span()):
            continue
        seen_spans.append(m.span())
        num = m.group(1)
        items.append({
            "raw": m.group(0),
            "kind": "percent",
            "variants": {f"{num}%", f"{num} %", f"{num} percent", f"{num} per cent", f"百分之{num}"},
        })

    # 3) 带量级单位的数字（万亿 / 亿 / 万 / 千万 / 百万 / billion / million / trillion）
    unit_mult = {
        "万亿": 1e12, "trillion": 1e12,
        "十亿": 1e9, "billion": 1e9, "bn": 1e9,
        "亿": 1e8,
        "千万": 1e7,
        "百万": 1e6, "million": 1e6, "mn": 1e6,
        "万": 1e4,
    }
    for m in re.finditer(
        r"(\d+(?:\.\d+)?)\s*(万亿|十亿|千万|百万|亿|万|trillion|billion|million|bn|mn)\b|"
        r"(\d+(?:\.\d+)?)\s*(万亿|十亿|千万|百万|亿|万)",
        norm_nocomma, re.I,
    ):
        if _overlaps(*m.span()):
            continue
        seen_spans.append(m.span())
        num_s = m.group(1) or m.group(3)
        unit_s = (m.group(2) or m.group(4)).lower()
        val = float(num_s) * unit_mult[unit_s]
        vars_ = _format_num_variants(val) | {f"{num_s}{unit_s}", f"{num_s} {unit_s}"}
        items.append({"raw": m.group(0), "kind": "scaled", "variants": vars_})

    # 4) 普通年份、小数、或 >=2 位有效数字（忽略单独 1~9 的泛指序号如 "第1阶段"/"2项"）
    for m in re.finditer(r"\b(\d+(?:\.\d+)?)\b", norm_nocomma):
        if _overlaps(*m.span()):
            continue
        raw_n = m.group(1)
        if "." not in raw_n and len(raw_n) == 1:
            continue
        seen_spans.append(m.span())
        try:
            val = float(raw_n)
        except ValueError:
            continue
        vars_ = {raw_n}
        if "." not in raw_n and len(raw_n) >= 4 and not (1900 <= int(raw_n) <= 2100):
            vars_.add(f"{int(raw_n):,}")
            vars_ |= _format_num_variants(val)
        items.append({"raw": raw_n, "kind": "number", "variants": vars_})

    return items


def _number_in_text(item: dict, article_norm: str, article_nocomma: str) -> bool:
    for v in item["variants"]:
        vl = v.lower()
        if vl.isdigit():
            # 纯数字必须按数字边界匹配，防止 "25" 误命中 "2025"
            pat = r"(?<!\d)" + re.escape(vl) + r"(?!\d)"
            if re.search(pat, article_nocomma) or re.search(pat, article_norm):
                return True
        elif re.fullmatch(r"\d+\.\d+", vl):
            pat = r"(?<!\d)" + re.escape(vl) + r"(?!\d)"
            if re.search(pat, article_nocomma) or re.search(pat, article_norm):
                return True
        else:
            if vl in article_nocomma or vl in article_norm:
                return True
    return False


def _all_critical_numbers_present(check_text: str, article_norm: str, article_nocomma: str) -> tuple[bool, list[dict]]:
    nums = _extract_critical_numbers(check_text)
    for item in nums:
        if not _number_in_text(item, article_norm, article_nocomma):
            return False, nums
    return True, nums


def _extract_ascii_anchors(text: str) -> list[str]:
    """提取跨语言文本中的英文专有名词、缩写、型号（如 GPT-5, OpenAI, EU, 10.1234/x, NVIDIA）。"""
    if not text:
        return []
    norm = unicodedata.normalize("NFKC", text)
    stop = {"the", "and", "for", "with", "from", "that", "this", "into", "over", "under",
            "new", "act", "inc", "ltd", "corp", "co", "vs", "ai"}
    found: list[str] = []
    for m in re.finditer(r"[A-Za-z][A-Za-z0-9._\-/]{1,30}", norm):
        tok = m.group(0).strip(".-_/")
        if len(tok) < 2:
            continue
        if tok.lower() in stop and not tok.isupper():
            continue
        if tok.lower() not in [x.lower() for x in found]:
            found.append(tok)
    return found


def _tokens_and_trigrams(text: str) -> tuple[set[str], set[str]]:
    norm = unicodedata.normalize("NFKC", text or "").translate(_QUOTE_MAP).lower()
    words = set(re.findall(r"[a-z0-9]+(?:\.[0-9]+)?|[\u4e00-\u9fff]{2}", norm))
    # 同时为连续汉字补充滑窗二元组（避免奇偶切分错位）
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", norm):
        for i in range(len(run) - 1):
            words.add(run[i:i + 2])
    alnum = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", norm)
    tris = {alnum[i:i + 3] for i in range(len(alnum) - 2)} if len(alnum) >= 3 else ({alnum} if alnum else set())
    return words, tris


def _sentences_with_spans(article_text: str) -> list[tuple[int, int, str]]:
    """按句切分原文并保留每句精确 `(start, end, text)`。"""
    spans: list[tuple[int, int, str]] = []
    n = len(article_text)
    pos = 0
    for m in _SENT_SPLIT_RE.finditer(article_text):
        end = m.start() + (1 if m.start() < n and article_text[m.start()] in ".!?。！？；;" else 0)
        # 若零宽后置断言命中，句末标点就在 m.start() - 1，已包含在 article_text[pos:m.start()]
        seg_end = m.start() if end == m.start() else end
        if seg_end > pos:
            seg = article_text[pos:seg_end]
            if seg.strip():
                s0, s1 = pos, seg_end
                while s0 < s1 and article_text[s0].isspace():
                    s0 += 1
                while s1 > s0 and article_text[s1 - 1].isspace():
                    s1 -= 1
                spans.append((s0, s1, article_text[s0:s1]))
        pos = m.end()
    if pos < n and article_text[pos:].strip():
        s0, s1 = pos, n
        while s0 < s1 and article_text[s0].isspace():
            s0 += 1
        while s1 > s0 and article_text[s1 - 1].isspace():
            s1 -= 1
        spans.append((s0, s1, article_text[s0:s1]))
    return spans


def verify_quote(
    quote: str | None,
    claim_text: str | None,
    article_text: str | None,
    article_lang: str | None = None,
) -> dict:
    """核验 AI 给出的 `quote` / `claim_text` 是否真实锚定在 `article_text` 中。

    返回字典始终包含：
      `quote_verified` (bool), `quote_match_kind` (VERBATIM|TRANSLATION|PARAPHRASE|UNVERIFIED),
      `snippet` / `matched_snippet` (str | None), `raw_quote` (str | None),
      `char_start` (int | None), `char_end` (int | None), `overlap` (float), `reason` (str).
    """
    raw_q = quote if (quote is not None and quote != "") else None
    if not article_text or not article_text.strip():
        return _unverified(raw_q, "empty_article_text")
    q_strip = (quote or "").strip()
    if not q_strip:
        return _unverified(raw_q, "empty_quote")

    art_norm = unicodedata.normalize("NFKC", article_text).translate(_QUOTE_MAP).lower()
    art_nocomma = re.sub(r"(?<=\d),(?=\d{3}\b)", "", art_norm)

    # 先校验 quote 与 claim_text 中的关键数字/年份/百分比是否都在原文出现（拦截篡改数字幻觉）
    q_nums_ok, q_nums = _all_critical_numbers_present(q_strip, art_norm, art_nocomma)
    if not q_nums_ok:
        return _unverified(raw_q, "quote_critical_number_missing_in_article")
    if claim_text and claim_text.strip():
        c_nums_ok, c_nums = _all_critical_numbers_present(claim_text, art_norm, art_nocomma)
        if not c_nums_ok:
            return _unverified(raw_q, "claim_critical_number_missing_in_article")
    else:
        c_nums = []

    q_alnum, _ = _build_alnum_cjk_stream(q_strip)
    min_verbatim_len = 4 if _cjk_ratio(q_strip) >= 0.25 else 6
    if len(q_alnum) < min_verbatim_len:
        return _unverified(raw_q, "quote_too_short")

    # ------------------------------------------------------------ 1) 精确子串匹配
    exact_idx = article_text.find(q_strip)
    if exact_idx >= 0:
        return _verified_result(
            article_text, exact_idx, exact_idx + len(q_strip), raw_q,
            kind="VERBATIM", overlap=1.0, reason="exact_substring",
        )

    # ------------------------------------------------------------ 2) NFKC + 空白/引号规范化子串
    art_ws, art_ws_spans = _build_norm_ws_stream(article_text)
    q_ws, _ = _build_norm_ws_stream(q_strip)
    if q_ws:
        ws_idx = art_ws.find(q_ws)
        if ws_idx >= 0:
            c0 = art_ws_spans[ws_idx][0]
            c1 = art_ws_spans[ws_idx + len(q_ws) - 1][1]
            return _verified_result(
                article_text, c0, c1, raw_q,
                kind="VERBATIM", overlap=1.0, reason="normalized_whitespace_punctuation_span",
            )

    # ------------------------------------------------------------ 3) 剥离全部标点/空白的连续字符流匹配
    art_alnum, art_alnum_spans = _build_alnum_cjk_stream(article_text)
    al_idx = art_alnum.find(q_alnum)
    if al_idx >= 0:
        c0 = art_alnum_spans[al_idx][0]
        c1 = art_alnum_spans[al_idx + len(q_alnum) - 1][1]
        return _verified_result(
            article_text, c0, c1, raw_q,
            kind="VERBATIM", overlap=0.98, reason="normalized_alnum_cjk_span",
        )

    # 处理带省略号（... / …）的同源摘引片段：两端都在同一局部窗口内按序命中
    ellipsis_parts = [p.strip() for p in re.split(r"\.{2,}|…+", q_strip) if len(p.strip()) >= 6]
    if len(ellipsis_parts) >= 2:
        part_streams = [_build_alnum_cjk_stream(p)[0] for p in ellipsis_parts]
        if all(len(ps) >= min_verbatim_len for ps in part_streams):
            cur = 0
            first_al = last_al_end = None
            ok_parts = True
            for ps in part_streams:
                p_idx = art_alnum.find(ps, cur)
                if p_idx < 0:
                    ok_parts = False
                    break
                if first_al is None:
                    first_al = p_idx
                last_al_end = p_idx + len(ps)
                cur = last_al_end
            if ok_parts and first_al is not None and last_al_end is not None:
                c0 = art_alnum_spans[first_al][0]
                c1 = art_alnum_spans[last_al_end - 1][1]
                if c1 - c0 <= max(600, len(q_strip) * 4):
                    return _verified_result(
                        article_text, c0, c1, raw_q,
                        kind="VERBATIM", overlap=0.9, reason="ellipsis_anchored_span",
                    )

    sentences = _sentences_with_spans(article_text)
    if not sentences:
        sentences = [(0, len(article_text), article_text)]

    # 构造 1 句与相邻 2 句的候选窗口
    windows: list[tuple[int, int, str]] = list(sentences)
    for i in range(len(sentences) - 1):
        s0 = sentences[i][0]
        s1 = sentences[i + 1][1]
        if s1 - s0 <= 1200:
            windows.append((s0, s1, article_text[s0:s1]))

    art_lang = _infer_lang(article_text, article_lang)
    q_lang = _infer_lang(q_strip)
    cross_lang = (q_lang != art_lang) and ("zh" in (q_lang, art_lang))

    # ------------------------------------------------------------ 4) 跨语言翻译核验（TRANSLATION）
    if cross_lang:
        combined = q_strip + " " + (claim_text or "")
        all_nums = _extract_critical_numbers(combined)
        ascii_anchors = _extract_ascii_anchors(combined) if q_lang == "zh" else _extract_ascii_anchors(q_strip)

        # 所有英文专名/缩写也必须在原文出现
        for ac in ascii_anchors:
            if ac.lower() not in art_norm:
                return _unverified(raw_q, f"cross_lang_entity_missing:{ac}")

        # 统计双向词表命中项
        active_bilingual: list[tuple[tuple[str, ...], tuple[str, ...]]] = []
        comb_low = combined.lower()
        for zh_terms, en_terms in _BILINGUAL_ANCHORS:
            if q_lang == "zh" and any(z in comb_low for z in zh_terms):
                active_bilingual.append((zh_terms, en_terms))
            elif q_lang == "en" and any(e in comb_low for e in en_terms):
                active_bilingual.append((zh_terms, en_terms))

        best_win = None
        best_score = 0.0
        best_concrete_hits = 0
        best_bilingual_hits = 0

        for w0, w1, wtxt in sentences + windows[len(sentences):]:
            wnorm = unicodedata.normalize("NFKC", wtxt).translate(_QUOTE_MAP).lower()
            wnocomma = re.sub(r"(?<=\d),(?=\d{3}\b)", "", wnorm)
            num_hits = sum(1 for it in all_nums if _number_in_text(it, wnorm, wnocomma))
            ent_hits = sum(1 for ac in ascii_anchors if ac.lower() in wnorm)
            bi_hits = 0
            for zh_terms, en_terms in active_bilingual:
                targets = en_terms if art_lang == "en" else zh_terms
                if any(t in wnorm for t in targets):
                    bi_hits += 1
            concrete = num_hits + ent_hits
            # 优先选单句精确命中（轻微惩罚过长双句窗口）
            length_penalty = 0.05 if (w1 - w0) > 320 else 0.0
            score = concrete * 2.0 + bi_hits * 0.8 - length_penalty
            if score > best_score:
                best_score = score
                best_win = (w0, w1, wtxt)
                best_concrete_hits = concrete
                best_bilingual_hits = bi_hits

        total_concrete = len(all_nums) + len(ascii_anchors)
        if best_win is not None:
            # 硬性锚定要求：
            # 1) 若引文/主张含具体数字或专名缩写，最佳原句窗口必须命中全部（或至少 >=1 且覆盖率 >=0.75）
            # 2) 若不含数字/英文专名，至少命中 >=3 组核心双语语义词才算可锚定翻译，否则视为泛泛改写/未核实
            anchored = False
            if total_concrete >= 1:
                coverage = best_concrete_hits / total_concrete
                if best_concrete_hits >= 1 and coverage >= 0.75 and (
                    best_concrete_hits >= 2 or best_bilingual_hits >= 1
                ):
                    anchored = True
            elif best_bilingual_hits >= 3:
                anchored = True

            if anchored:
                conf = min(0.95, 0.70 + 0.08 * best_concrete_hits + 0.04 * best_bilingual_hits)
                return _verified_result(
                    article_text, best_win[0], best_win[1], raw_q,
                    kind="TRANSLATION", overlap=conf,
                    reason=f"cross_language_anchored(concrete={best_concrete_hits},semantic={best_bilingual_hits})",
                )
            if best_concrete_hits >= 1 or best_bilingual_hits >= 2:
                return _unverified(raw_q, "cross_language_partial_paraphrase",
                                   kind="PARAPHRASE", overlap=0.5)
        return _unverified(raw_q, "cross_language_unverified")

    # ------------------------------------------------------------ 5) 同语言滑窗包含率（VERBATIM vs PARAPHRASE）
    q_words, q_tris = _tokens_and_trigrams(q_strip)
    if not q_words and not q_tris:
        return _unverified(raw_q, "no_meaningful_tokens")

    # 同时检查英文大写专名（若有）是否在原文中存在
    for prop in re.findall(r"\b[A-Z][A-Za-z0-9\-]{2,}\b", q_strip):
        if prop.lower() not in {"the", "and", "for", "with", "from", "this", "that"}:
            if prop.lower() not in art_norm:
                return _unverified(raw_q, f"entity_missing_in_article:{prop}")

    best_overlap = 0.0
    best_span: tuple[int, int] | None = None
    for w0, w1, wtxt in windows:
        w_words, w_tris = _tokens_and_trigrams(wtxt)
        tok_cov = (len(q_words & w_words) / len(q_words)) if q_words else 0.0
        tri_cov = (len(q_tris & w_tris) / len(q_tris)) if q_tris else 0.0
        ov = max(tok_cov, tri_cov) if (q_words and q_tris) else (tok_cov or tri_cov)
        # 若既有词又有三元组，综合两者避免极端短词虚高
        if q_words and q_tris:
            ov = 0.55 * tri_cov + 0.45 * tok_cov
            ov = max(ov, min(tok_cov, tri_cov))
            if tri_cov >= 0.82 or (tok_cov >= 0.85 and tri_cov >= 0.72):
                ov = max(ov, max(tri_cov, tok_cov))
        if ov > best_overlap:
            best_overlap = ov
            best_span = (w0, w1)

    if best_overlap >= 0.82 and best_span is not None:
        return _verified_result(
            article_text, best_span[0], best_span[1], raw_q,
            kind="VERBATIM", overlap=best_overlap, reason="high_overlap_window",
        )
    if best_overlap >= 0.45:
        return _unverified(
            raw_q, "paraphrase_not_verbatim", kind="PARAPHRASE", overlap=best_overlap,
        )
    return _unverified(raw_q, "quote_not_found_in_article", overlap=best_overlap)
