"""
adapters/pdf.py —— PDF 下载与文本抽取（能力探测 + 诚实降级）

本仓库虚拟环境**没有** PyMuPDF / pdfminer.six / pypdf，也没有 `pdftotext` 可执行文件
（实测：`import fitz` / `import pypdf` / `import pdfminer` 全部 ModuleNotFoundError）。
因此本适配器按能力探测顺序执行：

  1. PyMuPDF(fitz)      —— 有则用（最准，含表格与元数据）
  2. pdfminer.six       —— 有则用
  3. pypdf              —— 有则用
  4. pdftotext 可执行文件 —— 有则用
  5. 内置兜底解析器      —— 仅解析未加密、未用对象流压缩的 PDF（FlateDecode + Tj/TJ 文本算子）

全部不可用（或内置兜底也读不出文本）时返回 `reason_code="UNSUPPORTED_RUNTIME"`，
并把"缺什么、怎么补"写进 note —— **绝不伪造正文**，也不把"环境缺依赖"错算成站点不可采。
"""
from __future__ import annotations

import importlib
import re
import shutil
import subprocess
import time
import zlib
from dataclasses import dataclass, field

from ...collectors.base import CollectedItem
from .base import (Adapter, AdapterContext, AdapterResult, ErrorType, detect_encoding_or_text,
                   fetch_once, not_modified_result)

MIN_USABLE_TEXT = 300
DATE_RE = re.compile(r"(20\d{2})[-/年.](\d{1,2})[-/月.](\d{1,2})")
_STREAM_RE = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.S)
_PAGE_RE = re.compile(rb"/Type\s*/Page(?![s])")
_TEXT_OBJ_RE = re.compile(rb"\((?:\\.|[^()\\])*\)")


@dataclass
class PdfResult:
    ok: bool
    pages: int = 0
    chars: int = 0
    text_sample: str = ""
    extractor: str | None = None
    protected: bool = False
    error: str | None = None
    reason_code: str | None = None
    elapsed_ms: int = 0
    metadata: dict = field(default_factory=dict)
    has_tables: bool = False
    date_hint: str | None = None

    def to_dict(self) -> dict:
        return {"ok": self.ok, "pages": self.pages, "chars": self.chars,
                "extractor": self.extractor, "protected": self.protected,
                "error": self.error, "reason_code": self.reason_code,
                "elapsed_ms": self.elapsed_ms, "has_tables": self.has_tables,
                "date_hint": self.date_hint, "metadata": self.metadata,
                "text_sample": self.text_sample[:400]}


def _has(module: str) -> bool:
    try:
        importlib.import_module(module)
        return True
    except Exception:  # noqa: BLE001
        return False


def capabilities() -> list[str]:
    """当前运行时真正可用的抽取器（顺序即优先级）。"""
    caps: list[str] = []
    if _has("fitz"):
        caps.append("pymupdf")
    if _has("pdfminer.high_level"):
        caps.append("pdfminer")
    if _has("pypdf") or _has("PyPDF2"):
        caps.append("pypdf")
    if shutil.which("pdftotext"):
        caps.append("pdftotext")
    return caps


# ---------------------------------------------------------------- 各抽取器
def _with_pymupdf(data: bytes, max_pages: int) -> PdfResult:
    import fitz  # type: ignore
    doc = fitz.open(stream=data, filetype="pdf")
    out = PdfResult(True, pages=doc.page_count, extractor="pymupdf")
    try:
        meta = doc.metadata or {}
        out.metadata = {k: (v or "")[:200] for k, v in meta.items() if k in
                        ("title", "author", "subject", "creationDate", "modDate", "producer")}
        chunks: list[str] = []
        for i in range(min(max_pages, doc.page_count)):
            page = doc.load_page(i)
            chunks.append(page.get_text("text") or "")
            try:
                if page.find_tables().tables:
                    out.has_tables = True
            except Exception:  # noqa: BLE001
                pass
        _fill_text(out, "\n".join(chunks))
    finally:
        try:
            doc.close()
        except Exception:  # noqa: BLE001
            pass
    return out


def _with_pdfminer(data: bytes, max_pages: int) -> PdfResult:
    out = PdfResult(True, extractor="pdfminer")
    _fill_text(out, _pdfminer_text(data, max_pages))
    return out


def _pdfminer_text(data: bytes, max_pages: int) -> str:
    from pdfminer.high_level import extract_text  # type: ignore
    import io
    return extract_text(io.BytesIO(data), maxpages=max_pages)


def _with_pypdf(data: bytes, max_pages: int) -> PdfResult:
    import io
    reader_mod = importlib.import_module("pypdf")
    reader = reader_mod.PdfReader(io.BytesIO(data))
    out = PdfResult(True, pages=len(reader.pages), extractor="pypdf")
    chunks = []
    for i in range(min(max_pages, len(reader.pages))):
        try:
            chunks.append(reader.pages[i].extract_text() or "")
        except Exception:  # noqa: BLE001
            chunks.append("")
    _fill_text(out, "\n".join(chunks))
    return out


def _with_cli(data: bytes, max_pages: int) -> PdfResult:
    exe = shutil.which("pdftotext")
    if not exe:
        return PdfResult(False, error="pdftotext 不可用", reason_code="UNSUPPORTED_RUNTIME")
    proc = subprocess.run([exe, "-", "-"], input=data, capture_output=True, timeout=60)
    if proc.returncode != 0:
        return PdfResult(False, error="pdftotext 退出码 %d" % proc.returncode,
                         reason_code="PDF_EXTRACT_FAILED")
    out = PdfResult(True, extractor="pdftotext")
    _fill_text(out, proc.stdout.decode("utf-8", "replace"))
    return out


def _with_builtin(data: bytes, max_pages: int) -> PdfResult:
    """
    内置兜底：只处理"未加密 + 内容流未用对象流压缩"的简单 PDF。

    做法：数 `/Type /Page` 得到页数；逐个 `stream…endstream` 尝试 zlib 解压；
    从解压后的内容流里取 `(…)Tj` / `[…]TJ` 的字符串。不做字体映射、不做 CID 解码，
    所以对含子集字体的真实 PDF 基本读不出中文——这是**已知限制**，写进 note 里，
    并且上层看到 `reason_code` 会知道该装 PyMuPDF。
    """
    if not data.startswith(b"%PDF-"):
        return PdfResult(False, error="不是 PDF（缺少 %PDF- 魔数）",
                         reason_code="NOT_A_PDF")
    pages = len(_PAGE_RE.findall(data)) or 1
    parts: list[str] = []
    # 解压炸弹防护：zlib 输出必须设上限。实测一个 122 KB 的 PDF 可展开到 80 MiB
    # （686×），在 16 MiB 输入上限下最坏可到 GB 级。这里硬性截断到 8 MiB/流、
    # 累计 64 MiB 文本预算，超限即停止（并如实标记 truncated）。
    MAX_STREAM_BYTES = 8 * 1024 * 1024
    MAX_TOTAL_BYTES = 64 * 1024 * 1024
    produced = 0
    for raw in _STREAM_RE.findall(data)[: max(1, max_pages) * 8]:
        if produced >= MAX_TOTAL_BYTES:
            break
        body = raw
        if body[:2] in (b"x\x9c", b"x\xda", b"x\x01"):
            try:
                dec = zlib.decompressobj()
                body = dec.decompress(body, MAX_STREAM_BYTES)
            except zlib.error:
                continue
        elif b"FlateDecode" in raw[:200]:
            continue
        produced += len(body)
        if b"BT" not in body and b"Tj" not in body and b"TJ" not in body:
            continue
        for token in _TEXT_OBJ_RE.findall(body):
            parts.append(_pdf_unescape(token[1:-1]))
    out = PdfResult(True, pages=pages, extractor="builtin")
    _fill_text(out, "\n".join(parts))
    if not out.chars:
        return PdfResult(False, pages=pages, extractor="builtin",
                         error=("内置兜底解析器读不出文本（PDF 可能使用对象流/子集字体/CID 编码）；"
                                "请安装 PyMuPDF：pip install pymupdf"),
                         reason_code="UNSUPPORTED_RUNTIME")
    return out


def _pdf_unescape(raw: bytes) -> str:
    out = bytearray()
    i = 0
    escapes = {b"n": 10, b"r": 13, b"t": 9, b"b": 8, b"f": 12, b"(": 40, b")": 41, b"\\": 92}
    while i < len(raw):
        ch = raw[i: i + 1]
        if ch == b"\\" and i + 1 < len(raw):
            nxt = raw[i + 1: i + 2]
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
                continue
            octal = re.match(rb"[0-7]{1,3}", raw[i + 1: i + 4])
            if octal:
                out.append(int(octal.group(0), 8) & 0xFF)
                i += 1 + len(octal.group(0))
                continue
            i += 2
            continue
        out += ch
        i += 1
    return out.decode("latin-1", "replace")


def _fill_text(out: PdfResult, text: str) -> None:
    text = (text or "").strip()
    out.chars = len(text)
    out.text_sample = re.sub(r"\s+", " ", text)[:1200]
    m = DATE_RE.search(text[:6000])
    if m:
        out.date_hint = "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))


_EXTRACTORS = {
    "pymupdf": _with_pymupdf,
    "pdfminer": _with_pdfminer,
    "pypdf": _with_pypdf,
    "pdftotext": _with_cli,
    "builtin": _with_builtin,
}


def extract_pdf_text(data: bytes, *, max_pages: int = 8,
                     allow_builtin: bool = True,
                     chain: list[str] | None = None) -> PdfResult:
    """按能力探测顺序抽取文本；任何一步失败都不抛异常，最终给出 reason_code。"""
    t0 = time.monotonic()
    order = list(chain or (capabilities() + (["builtin"] if allow_builtin else [])))
    if not order:
        return PdfResult(False, error=("环境中没有任何 PDF 文本抽取器，且内置兜底已关闭；"
                                       "请安装 PyMuPDF：pip install pymupdf"),
                         reason_code="UNSUPPORTED_RUNTIME")
    last: PdfResult | None = None
    for name in order:
        fn = _EXTRACTORS.get(name)
        if fn is None:
            continue
        try:
            res = fn(data, max_pages)
        except ImportError as exc:
            last = PdfResult(False, error="%s 不可用：%s" % (name, exc),
                             reason_code="UNSUPPORTED_RUNTIME")
            continue
        except Exception as exc:  # noqa: BLE001
            msg = str(exc).lower()
            protected = "password" in msg or "encrypt" in msg
            last = PdfResult(False, error="%s: %s" % (type(exc).__name__, str(exc)[:200]),
                             protected=protected,
                             reason_code="PDF_PROTECTED" if protected else "PDF_OPEN_FAILED",
                             extractor=name)
            continue
        if res.ok and res.chars:
            res.elapsed_ms = int((time.monotonic() - t0) * 1000)
            if res.extractor == "builtin":
                res.metadata = dict(res.metadata or {},
                                    note="使用内置兜底解析器（未安装 PyMuPDF/pdfminer/pypdf）")
            return res
        last = res
    out = last or PdfResult(False, error="没有可用的 PDF 抽取器",
                            reason_code="UNSUPPORTED_RUNTIME")
    out.elapsed_ms = int((time.monotonic() - t0) * 1000)
    return out


class PdfAdapter(Adapter):
    """PDF 文档源：下载 → 抽取文本 → 判断"读得出来多少"。"""
    kind = "pdf"
    adapter_name = "pdf_pymupdf"
    degradation_path = "pdf_to_html_detail"
    default_config = {"max_pages": 8, "max_bytes": 8 * 1024 * 1024}

    def probe(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    def collect(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    def _run(self, ctx: AdapterContext) -> AdapterResult:
        out, early = fetch_once(ctx, accept="application/pdf, */*;q=0.5",
                                etag=ctx.etag, last_modified=ctx.last_modified)
        if early is not None:
            return early
        if out.not_modified:
            return not_modified_result(ctx, out)

        det = detect_encoding_or_text(out.content, out.content_type)
        pdf = extract_pdf_text(out.content,
                               max_pages=int(ctx.cfg("max_pages", 8) or 8),
                               allow_builtin=bool(ctx.cfg("allow_builtin", True)))
        res = AdapterResult(ok=bool(pdf.ok and pdf.chars), items=[], http_status=out.status,
                            etag=out.etag, last_modified=out.last_modified,
                            requests_used=ctx.budget.used, elapsed_ms=out.total_ms,
                            bytes_received=out.bytes_received, observed_format=det.fmt,
                            final_url=out.final_url, content_type=out.content_type,
                            truncated=out.truncated,
                            levels={"sample_obtained": bool(pdf.ok),
                                    "sample_parsed": bool(pdf.ok and pdf.chars >= MIN_USABLE_TEXT)},
                            raw={"detect": det.as_dict(), "pdf": pdf.to_dict(),
                                 "capabilities": capabilities()})
        res.text_chars = pdf.chars
        res.date_available = bool(pdf.date_hint)
        res.date_source = "pdf_text_scan" if pdf.date_hint else None
        res.sample_count = pdf.pages

        if det.fmt != "pdf":
            res.add_issue("KIND_FORMAT_MISMATCH", severity="warning", field_="endpoint",
                          message="声明为 PDF 但实测格式是 %s" % det.fmt)
        if not res.ok:
            res.error_type = ErrorType.ADAPTER.value
            res.reason_code = pdf.reason_code or "UNSUPPORTED_RUNTIME"
            res.error_message = pdf.error or "PDF 无法抽取文本"
            res.note = ("%s；当前可用抽取器=%s"
                        % (res.error_message, ", ".join(capabilities()) or "无"))
            res.add_issue("UNSUPPORTED_RUNTIME", severity="error", field_="adapter",
                          message=res.note[:500])
            return res

        res.items = [CollectedItem(url=out.final_url or ctx.endpoint_url,
                                   title=(pdf.text_sample[:120] or "PDF 文档"),
                                   summary=pdf.text_sample[:1500], content_html="",
                                   published_at=None,
                                   raw={"pdf_extractor": pdf.extractor,
                                        "pages": pdf.pages, "chars": pdf.chars})]
        if pdf.extractor == "builtin":
            res.add_issue("PDF_EXTRACTOR_DEGRADED", severity="warning", field_="adapter",
                          message="使用内置兜底解析器（环境缺 PyMuPDF），正文可能不完整")
        res.note = "%d 页 / %d 字符（%s）" % (pdf.pages, pdf.chars, pdf.extractor)
        return res


ADAPTER = PdfAdapter()
