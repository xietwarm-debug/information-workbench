"""
lang.py —— 语言识别 v2（任务书 §09）

v0.2.0 的问题：`original_language` 只有一个字段，且常见做法是
「feed 的 language 属性 → 覆盖正文识别结果」，导致法语/西语内容被标成 en。

v0.2.1 改为：
- 只看**标题 + 正文开头**（不看 feed 元数据、不看机构国家）；
- 使用脚本分布 + 停用词命中率打分；
- 记录 lang_method（script/stopwords/feed/metadata）与 lang_confidence；
- 无法确定时返回 (None, "UNKNOWN", conf)，**不默认 en**。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SCRIPTS = {
    "han": re.compile(r"[\u4e00-\u9fff]"),
    "kana": re.compile(r"[\u3040-\u30ff]"),
    "hangul": re.compile(r"[\uac00-\ud7af]"),
    "cyrillic": re.compile(r"[\u0400-\u04ff]"),
    "arabic": re.compile(r"[\u0600-\u06ff]"),
    "hebrew": re.compile(r"[\u0590-\u05ff]"),
    "devanagari": re.compile(r"[\u0900-\u097f]"),
    "thai": re.compile(r"[\u0e00-\u0e7f]"),
    "greek": re.compile(r"[\u0370-\u03ff]"),
    "latin": re.compile(r"[A-Za-z]"),
}

# 停用词表（够用即可，用于区分拉丁字母语言）
STOPWORDS = {
    "en": {"the", "of", "and", "to", "in", "for", "on", "with", "is", "are", "that", "by", "as",
           "at", "from", "this", "will", "has", "have", "was", "were", "not", "but"},
    "fr": {"le", "la", "les", "des", "du", "et", "en", "un", "une", "pour", "dans", "sur",
           "par", "avec", "est", "sont", "que", "qui", "au", "aux", "ce", "pas"},
    "de": {"der", "die", "das", "und", "von", "zu", "im", "in", "mit", "für", "auf", "ist",
           "sind", "den", "dem", "des", "nicht", "auch", "werden", "wird"},
    "es": {"el", "la", "los", "las", "de", "del", "y", "en", "un", "una", "para", "por",
           "con", "que", "se", "es", "son", "al", "como", "más", "pero"},
    "pt": {"o", "a", "os", "as", "de", "do", "da", "e", "em", "um", "uma", "para", "por",
           "com", "que", "se", "é", "são", "ao", "como", "mais", "não"},
    "it": {"il", "lo", "la", "gli", "le", "di", "del", "e", "in", "un", "una", "per", "con",
           "che", "si", "è", "sono", "al", "come", "più", "non"},
    "nl": {"de", "het", "een", "van", "en", "in", "op", "voor", "met", "dat", "die", "is",
           "zijn", "niet", "ook", "worden", "wordt"},
    "sv": {"och", "att", "det", "som", "på", "är", "för", "med", "av", "den", "till", "inte"},
    "da": {"og", "at", "det", "som", "på", "er", "for", "med", "af", "den", "til", "ikke"},
    "pl": {"i", "w", "na", "z", "do", "się", "jest", "że", "nie", "oraz", "dla", "od"},
    "tr": {"ve", "bir", "bu", "için", "ile", "olarak", "da", "de", "daha", "gibi", "en"},
    "id": {"dan", "yang", "di", "ke", "dari", "untuk", "dengan", "ini", "itu", "adalah",
           "pada", "tidak"},
}

WORD = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ']{2,}")


@dataclass
class LangResult:
    lang: str | None
    method: str          # script / script+stopwords / stopwords / unknown
    confidence: float
    scores: dict[str, float]

    def as_tuple(self) -> tuple[str | None, str, float]:
        return self.lang, self.method, round(self.confidence, 2)


def detect(text: str, *, title: str = "") -> LangResult:
    sample = ((title or "") + " " + (text or "")[:4000]).strip()
    if not sample:
        return LangResult(None, "unknown", 0.0, {})
    n = max(1, len(sample))
    counts = {k: len(v.findall(sample)) for k, v in SCRIPTS.items()}
    latin_ratio = counts["latin"] / n

    # 1) 非拉丁文字：脚本即语言（置信度高）
    if counts["kana"] > 3:
        return LangResult("ja", "script", min(1.0, counts["kana"] / 20 + 0.5),
                          {"kana": counts["kana"], "han": counts["han"]})
    if counts["hangul"] > 3:
        return LangResult("ko", "script", min(1.0, counts["hangul"] / 20 + 0.5), counts)
    if counts["han"] > 10 and counts["han"] / n > 0.15:
        return LangResult("zh", "script", min(1.0, counts["han"] / n * 2), counts)
    if counts["cyrillic"] > 15:
        return LangResult("ru", "script", min(1.0, counts["cyrillic"] / n * 2), counts)
    if counts["arabic"] > 15:
        return LangResult("ar", "script", min(1.0, counts["arabic"] / n * 2), counts)
    if counts["hebrew"] > 15:
        return LangResult("he", "script", 0.8, counts)
    if counts["devanagari"] > 15:
        return LangResult("hi", "script", 0.8, counts)
    if counts["thai"] > 15:
        return LangResult("th", "script", 0.8, counts)
    if counts["greek"] > 15:
        return LangResult("el", "script", 0.75, counts)

    # 2) 拉丁字母语言：停用词打分
    if latin_ratio < 0.15:
        return LangResult(None, "unknown", 0.2, counts)
    words = [w.lower() for w in WORD.findall(sample)]
    if len(words) < 8:
        return LangResult(None, "unknown", 0.25, {"words": len(words)})
    scores: dict[str, float] = {}
    for lang, sw in STOPWORDS.items():
        hit = sum(1 for w in words if w in sw)
        scores[lang] = hit / len(words)
    best = max(scores, key=scores.get)
    best_score = scores[best]
    second = sorted(scores.values(), reverse=True)[1] if len(scores) > 1 else 0.0
    if best_score < 0.04:
        return LangResult(None, "unknown", 0.3, scores)
    conf = min(1.0, 0.4 + best_score * 4 + max(0.0, best_score - second) * 3)
    return LangResult(best, "stopwords", conf, scores)
