"""
pdf_extract.py — PDF 文本抽取与结构统计（PyMuPDF）。

只做"能不能读、读出多少、有没有日期线索、表格是否保留"的判断。
加密/需口令的 PDF 明确记为 protected=True，不尝试绕过。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field


@dataclass
class PdfResult:
    ok: bool
    pages: int = 0
    chars: int = 0
    text_sample: str = ""
    protected: bool = False
    error: str | None = None
    elapsed_ms: int = 0
    metadata: dict = field(default_factory=dict)
    has_tables: bool = False
    date_hint: str | None = None

    def to_dict(self) -> dict:
        return {
            "ok": self.ok, "pages": self.pages, "chars": self.chars,
            "protected": self.protected, "error": self.error,
            "elapsed_ms": self.elapsed_ms, "has_tables": self.has_tables,
            "date_hint": self.date_hint, "metadata": self.metadata,
            "text_sample": self.text_sample[:400],
        }


DATE_RE = re.compile(r"(20\d{2})[-/年.](\d{1,2})[-/月.](\d{1,2})")


def extract_pdf(data: bytes, max_pages: int = 8) -> PdfResult:
    t0 = time.monotonic()
    try:
        import fitz  # PyMuPDF
    except Exception as exc:  # noqa: BLE001
        return PdfResult(False, error="pymupdf import failed: %s" % exc)
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).lower()
        protected = "password" in msg or "encrypt" in msg
        return PdfResult(False, error="%s: %s" % (type(exc).__name__, str(exc)[:200]),
                         protected=protected,
                         elapsed_ms=int((time.monotonic() - t0) * 1000))

    out = PdfResult(True, pages=doc.page_count)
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
        text = "\n".join(chunks)
        out.chars = len(text.strip())
        out.text_sample = re.sub(r"\s+", " ", text)[:1200]
        m = DATE_RE.search(text[:6000])
        if m:
            out.date_hint = "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))
        elif out.metadata.get("creationDate"):
            out.date_hint = None
            out.metadata["creationDate_raw"] = out.metadata["creationDate"]
    except Exception as exc:  # noqa: BLE001
        out.ok = False
        out.error = "%s: %s" % (type(exc).__name__, str(exc)[:200])
    finally:
        try:
            doc.close()
        except Exception:  # noqa: BLE001
            pass
    out.elapsed_ms = int((time.monotonic() - t0) * 1000)
    return out
