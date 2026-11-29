"""
fingerprint.py — 内容变化检测与重复材料检测。

两种指纹：
  exact_hash  —— 规范化文本的 SHA-256，用于"同一材料"
  simhash     —— 64bit simhash，用于"近似转载/翻译前的近似稿"
  shingle     —— 5-gram Jaccard，作为 simhash 的仲裁与阈值校准依据

注意：翻译稿（中/英双版）在 simhash 下不相似，这是有意为之——
跨语言重复必须靠来源身份（registry）解决，而不是文本指纹。
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass

WS_RE = re.compile(r"\s+")
PUNCT_RE = re.compile(r"[\u3000-\u303f\uff00-\uffef!-/:-@\[-`{-~]+")


def normalize_text(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "")
    t = PUNCT_RE.sub(" ", t)
    t = WS_RE.sub(" ", t)
    return t.strip().lower()


def exact_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def _tokens(text: str, k: int = 5) -> list[str]:
    t = normalize_text(text)
    if len(t) < k:
        return [t] if t else []
    return [t[i:i + k] for i in range(len(t) - k + 1)]


def simhash64(text: str) -> int:
    tokens = _tokens(text)
    if not tokens:
        return 0
    weights = [0] * 64
    for tok in tokens:
        h = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest(), "big")
        for bit in range(64):
            if (h >> bit) & 1:
                weights[bit] += 1
            else:
                weights[bit] -= 1
    out = 0
    for bit in range(64):
        if weights[bit] > 0:
            out |= (1 << bit)
    return out


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def shingle_jaccard(a: str, b: str, k: int = 5) -> float:
    sa, sb = set(_tokens(a, k)), set(_tokens(b, k))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


@dataclass
class DupVerdict:
    is_exact_dup: bool
    simhash_distance: int
    jaccard: float
    verdict: str  # exact | near_dup | similar_topic | distinct
    note: str = ""


def compare(text_a: str, text_b: str, near_threshold: int = 6, jaccard_threshold: float = 0.55) -> DupVerdict:
    if exact_hash(text_a) == exact_hash(text_b) and normalize_text(text_a):
        return DupVerdict(True, 0, 1.0, "exact", "normalized text identical")
    d = hamming(simhash64(text_a), simhash64(text_b))
    j = shingle_jaccard(text_a, text_b)
    if d <= near_threshold and j >= jaccard_threshold:
        return DupVerdict(False, d, round(j, 4), "near_dup",
                          "simhash<=%d and jaccard>=%.2f" % (near_threshold, jaccard_threshold))
    if d <= near_threshold * 2:
        return DupVerdict(False, d, round(j, 4), "similar_topic", "same topic family, not duplicate")
    return DupVerdict(False, d, round(j, 4), "distinct", "")


def content_digest_for_change(text: str) -> dict:
    """变化检测用的稳定摘要（长度 + 精确哈希 + simhash）。"""
    norm = normalize_text(text)
    return {
        "chars": len(norm),
        "exact_hash": hashlib.sha256(norm.encode("utf-8")).hexdigest(),
        "simhash": "%016x" % simhash64(text),
    }
