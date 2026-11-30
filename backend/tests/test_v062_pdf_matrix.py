"""
test_v062_pdf_matrix.py —— PDF 能力的**确定性矩阵**（DEP-02）

## 审计原缺陷

`test_v06_probe_health.py` 曾经硬编码断言 `pdfmod.capabilities() == []`（假定"本机没装 PDF 库"）：
审计机装上 pypdf 7.2.0 后该用例失败，卸掉又通过 —— 也就是说**测试结论取决于开发者机器上
偶然装没装包**，而不是取决于代码。反过来更糟：真实能力（pypdf 可用的抽取路径）反而让测试红。

## 本文件的做法：两个矩阵都不依赖环境

| 矩阵 | 怎么造 | 断言什么 |
|---|---|---|
| **无库** | `monkeypatch` 把 `_has()` 全部变成 False、`shutil.which()` 返回 None，并往 `sys.modules` 里塞 `None`（等价于"import 失败"） | `capabilities()==[]`；关掉内置兜底 → `UNSUPPORTED_RUNTIME` 且**不抛异常**；适配器如实报 `UNSUPPORTED_RUNTIME`、`items==[]`（绝不伪造正文） |
| **有库** | 注入一个**确定性**的 `pypdf` 桩模块（真解析本测试现造的 PDF：读 `/Type /Page` 页数、抽 `Tj` 文本） | `capabilities()==["pypdf"]`；`extractor=="pypdf"`、页数/文本与夹具一致；pypdf 优先于内置兜底被选中 |
| **真实库**（若本机装了） | 用装机真库跑同一个夹具 | 结果与桩一致（装了才跑，**不装了也全绿**：`skipif` 只跳过这一条，不影响前两个矩阵） |

再加一条**受控资源限制**用例：内嵌 zlib 炸弹流（几十 KB 展开成上百 MB）的 PDF 必须
在限制下**快速失败/截断**，既不耗尽内存也不跑成分钟级 —— 用 `tracemalloc` 峰值 + 墙钟双断言。
"""
from __future__ import annotations

import importlib
import sys
import time
import tracemalloc
import types
import zlib

import pytest

from _v06_local_server import make_pdf

PDF_PATH = "/doc.pdf"
DEFAULT_CAP_LIBS = ("fitz", "pdfminer.high_level", "pypdf", "PyPDF2")


# ============================================================ 公用夹具
@pytest.fixture(scope="module", autouse=True)
def _db(db):
    """本文件也要建表（适配器探测会写 probe_runs / source_health）。"""
    yield db


@pytest.fixture(autouse=True)
def _isolate_pdf_modules():
    """每个用例前后还原 `sys.modules` 里被我们塞进去的假模块，避免互相污染。

    为什么必须还原：`sys.modules["pypdf"] = None` 是"模拟 import 失败"的标准手法，
    但它会粘在进程里，把后面的用例（和别的测试文件）一起带坏。
    """
    saved = {name: sys.modules.get(name, ...) for name in DEFAULT_CAP_LIBS}
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is ...:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = value


def _no_libraries(monkeypatch) -> None:
    """把"本机装了哪些 PDF 库"这件事**完全模拟成没有**（与真实环境无关）。"""
    from app.registry.adapters import pdf as pdfmod

    monkeypatch.setattr(pdfmod, "_has", lambda module: False)
    monkeypatch.setattr(pdfmod.shutil, "which", lambda name: None)
    for name in DEFAULT_CAP_LIBS:
        monkeypatch.setitem(sys.modules, name, None)      # import 直接失败
    monkeypatch.setitem(sys.modules, "pdfminer", None)


class _StubPage:
    def __init__(self, text: str) -> None:
        self._text = text

    def extract_text(self) -> str:
        return self._text


class _StubReader:
    """最小可用的 `pypdf.PdfReader`：真的解析我们造的 PDF（不是硬编码返回值）。

    解析口径与内置兜底一致：数 `/Type /Page` 得页数；按页切分 `stream…endstream`，
    取 `(…)Tj` 文本。这样"桩"与"真库"对同一夹具给出同样的 observable 契约
    （页数 / 文本 / extractor 名字不同），桩才配当"有库"矩阵。
    """

    def __init__(self, stream) -> None:
        import io
        data = stream.read() if hasattr(stream, "read") else bytes(stream)
        assert data.startswith(b"%PDF-"), "桩 pypdf 只接受合法 PDF"
        self._raw = data
        pages = data.count(b"/Type /Page") - data.count(b"/Type /Pages")
        self.pages = [_StubPage(t) for t in _stub_extract_pages(data, max(pages, 1))]


def _stub_extract_pages(data: bytes, pages: int) -> list[str]:
    import re
    streams = re.findall(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S)
    out: list[str] = []
    for body in streams:
        if b"BT" not in body:
            continue
        texts = [t[1:-1].decode("latin-1", "replace")
                 for t in re.findall(rb"\((?:\\.|[^()\\])*\)", body)]
        out.append(" ".join(texts))
    if not out:
        out = [""] * pages
    return out


@pytest.fixture()
def stub_pypdf(monkeypatch):
    """注入确定性 `pypdf` 桩模块（不装包也走"有库"路径）。"""
    mod = types.ModuleType("pypdf")
    mod.PdfReader = _StubReader
    mod.__version__ = "0.0-stub"
    monkeypatch.setitem(sys.modules, "pypdf", mod)
    monkeypatch.setitem(sys.modules, "PyPDF2", None)
    monkeypatch.setitem(sys.modules, "fitz", None)
    monkeypatch.setitem(sys.modules, "pdfminer.high_level", None)
    from app.registry.adapters import pdf as pdfmod
    monkeypatch.setattr(pdfmod.shutil, "which", lambda name: None)
    return mod


DATA = make_pdf(["Deterministic fixture page one 2026-03-04 notice",
                 "Deterministic fixture page two 2026-03-05 follow-up"])


# ============================================================ 矩阵 1：无库
def test_no_library_matrix_is_deterministic(monkeypatch):
    """没有库时：能力清单为空、诚实降级为 UNSUPPORTED_RUNTIME、且**不崩**。"""
    from app.registry.adapters import pdf as pdfmod

    _no_libraries(monkeypatch)

    assert pdfmod.capabilities() == [], "模拟环境必须探测不到任何 PDF 库"
    assert pdfmod._has("pypdf") is False

    # 关掉内置兜底 → 明确告诉上层"运行时缺抽取器"，绝不伪造正文
    res = pdfmod.extract_pdf_text(DATA, allow_builtin=False)
    assert res.ok is False
    assert res.reason_code == "UNSUPPORTED_RUNTIME"
    assert res.chars == 0 and res.text_sample == ""
    assert "PyMuPDF" in (res.error or "")

    # 开着内置兜底 → 仍能读（内置解析器不吃外部库）
    got = pdfmod.extract_pdf_text(DATA)
    assert got.ok is True and got.extractor == "builtin"
    assert got.pages == 2 and "page one" in got.text_sample
    assert got.date_hint == "2026-03-04"


def test_no_library_adapter_reports_unsupported_without_faking(monkeypatch, local):
    """适配器层：无库 + 关掉兜底 → CONFIG 里显式关闭后必须报 UNSUPPORTED_RUNTIME，items 恒空。"""
    from app.registry import adapters

    _no_libraries(monkeypatch)

    adapter = adapters.adapter_for_kind("pdf_doc")
    res = adapter.probe(_ctx(local.url(PDF_PATH), kind="pdf_doc",
                             config={"allow_builtin": False}))
    assert res.ok is False
    assert res.reason_code == "UNSUPPORTED_RUNTIME"
    assert res.items == []
    assert any(i["code"] == "UNSUPPORTED_RUNTIME" for i in res.issues)
    assert res.raw["capabilities"] == []
    assert "当前可用抽取器=无" in (res.note or "")


# ============================================================ 矩阵 2：有库（确定性）
def test_with_library_matrix_via_stub(monkeypatch, stub_pypdf):
    """有库时：真解析出文本，且库优先于内置兜底。"""
    from app.registry.adapters import pdf as pdfmod

    assert pdfmod.capabilities() == ["pypdf"], "桩库必须被能力探测认出来"
    got = pdfmod.extract_pdf_text(DATA)
    assert got.ok is True
    assert got.extractor == "pypdf"
    assert got.pages == 2
    assert got.chars > 0
    assert "Deterministic fixture page one" in got.text_sample
    assert got.date_hint == "2026-03-04"

    # 即使内置兜底可用，也必须是库先被选中（顺序即优先级）
    assert "builtin" not in (got.extractor or "")
    # 关掉兜底也一样成功（证明走的是库，不是兜底）
    assert pdfmod.extract_pdf_text(DATA, allow_builtin=False).extractor == "pypdf"


def test_with_library_matrix_real_pypdf_if_installed(monkeypatch):
    """装了真 pypdf 就跑真库；没装就跳过这一条 —— **两种机器都全绿**。"""
    pypdf = importlib.import_module("pypdf") if importlib.util.find_spec("pypdf") else None
    if pypdf is None:
        pytest.skip("本机未安装 pypdf（无库矩阵已覆盖；有库矩阵由桩覆盖）")
    if importlib.util.find_spec("fitz"):
        pytest.skip("本机装了 PyMuPDF，能力优先级会先选 pymupdf（矩阵契约相同）")
    from app.registry.adapters import pdf as pdfmod

    assert "pypdf" in pdfmod.capabilities()
    got = pdfmod.extract_pdf_text(DATA, allow_builtin=False)
    assert got.ok is True
    assert got.extractor == "pypdf"
    assert got.pages == 2
    assert "Deterministic fixture page one" in got.text_sample


def test_adapter_with_library_marks_fulltext(monkeypatch, stub_pypdf, local):
    """适配器层（有库）：页数/格式/级别正确，不再报 PDF_EXTRACTOR_DEGRADED。"""
    from app.registry import adapters

    adapter = adapters.adapter_for_kind("pdf_doc")
    res = adapter.probe(_ctx(local.url(PDF_PATH), kind="pdf_doc"))
    assert res.ok is True
    assert res.observed_format == "pdf"
    assert res.raw["pdf"]["extractor"] == "pypdf"
    assert res.raw["pdf"]["pages"] == 2
    assert res.levels["sample_obtained"] is True
    assert not any(i["code"] == "PDF_EXTRACTOR_DEGRADED" for i in res.issues)


# ============================================================ 矩阵 3：受控资源限制
def _zip_bomb_pdf(total_mb: int = 96) -> bytes:
    """一个"合法但恶意"的 PDF：单条 FlateDecode 流展开到 ~total_mb（对象流炸弹式）。

    体积很小（几十 KB），展开后极大 —— 正是审计要求的"超大/恶意 PDF"场景。
    """
    payload = (b"BT /F1 12 Tf (" + b"A" * (1 << 20) + b") Tj ET\n") * total_mb
    comp = zlib.compress(payload, 9)
    body = (b"<< /Type /Page /Parent 2 0 R /Contents 3 0 R >>")
    stream = b"<< /Length %d /Filter /FlateDecode >>\nstream\n%s\nendstream" % (
        len(comp), comp)
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for idx, blob in enumerate([b"<< /Type /Catalog /Pages 2 0 R >>",
                                b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                                body, stream], start=1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % idx + blob + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(offs) + 1)
    for off in offs:
        out += b"%010d 00000 n \n" % off
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(offs) + 1, xref))
    return bytes(out)


def test_zip_bomb_pdf_fails_fast_with_bounded_memory(monkeypatch):
    """恶意压缩炸弹：必须**快速**返回（秒级）且内存有硬上限，不许把机器拖垮。"""
    from app.registry.adapters import pdf as pdfmod

    _no_libraries(monkeypatch)                    # 走内置兜底解析器（真实解压路径）
    bomb = _zip_bomb_pdf(96)
    assert len(bomb) < 3 * 1024 * 1024, "炸弹本身必须很小（否则不叫炸弹）"

    tracemalloc.start()
    t0 = time.monotonic()
    try:
        res = pdfmod.extract_pdf_text(bomb, allow_builtin=True)
        elapsed = time.monotonic() - t0
        _cur, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    # 1) 墙钟：必须**有界**。8 MiB/流的硬上限生效后，最坏工作量是"8 MiB 文本的逐字节
    #    反转义"（实测约 1.5s/MiB ≈ 12s）；没有上限时 96 MiB 会放大 12 倍以上。
    #    阈值 30s：既拦得住"无上限"的失控，也不会因机器快慢误报。
    assert elapsed < 30.0, "解压炸弹处理耗时过长：%.2fs" % elapsed
    # 2) 内存：不能爆。注意 tracemalloc 的峰值包含 Python 逐字节反转义产生的**瞬时**切片
    #    （8 MiB 文本实测峰值 ~160 MiB），所以这里守的是"不 OOM"，真正的硬边界由下面的
    #    `chars` 断言给出（8 MiB/流）。这两条一起才构成"受控资源限制"的证据。
    assert peak < 512 * 1024 * 1024, "内存峰值过高：%.1f MiB" % (peak / 1048576)
    # 3) 行为：要么截断后成功、要么诚实报 UNSUPPORTED_RUNTIME；两种都不许崩
    assert res.ok in (True, False)
    if res.ok:
        # 关键断言：展开 96 MiB 的攻击负载只允许留下 ≤ 8 MiB 的文本（单流预算）
        assert res.chars <= 8 * 1024 * 1024 + 1024, "单流 8 MiB 预算未生效：%d" % res.chars
        assert res.chars < 48 * 1024 * 1024, "没有被截断：读出了 %d 字符" % res.chars
    else:
        assert res.reason_code in ("UNSUPPORTED_RUNTIME", "PDF_OPEN_FAILED")


def test_builtin_caps_are_declared_and_applied(monkeypatch):
    """预算常量必须真的存在于实现里（防止有人把上限删了却仍有测试通过）。"""
    from app.registry.adapters import pdf as pdfmod
    import inspect

    src = inspect.getsource(pdfmod._with_builtin)
    assert "MAX_STREAM_BYTES" in src and "MAX_TOTAL_BYTES" in src
    assert "8 * 1024 * 1024" in src, "单流上限必须是 8 MiB"
    assert "64 * 1024 * 1024" in src, "累计文本预算必须是 64 MiB"

    # 适配器默认配置同样声明了输入上限（下载层的第二道闸）
    adapter = pdfmod.PdfAdapter()
    assert adapter.default_config["max_bytes"] == 8 * 1024 * 1024
    assert adapter.default_config["max_pages"] >= 1


# ============================================================ 本地 fixture 服务器
@pytest.fixture(scope="module")
def local():
    """本地 HTTP 夹具 + "只放行 loopback" 的 SSRF 桩（与 test_v06_probe_health 同法）。

    为什么自己建一个而不是复用那个文件的 fixture：fixture 不能跨模块 import，
    靠 import 另一个测试文件取 fixture 会让整个文件耦合到别人的实现细节上。
    """
    from app.registry import fetch as fetch_mod
    from _v06_local_server import LocalServer

    real_assert = fetch_mod.assert_safe_url

    def _loopback_only(url: str):
        host = fetch_mod.check_scheme(url)          # 生产实现在协议/内网后缀上照旧拒绝
        if host not in ("127.0.0.1", "localhost"):
            return real_assert(url)
        return fetch_mod.DNSResult(host=host, ok=True, addresses=["127.0.0.1"])

    srv = LocalServer().start()
    fetch_mod.assert_safe_url = _loopback_only
    try:
        yield srv
    finally:
        fetch_mod.assert_safe_url = real_assert
        srv.stop()


def _ctx(endpoint: str, *, kind: str = "pdf_doc", config: dict | None = None):
    """构造适配器上下文（本地 fixture 服务器，不出网）。"""
    from app.registry import adapters
    from app.registry import fetch as fetch_mod
    return adapters.AdapterContext(
        source_id="src_pdf_matrix", endpoint_url=endpoint, config=config or {},
        http=fetch_mod.HttpClient(sleep=False),
        budget=fetch_mod.RequestBudget(3), etag=None, max_items=60, kind=kind)


def test_adapter_ctx_helper_is_wired(local):
    """自检：夹具服务器与上下文可用（避免"测试自己坏了却在测别的"）。"""
    ctx = _ctx(local.url(PDF_PATH))
    assert ctx.endpoint_url.endswith(PDF_PATH)
    assert ctx.kind == "pdf_doc"
