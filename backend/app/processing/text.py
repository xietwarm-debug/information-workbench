"""
text.py —— 文本与 URL 规范化、清洗、语言识别、相似度

这些函数是去重、搜索、AI 输入前置处理的共同基础，必须保持纯函数（便于单测）。
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
                   "utm_id", "gclid", "fbclid", "yclid", "mc_cid", "mc_eid", "spm",
                   "ref", "referrer", "from", "source", "_hsenc", "_hsmi", "igshid"}

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
LATIN_RE = re.compile(r"[A-Za-z]")
CYRILLIC_RE = re.compile(r"[\u0400-\u04ff]")
ARABIC_RE = re.compile(r"[\u0600-\u06ff]")
KANA_RE = re.compile(r"[\u3040-\u30ff]")
HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.I | re.S)
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"[ \t\u00a0\u3000]+")
NL_RE = re.compile(r"\n{3,}")
HTML_ESCAPE = {"&nbsp;": " ", "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"',
               "&#39;": "'", "&apos;": "'", "&mdash;": "—", "&ndash;": "–", "&hellip;": "…"}


def canonical_url(url: str) -> str:
    """去掉跟踪参数、锚点、末尾斜杠，统一小写 host，用于精确去重"""
    if not url:
        return ""
    try:
        p = urlparse(url.strip())
    except ValueError:
        return url.strip()
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=False)
         if k.lower() not in TRACKING_PARAMS]
    path = re.sub(r"/+$", "", p.path or "/")
    netloc = p.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    return urlunparse((p.scheme.lower() or "https", netloc, path, "", urlencode(q), ""))


def clean_html_text(html: str) -> str:
    if not html:
        return ""
    s = SCRIPT_STYLE_RE.sub(" ", html)
    s = TAG_RE.sub(" ", s)
    for k, v in HTML_ESCAPE.items():
        s = s.replace(k, v)
    s = unicodedata.normalize("NFKC", s)
    s = WS_RE.sub(" ", s)
    return NL_RE.sub("\n\n", s).strip()


def sanitize_html(html: str) -> str:
    """极简白名单清洗：去掉脚本/样式/事件属性/iframe，保留基本排版标签"""
    if not html:
        return ""
    s = SCRIPT_STYLE_RE.sub("", html)
    s = re.sub(r"<iframe[^>]*>.*?</iframe>", "", s, flags=re.I | re.S)
    s = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", s, flags=re.I)
    s = re.sub(r"javascript:", "", s, flags=re.I)
    return s


def detect_language(text: str) -> str | None:
    """粗粒度语言识别（足够用于筛选与展示，不追求学术精度）"""
    if not text:
        return None
    sample = text[:2000]
    counts = {
        "zh": len(CJK_RE.findall(sample)),
        "ja": len(KANA_RE.findall(sample)),
        "ko": len(HANGUL_RE.findall(sample)),
        "ru": len(CYRILLIC_RE.findall(sample)),
        "ar": len(ARABIC_RE.findall(sample)),
        "en": len(LATIN_RE.findall(sample)),
    }
    if counts["ja"] > 3:
        return "ja"
    if counts["ko"] > 3:
        return "ko"
    if counts["zh"] > max(3, counts["en"] // 4):
        return "zh"
    if counts["ru"] > 10:
        return "ru"
    if counts["ar"] > 10:
        return "ar"
    if counts["en"] > 10:
        return "en"
    return None


def content_hash(title: str, body: str, published_iso: str | None = None) -> str:
    """内容指纹：标题 + 正文前 4000 字（+ 发布时间）。
    不含 +published 时更利于识别"同一内容被重新发布"。"""
    base = "|".join([normalize_for_hash(title), normalize_for_hash(body[:4000])])
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def normalize_for_hash(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"[\s\u200b-\u200d\ufeff]+", "", s)
    s = re.sub(r"[“”\"'‘’·•,，。.、;；:：!！?？()（）\[\]【】<>《》-]", "", s)
    return s


def sim_ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, normalize_for_hash(a)[:400],
                           normalize_for_hash(b)[:400]).ratio()


def first_sentence(text: str, max_len: int = 220) -> str:
    t = (text or "").strip()
    if not t:
        return ""
    m = re.split(r"(?<=[。！？.!?])\s+", t, maxsplit=1)
    s = m[0] if m else t
    return (s[:max_len] + "…") if len(s) > max_len else s


# ---------------------------------------------------------------------------
# v0.2.1 新增：正文质量评估、样板清洗、JSON-LD、readability 兜底、PDF 文本
# 说明：以上函数保持原样不动（有外部依赖的签名），以下全部为新增函数。
# ---------------------------------------------------------------------------

SENT_PUNCT_RE = re.compile(r"[。！？!?；;]|\.\s|\n")
CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")

# 样板/噪音行（Cookie、订阅、分享、推荐、导航、版权……）
BOILERPLATE_RES = tuple(re.compile(p, re.I) for p in (
    r"^(we use cookies|this (web)?site uses cookies|cookie (settings|policy|notice|preferences))",
    r"^(accept (all )?cookies|reject (all )?cookies|manage (cookies|preferences|consent))",
    r"^(by (continuing to )?(use|browse)|by clicking)",
    r"^(subscribe( now)?|sign up( for)?|join our newsletter|get the newsletter|newsletter)",
    r"^(share( this)?( article| story| post)?|share on|post on (x|twitter|facebook|linkedin)|"
    r"tweet|pin it|copy link)",
    r"^(related( articles?| reading| stories| content)?|recommended( for you| reading)?|"
    r"read (more|next)|see also|you (may|might) also (like|enjoy)|more from|"
    r"trending|most (read|popular)|popular now|editor'?s? picks?)\b",
    r"^(相关阅读|相关文章|延伸阅读|推荐阅读|热门文章|热门推荐|更多阅读|猜你喜欢|上一篇|下一篇)",
    r"^(分享到|分享|转发|扫一扫|关注我们|订阅|立即订阅|点击订阅|返回顶部|打印本页|收藏)",
    r"^(skip to (main )?content|skip navigation|back to top|jump to navigation|"
    r"toggle navigation|open menu|close menu|main menu)",
    r"^(print|email|download pdf|listen to this article|font size)\b",
    r"^(all rights reserved|©|copyright |\(c\) \d{4}|版权所有|免责声明)",
    r"^(follow us|advertisement|sponsored( content)?|paid (post|content)|ad\b)",
    r"^(image|figure|photo|source|credit)s?:",
    r"^(阅读全文|阅读原文|查看全文|view (full|original)|read the full (story|article))",
))

# 打分类关键词（readability 兜底用）
NEGATIVE_ATTR_RE = re.compile(
    r"(cookie|consent|gdpr|banner|advert|adsense|ad-slot|sponsor|promo|related|share|"
    r"sharing|social|newsletter|subscribe|signup|sidebar|aside|comment|breadcrumb|nav|"
    r"navbar|menu|popup|modal|overlay|toolbar|pagination|pager|footer|header|masthead|"
    r"logo|search|skip|tag-?list|tags|byline|author-?bio|outbrain|taboola|recommend|"
    r"cookie-?banner|global-?nav|utility|promo-?box|widget|cta|subscribe-?box)", re.I)
POSITIVE_ATTR_RE = re.compile(
    r"(article|content|entry|post|body|story|main|text|prose|markdown|chapter|"
    r"rich-?text|blog|detail|paragraph|transcript)", re.I)


def link_density(text: str) -> float:
    """粗略链接字符占比：http(s):// URL 与 markdown 链接占全文比例。
    纯文本正文里链接很少；导航/链接列表页会很高。"""
    t = text or ""
    if not t:
        return 0.0
    link_chars = 0
    for m in re.finditer(r"https?://\S+|www\.\S+", t):
        link_chars += len(m.group(0))
    for m in re.finditer(r"\[[^\]\n]{0,120}\]\(([^)\n]{0,300})\)", t):
        link_chars += len(m.group(0))
    return min(1.0, link_chars / max(1, len(t)))


def strip_boilerplate(text: str) -> str:
    """删除 Cookie 提示 / 订阅 / 分享 / 相关阅读 / 导航 / 版权 等样板行，保留段落与小标题。"""
    from .readability import is_template_only
    if not text or is_template_only(text):
        return ""
    kept: list[str] = []
    seen: set[str] = set()
    for raw in text.replace("\r", "\n").split("\n"):
        line = WS_RE.sub(" ", raw).strip()
        if not line:
            if kept and kept[-1] != "":
                kept.append("")
            continue
        if len(line) <= 1:
            continue
        if any(rx.search(line) for rx in BOILERPLATE_RES):
            continue
        # 纯分隔符/纯符号行
        if re.fullmatch(r"[\s\W_]{1,12}", line):
            continue
        # 全是导航符号分隔的菜单行：A › B › C / A | B | C
        if len(re.findall(r"[›»/|•·：:]\s", line)) >= 3 and len(line) < 160:
            continue
        key = line.lower()
        if key in seen:
            continue
        seen.add(key)
        kept.append(line)
    out = "\n".join(kept)
    out = NL_RE.sub("\n\n", out)
    return out.strip()


METADATA_LINE_RE = re.compile(
    r"^(\d{4}\s*[-:/]\s*\d{1,2}|year\s*:|published\s*:|cite\b|download\b|view\b|"
    r"submitted on|last (modification|updated)|doi\s*:|authors?\s*[/:]|creators?\b|"
    r"license\b|issn\b|isbn\b|volume\s+\d|vol\.\s*\d|pp\.\s*\d|citation\s*:|"
    r"keywords?\s*:|tags?\s*:|categories\s*:|share\b|permalink|print\b)", re.I)


def metadata_heavy(text: str) -> tuple[bool, float]:
    """正文是否其实是"论文/数据集落地页的元数据"（Year/Cite/Download/Submitted on…）。

    这类文本长度常常刚过 200 字但并没有真正的正文，必须判 partial 而不是 ok。
    """
    lines = [ln.strip() for ln in (text or "").split("\n") if ln.strip()]
    if not lines:
        return False, 0.0
    hit_chars = sum(len(ln) for ln in lines if len(ln) <= 120 and METADATA_LINE_RE.search(ln))
    share = hit_chars / max(1, sum(len(ln) for ln in lines))
    hits = sum(1 for ln in lines if len(ln) <= 120 and METADATA_LINE_RE.search(ln))
    return (hits >= 3 and share >= 0.3), round(share, 3)


ATTACHMENT_RE = re.compile(
    r"((pdf|ms excel|ms word|ms powerpoint|odt|ods|odp|csv|html)\s*,\s*[\d.]+\s*(kb|mb)"
    r"|this file may not be suitable for users of assistive technology"
    r"|see all updates|applies to england|applies to scotland|attachments?\b"
    r"|download (the )?(file|document)s?\b)", re.I)


def landing_page_heavy(text: str, max_chars: int = 1500) -> int:
    """附件落地页特征计数（"Documents / PDF, 6.2MB / This file may not be suitable…"）。

    gov.uk 这类 publication/data 页本身只有元数据 + 附件清单，真正全文在附件里。
    这类页面即使抓到 300–1500 字也**不是**文章全文，不能判 ok。
    """
    t = text or ""
    if len(t) > max_chars:
        return 0
    return len(ATTACHMENT_RE.findall(t))


def quality_ok(text: str, min_chars: int = 200, max_link_density: float = 0.35,
               max_boilerplate_ratio: float = 0.5) -> tuple[bool, list[str]]:
    """判断"这真的是正文吗"——不只看字符数。

    规则（任一不满足即不通过，reasons 里给出原因）：
    1) 长度 ≥ min_chars（默认 200，任务书要求"<200 字判 partial"）；
    2) 链接密度 ≤ max_link_density（剔除导航/链接列表）；
    3) 不是"碎片化短行列表"（短行占比 ≥80% 且行均长 <30）；
    4) 有句子结构（句末标点密度合理）；
    5) 样板行占比 ≤ max_boilerplate_ratio，重复行不过多。
    """
    reasons: list[str] = []
    t = (text or "").strip()
    if not t:
        return False, ["正文为空"]
    n = len(t)
    if n < min_chars:
        reasons.append("正文过短(%d<%d字)" % (n, min_chars))
    ld = link_density(t)
    if ld > max_link_density:
        reasons.append("链接密度过高(%.2f>%.2f)" % (ld, max_link_density))
    lines = [ln.strip() for ln in t.split("\n") if ln.strip()]
    nlines = len(lines) or 1
    avg = sum(len(ln) for ln in lines) / nlines
    short_ratio = sum(1 for ln in lines if len(ln) < 20) / nlines
    if nlines >= 8 and short_ratio >= 0.8 and avg < 30:
        reasons.append("碎片化内容(短行占比%.0f%%，行均%d字)" % (short_ratio * 100, avg))
    sent = len(SENT_PUNCT_RE.findall(t))
    if n >= min_chars and sent < max(1, n // 1000):
        reasons.append("缺少句子结构(句末标点%d个)" % sent)
    if lines:
        boiler = sum(1 for ln in lines if any(rx.search(ln) for rx in BOILERPLATE_RES))
        if boiler / nlines > max_boilerplate_ratio:
            reasons.append("样板行过多(%d/%d)" % (boiler, nlines))
        dup = 1.0 - len(set(ln.lower() for ln in lines)) / nlines
        if nlines >= 10 and dup > 0.4:
            reasons.append("重复行过多(%.0f%%)" % (dup * 100))
    meta_heavy, meta_share = metadata_heavy(t)
    if meta_heavy:
        reasons.append("正文识别不准(元数据行占比%.0f%%)" % (meta_share * 100))
    if landing_page_heavy(t) >= 2:
        reasons.append("附件落地页(仅元数据+附件清单，正文在附件里)")
    return (not reasons), reasons


def text_paragraphs(text: str) -> int:
    """段落数（>=2 视为"有结构的多段正文"）"""
    return len([ln for ln in (text or "").split("\n") if len(ln.strip()) >= 40])


PAYWALL_TEXT_MARKERS = ("subscribe to read", "subscribers only", "subscriber-only",
                        "this content is for subscribers", "purchase this article",
                        "for subscribers only", "to continue reading, subscribe",
                        "登录后阅读", "付费阅读", "订阅后可见", "订阅后可读")
AUTH_TEXT_MARKERS = ("sign in to continue", "log in to continue",
                     "sign in to your account to continue", "请先登录", "需要登录后")
CAPTCHA_TEXT_MARKERS = ("verify you are human", "are you a robot",
                        "enable javascript and cookies to continue",
                        "checking your browser", "just a moment...",
                        "please complete the security check")
BLOCK_TITLE_MARKERS = ("just a moment", "access denied", "403 forbidden", "attention required",
                       "are you a robot", "security check", "captcha")


def detect_access_barrier(html: str) -> str | None:
    """登录/付费/验证码标记探测。命中即应跳过（不绕过），返回类型标识。

    精度优先：只看**可见文本**（不扫 <script>），并要求"页面本身很短"或标题即阻断页，
    避免把正文里偶尔出现的安全提示词误判成整页被拦。
    """
    if not html:
        return None
    try:
        visible = clean_html_text(html)
    except Exception:  # noqa: BLE001
        visible = ""
    low = visible.lower()
    m = re.search(r"<title[^>]*>(.*?)</title>", html[:60000], re.I | re.S)
    title = clean_html_text(m.group(1)).lower() if m else ""
    vis_len = len(visible)

    # 结构化付费墙声明（最可靠）
    if re.search(r'"isAccessibleForFree"\s*:\s*(false|"false")', html[:400000], re.I):
        return "paywall"
    # 标题即阻断页
    if any(t in title for t in BLOCK_TITLE_MARKERS) and vis_len < 4000:
        return "captcha"
    # 可见文本里的付费墙/登录提示，且页面本身没有实质正文
    if any(mk in low for mk in PAYWALL_TEXT_MARKERS) and vis_len < 4000:
        return "paywall"
    if any(mk in low for mk in AUTH_TEXT_MARKERS) and vis_len < 3000:
        return "auth"
    if any(mk in low for mk in CAPTCHA_TEXT_MARKERS) and vis_len < 3000:
        return "captcha"
    return None


def parse_jsonld(html: str) -> dict:
    """解析页面里的 JSON-LD（schema.org），取 Article 家族的结构化字段。"""
    import json as _json
    out: dict = {}
    if not html:
        return out
    blocks = re.findall(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
                        html, re.I | re.S)
    wanted = ("article", "newsarticle", "blogposting", "scholarlyarticle", "report",
              "techarticle", "webpage", "liveblogposting", "analysisnewsarticle")
    found: list[dict] = []

    def _walk(node) -> None:
        if isinstance(node, list):
            for x in node:
                _walk(x)
            return
        if not isinstance(node, dict):
            return
        found.append(node)
        for key in ("@graph", "mainEntity", "hasPart", "itemListElement"):
            if key in node:
                _walk(node[key])

    for raw in blocks[:20]:
        txt = raw.strip()
        if not txt:
            continue
        txt = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", txt)
        try:
            _walk(_json.loads(txt))
        except Exception:  # noqa: BLE001  坏的 JSON-LD 很常见，跳过即可
            continue
    for node in found:
        t = node.get("@type") or node.get("type") or ""
        types = [t] if isinstance(t, str) else [str(x) for x in (t or [])]
        if not any(str(x).lower() in wanted for x in types):
            continue
        body = node.get("articleBody") or node.get("text") or ""
        if isinstance(body, str) and len(clean_html_text(body)) > len(out.get("body", "")):
            out["body"] = clean_html_text(body)
            out["body_kind"] = "articleBody"
        desc = node.get("description")
        if isinstance(desc, str) and len(desc) > len(out.get("description", "")):
            out["description"] = clean_html_text(desc)
        for src, dst in (("headline", "title"), ("name", "title"),
                         ("datePublished", "published"), ("inLanguage", "lang")):
            v = node.get(src)
            if isinstance(v, str) and v.strip() and not out.get(dst):
                out[dst] = clean_html_text(v)[:400]
    return out


def _prune_dom(soup) -> None:  # noqa: ANN001
    """去掉脚本/样式/表单/导航/页脚/侧栏/广告/cookie 容器等噪音节点（就地修改）"""
    for tag in ("script", "style", "noscript", "iframe", "svg", "form", "button",
                "input", "select", "textarea", "canvas", "video", "audio", "nav",
                "footer", "aside", "header", "template"):
        for el in soup.find_all(tag):
            el.decompose()
    # class/id 命中噪音关键词的容器（但同时像正文容器的保留）
    for el in soup.find_all(True):
        try:
            attr = " ".join(el.get("class") or []) + " " + (el.get("id") or "")
        except Exception:  # noqa: BLE001  已 decompose 的节点
            continue
        if not attr.strip():
            continue
        if NEGATIVE_ATTR_RE.search(attr) and not POSITIVE_ATTR_RE.search(attr):
            try:
                el.decompose()
            except Exception:  # noqa: BLE001
                pass


def _is_link_list(el) -> bool:  # noqa: ANN001
    """节点是不是"几乎全是链接"的列表项/段落"""
    txt = el.get_text(" ", strip=True)
    if not txt:
        return True
    a_txt = " ".join(a.get_text(" ", strip=True) for a in el.find_all("a"))
    return len(a_txt) >= max(1, int(len(txt) * 0.8))


def readability_extract(html: str, url: str | None = None,
                        min_chars: int = 150) -> tuple[str, dict]:
    """自写 readability 兜底：bs4 对容器打分（段落密度/链接密度/class 关键词）后取正文。

    返回 (纯文本, 诊断信息)。文本已做样板清洗，但未做质量判定（由 quality_ok 判）。
    """
    from bs4 import BeautifulSoup
    meta: dict = {"candidates": 0}
    if not html:
        return "", meta
    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:  # noqa: BLE001
        try:
            soup = BeautifulSoup(html, "html.parser")
        except Exception:  # noqa: BLE001
            return "", meta
    _prune_dom(soup)
    scores: dict[int, float] = {}
    nodes: dict[int, object] = {}
    blocks = soup.find_all(["p", "pre", "blockquote", "h2", "h3", "h4", "li", "td", "div"])
    for el in blocks:
        txt = el.get_text(" ", strip=True)
        n = len(txt)
        if n < 25:
            continue
        if el.name in ("li", "td") and n < 60:
            continue
        if el.name == "div" and el.find(["p", "div", "li", "h2", "h3"]) is not None:
            continue          # 只给"叶子"块计分，避免父容器重复计分
        if _is_link_list(el):
            continue
        base = 1.0 + min(n / 100.0, 3.0) + txt.count("，") + txt.count(",")
        link_pen = 1.0 - min(1.0, 2.0 * link_density(txt))
        score = base * link_pen
        # 向上传播：父 / 祖父
        cur, weight = el, 1.0
        for _lvl in range(3):
            cur = cur.parent
            if cur is None or getattr(cur, "name", None) in (None, "[document]"):
                break
            key = id(cur)
            nodes.setdefault(key, cur)
            scores[key] = scores.get(key, 0.0) + score * weight
            weight /= 2.0
    if not scores:
        return "", meta
    # class/id 关键词加减分
    for key, node in nodes.items():
        attr = " ".join(node.get("class") or []) + " " + (node.get("id") or "")
        if not attr.strip():
            continue
        if POSITIVE_ATTR_RE.search(attr):
            scores[key] += 25.0
        if NEGATIVE_ATTR_RE.search(attr):
            scores[key] -= 25.0
    meta["candidates"] = len(scores)
    best_key = max(scores, key=lambda k: scores[k])
    best = nodes[best_key]
    best_score = scores[best_key]
    meta.update(score=round(best_score, 1), tag=getattr(best, "name", ""),
                attr=(" ".join(best.get("class") or []) or (best.get("id") or ""))[:80])
    # 合并"同父兄弟"里得分够高的块（常见于一段一段拆开的正文）
    group = [best]
    parent = best.parent
    if parent is not None:
        for sib in parent.find_all(recursive=False):
            if sib is best:
                continue
            sib_score = scores.get(id(sib), 0.0)
            same_class = bool(set(sib.get("class") or []) & set(best.get("class") or []))
            if sib_score >= max(10.0, best_score * 0.25) or (
                    same_class and len(sib.get_text(" ", strip=True)) > 120):
                group.append(sib)
    lines: list[str] = []
    last = ""
    for node in group:
        chunks = node.find_all(["h2", "h3", "h4", "p", "pre", "blockquote", "li", "dd", "td", "th"])
        if not chunks:
            chunks = [node]
        for el in chunks:
            if el.find(["p", "li", "h2", "h3", "h4"]) is not None:
                continue
            txt = WS_RE.sub(" ", el.get_text(" ", strip=True)).strip()
            if len(txt) < 20 and el.name not in ("h2", "h3", "h4"):
                continue
            if _is_link_list(el):
                continue
            if txt and txt != last:
                lines.append(txt)
                last = txt
    text = strip_boilerplate("\n\n".join(lines))
    meta["chars"] = len(text)
    if len(text) < min_chars:
        return text, meta
    return text, meta


CONTAINER_SELECTORS = ("article", "main", '[role="main"]', ".article-body", ".post-content",
                       ".entry-content", ".article__body", "#content", ".content-body")


def structured_container_text(html: str, selectors: tuple[str, ...] = CONTAINER_SELECTORS,
                              min_line_chars: int = 20) -> tuple[str, str]:
    """从 <article>/<main> 等结构化容器取正文（先去噪、再按段落取，避免把导航算进正文）。

    返回 (文本, 命中的选择器)。没有容器时返回 ("", "")。
    """
    if not html:
        return "", ""
    from bs4 import BeautifulSoup
    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:  # noqa: BLE001
        return "", ""
    _prune_dom(soup)
    for sel in selectors:
        nodes = soup.select(sel)
        if not nodes:
            continue
        best_lines: list[str] = []
        for node in nodes[:3]:
            lines: list[str] = []
            last = ""
            chunks = node.find_all(["h2", "h3", "h4", "p", "pre", "blockquote", "li", "dd",
                                    "td", "th"])
            if not chunks:
                chunks = [node]
            for el in chunks:
                if el.find(["p", "li", "h2", "h3", "h4"]) is not None:
                    continue
                txt = WS_RE.sub(" ", el.get_text(" ", strip=True)).strip()
                if len(txt) < min_line_chars and el.name not in ("h2", "h3", "h4"):
                    continue
                if _is_link_list(el):
                    continue
                if txt and txt != last:
                    lines.append(txt)
                    last = txt
            if len("\n\n".join(lines)) > len("\n\n".join(best_lines)):
                best_lines = lines
        text = strip_boilerplate("\n\n".join(best_lines))
        if text:
            return text, sel
    return "", ""


def page_diagnose(html: str) -> dict:
    """页面级结构诊断（用于把"外部不可达"与"我们的代码问题"分开记录）。"""
    d: dict = {}
    if not html:
        return {"empty": True}
    low = html[:400000].lower()
    d["bytes"] = len(html)
    d["barrier"] = detect_access_barrier(html)
    d["jsonld"] = bool(re.search(r'application/ld\+json', low))
    d["has_article_tag"] = "<article" in low
    d["has_main_tag"] = "<main" in low
    d["script_count"] = low.count("<script")
    d["noscript"] = "enable javascript" in low or "javascript is required" in low
    # 粗略估计"JS 空壳"：div 很多但可见文本很少
    try:
        body = clean_html_text(html)
    except Exception:  # noqa: BLE001
        body = ""
    d["text_chars"] = len(body)
    d["text_ratio"] = round(len(body) / max(1, len(html)), 4)
    d["js_shell"] = bool(d["script_count"] >= 12 and d["text_chars"] < 1200)
    # JS 渲染特征：HTML 很大但可见文本占比极低，或容器存在却几乎没正文（正文由 XHR 注入）
    d["js_likely"] = bool(d["script_count"] >= 15 and d["text_ratio"] < 0.15)
    d["pdf"] = low.lstrip()[:5] == "%pdf-" or "application/pdf" in low[:2000]
    return d


def pdf_backend() -> str | None:
    """探测环境里可用的 PDF 文本提取后端（pypdf / pdfminer / pdftotext 任一）。"""
    for mod, name in (("pypdf", "pypdf"), ("PyPDF2", "pypdf"), ("pdfminer", "pdfminer")):
        try:
            __import__(mod)
            return name
        except Exception:  # noqa: BLE001
            continue
    import shutil
    if shutil.which("pdftotext"):
        return "pdftotext"
    return None


def extract_pdf_text(data: bytes, max_bytes: int = 20 * 1024 * 1024,
                    timeout_s: int = 60, max_pages: int = 300) -> tuple[str, str]:
    """PDF 文本提取（≤max_bytes、≤timeout_s）。返回 (文本, 说明)；不支持时说明以 unsupported 开头。"""
    if not data:
        return "", "pdf: 空文件"
    if len(data) > max_bytes:
        return "", "pdf: 超过 %dMB 上限(%d bytes)" % (max_bytes // 1024 // 1024, len(data))
    backend = pdf_backend()
    if backend is None:
        return "", "unsupported: 环境无 pypdf/pdfminer/pdftotext，跳过 PDF 提取"
    if not data.lstrip()[:4].startswith(b"%PDF"):
        return "", "pdf: 内容不是 PDF 头，按非 PDF 处理"

    def _run() -> tuple[str, str]:
        import io
        if backend == "pypdf":
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            if getattr(reader, "is_encrypted", False):
                try:
                    reader.decrypt("")
                except Exception:  # noqa: BLE001
                    return "", "pdf: 加密/受保护，未破解（合规跳过）"
            parts = []
            for i, page in enumerate(reader.pages):
                if i >= max_pages:
                    break
                try:
                    parts.append(page.extract_text() or "")
                except Exception:  # noqa: BLE001
                    continue
            return "\n\n".join(p.strip() for p in parts if p.strip()), "pdf: pypdf"
        if backend == "pdfminer":
            from pdfminer.high_level import extract_text
            return extract_text(io.BytesIO(data), maxpages=max_pages), "pdf: pdfminer"
        import subprocess
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as fh:
            fh.write(data)
            path = fh.name
        try:
            r = subprocess.run(["pdftotext", "-q", path, "-"], capture_output=True,
                               timeout=max(5, timeout_s))
            return r.stdout.decode("utf-8", "replace"), "pdf: pdftotext"
        finally:
            import os
            try:
                os.unlink(path)
            except OSError:
                pass

    from concurrent.futures import ThreadPoolExecutor
    from concurrent.futures import TimeoutError as _FTimeout
    pool = ThreadPoolExecutor(max_workers=1)
    fut = pool.submit(_run)
    try:
        text, note = fut.result(timeout=timeout_s)
    except _FTimeout:
        pool.shutdown(wait=False)
        return "", "pdf: 解析超时(>%ds)" % timeout_s
    except Exception as e:  # noqa: BLE001
        pool.shutdown(wait=False)
        return "", "pdf: 解析异常 %s" % str(e)[:120]
    pool.shutdown(wait=False)
    text = strip_boilerplate(text)
    return text, note


def guess_meta(html: str) -> dict:
    """从 HTML 头部抓取 og/meta 信息（正文提取失败时的兜底）"""
    out: dict[str, str] = {}
    if not html:
        return out
    head = html[:60000]
    for prop, key in (("og:title", "title"), ("og:description", "description"),
                      ("article:published_time", "published"),
                      ("og:url", "url"), ("og:site_name", "site")):
        m = re.search(r'<meta[^>]+(?:property|name)=["\']%s["\'][^>]+content=["\']([^"\']+)'
                      % re.escape(prop), head, re.I)
        if m:
            out[key] = clean_html_text(m.group(1))
    m = re.search(r"<title[^>]*>(.*?)</title>", head, re.I | re.S)
    if m and "title" not in out:
        out["title"] = clean_html_text(m.group(1))
    m = re.search(r"<html[^>]+lang=[\"']([a-zA-Z-]{2,10})", head, re.I)
    if m:
        out["lang"] = m.group(1)[:2].lower()
    return out
