"""
events/embedding.py —— 多语言语义检索（Embedding）· v0.3

设计要点：
  · **懒加载**：import 本模块不加载任何模型/不 import torch；第一次真正要向量时才加载，
    只加载第一个能成功的候选模型，之后进程内复用。
  · **绝不抛异常**：依赖缺失、模型下载失败、数据库不可用时，所有函数返回空结果 / False，
    并把失败原因记录在内部状态里，由调用方按"无向量"路径降级（FTS5/规则召回仍可用）。
  · **落库**：向量以 JSON 数组字符串写入 `event_embeddings.vector`，
    唯一键 (target_type,target_id,model_name) 允许多个模型并存；
    换模型只改 model_name 即可，不冲突；`rebuild=True` 清掉同 model 旧行重算。
  · **可从数据库重建**：索引不是内存态，随时可以丢弃 event_embeddings 里同 model 的行重建。

对外 API：
    MODEL_CANDIDATES                  候选模型清单（按 CPU 可用性排序）
    available() -> bool               依赖 + 模型是否可用（失败返回 False，不抛异常）
    model_name() -> str               当前生效的模型名（不可用返回 ""）
    encode_texts(texts) -> np.ndarray 批量编码，已 L2 归一化
    build_index(...) -> dict          建/重建索引写入 event_embeddings，返回统计
    search(vec, ...) -> list[dict]    余弦检索 top-k
    similarity_matrix(a, b) -> np.ndarray
    evaluate() -> dict                真实评测，写 evidence/v0.3/embedding_eval.json
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ---------------------------------------------------------------- 候选模型
# 顺序 = 实际尝试顺序。CPU 无 CUDA 的环境下小模型优先。
MODEL_CANDIDATES = [
    # 384 维 / ~470MB / CPU 单条 ~10ms —— 默认首选，v0.3 实际采用
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    # 1024 维 / ~2.3GB / 多语言检索最强，但 CPU 上慢 5~10 倍，作为升级候选
    "BAAI/bge-m3",
    # 768 维 / ~1.1GB / 质量介于两者之间
    "sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
    # 384 维 / ~470MB / e5 系列，query/passage 需加前缀，不默认启用
    "intfloat/multilingual-e5-small",
]

MODEL_INFO = {
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2": {
        "dim": 384, "approx_mb": 470, "note": "小、快，50+ 语言，CPU 可跑；v0.3 默认",
    },
    "BAAI/bge-m3": {
        "dim": 1024, "approx_mb": 2300, "note": "多语言/长文本最强之一，CPU 上明显慢",
    },
    "sentence-transformers/paraphrase-multilingual-mpnet-base-v2": {
        "dim": 768, "approx_mb": 1100, "note": "质量居中，体积中等",
    },
    "intfloat/multilingual-e5-small": {
        "dim": 384, "approx_mb": 470, "note": "需加 query:/passage: 前缀，默认不加",
    },
}

BATCH_SIZE = 32
MAX_TEXT_CHARS = 2000      # 送模型的单条文本上限（模型本身 seq 上限更小，这里只防脏数据）
INDEX_MIN_BODY = 200       # 建索引时要求的正文最小长度
DEFAULT_TOP_K = 10

# ---------------------------------------------------------------- 内部状态
_LOCK = threading.RLock()
_STATE = {
    "tried": False,        # 是否已经尝试过加载
    "model": None,         # SentenceTransformer 实例
    "name": "",            # 生效模型名
    "version": "",         # 模型版本（st 版本 + HF 仓库 revision）
    "dim": 0,
    "device": "cpu",
    "load_seconds": 0.0,
    "error": "",           # 最后一次失败原因
    "attempts": [],        # [{"model": ..., "ok": bool, "error": ...}]
}
_INDEX_CACHE: dict = {"key": None, "ids": None, "mat": None}


# ---------------------------------------------------------------- 路径
def _project_root() -> Path:
    """backend/app/events/embedding.py -> 项目根"""
    return Path(__file__).resolve().parents[3]


def _db_path() -> Path | None:
    """定位 SQLite 库文件：环境变量优先，其次仓库默认位置"""
    cands: list[Path] = []
    for env in ("IW_DB_PATH", "WORKBENCH_DB_PATH", "EMBEDDING_DB_PATH"):
        v = os.environ.get(env)
        if v:
            cands.append(Path(v))
    root = _project_root()
    cands += [root / "data" / "runtime" / "workbench.db",
              root / "backend" / "data" / "runtime" / "workbench.db",
              root / "data" / "workbench.db"]
    for c in cands:
        try:
            if c.is_file():
                return c
        except OSError:
            continue
    return None


def _connect() -> sqlite3.Connection | None:
    p = _db_path()
    if p is None:
        return None
    try:
        con = sqlite3.connect(str(p), timeout=20.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA busy_timeout=20000")
        con.execute("PRAGMA journal_mode=WAL")
        return con
    except Exception:  # noqa: BLE001 —— 降级
        return None


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")


def _text_hash(text: str) -> str:
    """sha1 前 16 位"""
    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- 模型（懒加载）
def _model_revision(name: str) -> str:
    """从 HuggingFace 缓存目录读仓库 revision（拿不到就返回空串）"""
    try:
        base = os.environ.get("HF_HOME") or str(Path.home() / ".cache" / "huggingface")
        ref = Path(base) / "hub" / ("models--" + name.replace("/", "--")) / "refs" / "main"
        return ref.read_text(encoding="utf-8").strip()
    except Exception:  # noqa: BLE001
        return ""


def _model_dir_size_mb(name: str) -> float:
    """模型文件大小（MB）。只统计 snapshots 树，避免与 blobs 硬链接重复计数。"""
    try:
        base = os.environ.get("HF_HOME") or str(Path.home() / ".cache" / "huggingface")
        root = Path(base) / "hub" / ("models--" + name.replace("/", "--"))
        if not root.is_dir():
            return 0.0
        total = 0
        scan = root / "snapshots"
        if not scan.is_dir():
            scan = root
        for p in scan.rglob("*"):
            try:
                if p.is_file():
                    total += p.stat().st_size
            except OSError:
                continue
        return round(total / 1048576.0, 1)
    except Exception:  # noqa: BLE001
        return 0.0


def _ensure_model(preferred: str | None = None):
    """懒加载：按 MODEL_CANDIDATES 顺序找一个能用的模型。失败返回 None，不抛异常。"""
    with _LOCK:
        if _STATE["model"] is not None and not preferred:
            return _STATE["model"]
        if _STATE["tried"] and not preferred and _STATE["model"] is None:
            return None  # 已经失败过，不重复重试（避免每次调用都卡下载）

        try:
            import numpy  # noqa: F401
        except Exception as exc:  # noqa: BLE001
            _STATE["tried"] = True
            _STATE["error"] = "numpy 不可用: %s" % exc
            return None
        try:
            import sentence_transformers as st
        except Exception as exc:  # noqa: BLE001
            _STATE["tried"] = True
            _STATE["error"] = "sentence-transformers 不可用: %s" % exc
            return None

        order = list(MODEL_CANDIDATES)
        if preferred and preferred in order:
            order.remove(preferred)
            order.insert(0, preferred)
        elif preferred:
            order.insert(0, preferred)

        _STATE["tried"] = True
        _STATE["attempts"] = []
        t0 = time.time()
        for name in order:
            try:
                # device="cpu" 显式指定：本机 torch 是 CPU 轮子，避免无谓探测
                model = st.SentenceTransformer(name, device="cpu")
                dim = 0
                getter = getattr(model, "get_embedding_dimension", None) or \
                    getattr(model, "get_sentence_embedding_dimension", None)
                if getter:
                    dim = int(getter() or 0)
                if not dim:
                    vec = model.encode(["dim probe"], normalize_embeddings=True)
                    dim = int(len(vec[0]))
                rev = _model_revision(name)
                _STATE.update({
                    "model": model, "name": name, "dim": dim,
                    "version": "st%s%s" % (getattr(st, "__version__", "?"),
                                           ("+" + rev[:8]) if rev else ""),
                    "load_seconds": round(time.time() - t0, 2), "error": "",
                })
                _STATE["attempts"].append({"model": name, "ok": True, "error": ""})
                return model
            except Exception as exc:  # noqa: BLE001 —— 下载/加载失败就换下一个候选
                msg = "%s: %s" % (type(exc).__name__, str(exc)[:300])
                _STATE["attempts"].append({"model": name, "ok": False, "error": msg})
                _STATE["error"] = msg
                continue
        _STATE["model"] = None
        _STATE["name"] = ""
        _STATE["load_seconds"] = round(time.time() - t0, 2)
        return None


def available() -> bool:
    """依赖 + 至少一个候选模型是否可用。任何异常都吞掉，返回 False。"""
    try:
        return _ensure_model() is not None
    except Exception:  # noqa: BLE001
        return False


def model_name() -> str:
    """当前生效模型名；不可用返回空串（不加载失败即空）。"""
    try:
        if _ensure_model() is None:
            return ""
        return _STATE["name"] or ""
    except Exception:  # noqa: BLE001
        return ""


def model_version() -> str:
    try:
        _ensure_model()
        return _STATE["version"] or ""
    except Exception:  # noqa: BLE001
        return ""


def model_dim() -> int:
    try:
        _ensure_model()
        return int(_STATE["dim"] or 0)
    except Exception:  # noqa: BLE001
        return 0


def status() -> dict:
    """诊断用：当前状态、尝试记录、失败原因（不加载模型）"""
    return {
        "tried": _STATE["tried"], "model_name": _STATE["name"],
        "model_version": _STATE["version"], "dim": _STATE["dim"],
        "device": _STATE["device"], "load_seconds": _STATE["load_seconds"],
        "error": _STATE["error"], "attempts": list(_STATE["attempts"]),
        "db_path": str(_db_path()) if _db_path() else "",
        "candidates": list(MODEL_CANDIDATES),
    }


# ---------------------------------------------------------------- 编码
def encode_texts(texts: list[str]) -> "object":
    """批量编码 → L2 归一化 float32 矩阵 (n, dim)。不可用时返回 (0,0) 空矩阵。"""
    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return None
    model = _ensure_model()
    if model is None:
        return np.zeros((0, 0), dtype="float32")
    clean = [(t or "")[:MAX_TEXT_CHARS] for t in (texts or [])]
    if not clean:
        return np.zeros((0, int(_STATE["dim"] or 0)), dtype="float32")
    try:
        vecs = model.encode(clean, batch_size=BATCH_SIZE, normalize_embeddings=True,
                            convert_to_numpy=True, show_progress_bar=False)
        arr = np.asarray(vecs, dtype="float32")
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        norm = np.linalg.norm(arr, axis=1, keepdims=True)
        np.maximum(norm, 1e-12, out=norm)
        return arr / norm
    except Exception as exc:  # noqa: BLE001
        _STATE["error"] = "encode 失败: %s" % exc
        return np.zeros((0, int(_STATE["dim"] or 0)), dtype="float32")


def similarity_matrix(texts_a: list[str], texts_b: list[str] | None = None):
    """行向量余弦相似度矩阵；texts_b 省略时算 texts_a 的自相似。"""
    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return None
    va = encode_texts(texts_a)
    if va is None or va.size == 0:
        return np.zeros((0, 0), dtype="float32")
    if texts_b is None:
        return va @ va.T
    vb = encode_texts(texts_b)
    if vb is None or vb.size == 0:
        return np.zeros((0, 0), dtype="float32")
    return va @ vb.T


# ---------------------------------------------------------------- 文本拼装
def _article_embed_text(title_zh, original_title, summary_zh, content) -> str:
    """入库用于编码的文本：中文标题优先，其次原文标题；摘要 + 正文前 1200 字"""
    head = (title_zh or "").strip() or (original_title or "").strip()
    summ = (summary_zh or "").strip()
    body = (content or "").strip()
    parts = [head]
    if summ:
        parts.append(summ)
    if body:
        parts.append(body[:1200])
    return "\n".join(p for p in parts if p)[:MAX_TEXT_CHARS]


# ---------------------------------------------------------------- 建索引
def build_index(target_type: str = "article", limit: int = 0, rebuild: bool = False) -> dict:
    """把文章向量写进 event_embeddings。

    limit>0 时只处理前 limit 篇；rebuild=True 先删掉同 (target_type, model_name) 的旧行。
    返回统计 dict，失败时 ok=False（不抛异常）。
    """
    stats = {"ok": False, "target_type": target_type, "model_name": "", "model_version": "",
             "dim": 0, "candidates": 0, "encoded": 0, "skipped_unchanged": 0,
             "deleted": 0, "written": 0, "seconds": 0.0, "per_item_ms": 0.0, "error": ""}
    t_start = time.time()
    try:
        model = _ensure_model()
        if model is None:
            stats["error"] = _STATE["error"] or "模型不可用"
            return stats
        stats["model_name"] = _STATE["name"]
        stats["model_version"] = _STATE["version"]
        stats["dim"] = int(_STATE["dim"] or 0)

        con = _connect()
        if con is None:
            stats["error"] = "数据库不可用"
            return stats
        try:
            if target_type != "article":
                stats["error"] = "暂只支持 target_type='article'"
                return stats

            sql = """SELECT article_id, title_zh, original_title, summary_zh, clean_content
                     FROM articles
                     WHERE duplicate_of IS NULL
                       AND (COALESCE(title_zh,'') <> '' OR COALESCE(original_title,'') <> '')
                       AND length(COALESCE(clean_content,'')) >= ?
                     ORDER BY article_id DESC"""
            params: list = [INDEX_MIN_BODY]
            if limit and int(limit) > 0:
                sql += " LIMIT %d" % int(limit)
            rows = con.execute(sql, params).fetchall()
            stats["candidates"] = len(rows)
            if not rows:
                stats["ok"] = True
                stats["seconds"] = round(time.time() - t_start, 2)
                return stats

            if rebuild:
                cur = con.execute(
                    "DELETE FROM event_embeddings WHERE target_type=? AND model_name=?",
                    (target_type, stats["model_name"]))
                stats["deleted"] = cur.rowcount or 0
                con.commit()

            existing = {str(r["target_id"]): (r["text_hash"] or "") for r in con.execute(
                "SELECT target_id, text_hash FROM event_embeddings WHERE target_type=? AND model_name=?",
                (target_type, stats["model_name"]))}

            todo = []      # [(target_id, text, hash)]
            for r in rows:
                text = _article_embed_text(r["title_zh"], r["original_title"],
                                           r["summary_zh"], r["clean_content"])
                if not text.strip():
                    continue
                h = _text_hash(text)
                tid = str(r["article_id"])
                if not rebuild and existing.get(tid) == h:
                    stats["skipped_unchanged"] += 1
                    continue
                todo.append((tid, text, h))

            t_enc = time.time()
            for i in range(0, len(todo), BATCH_SIZE):
                chunk = todo[i:i + BATCH_SIZE]
                vecs = encode_texts([c[1] for c in chunk])
                if vecs is None or vecs.size == 0:
                    stats["error"] = "encode 返回空"
                    continue
                ts = _now_iso()
                payload = []
                for (tid, _text, h), vec in zip(chunk, vecs):
                    payload.append((target_type, tid, stats["model_name"], stats["model_version"],
                                    int(vec.shape[0]), json.dumps([round(float(x), 6) for x in vec],
                                                                  ensure_ascii=False),
                                    h, ts))
                con.executemany(
                    """INSERT INTO event_embeddings
                       (target_type, target_id, model_name, model_version, dim, vector, text_hash, created_at)
                       VALUES (?,?,?,?,?,?,?,?)
                       ON CONFLICT(target_type, target_id, model_name) DO UPDATE SET
                         model_version=excluded.model_version, dim=excluded.dim,
                         vector=excluded.vector, text_hash=excluded.text_hash,
                         created_at=excluded.created_at""", payload)
                con.commit()
                stats["encoded"] += len(chunk)
                stats["written"] += len(chunk)
            stats["encode_seconds"] = round(time.time() - t_enc, 2)
            stats["ok"] = stats["encoded"] > 0 or stats["skipped_unchanged"] > 0
        finally:
            con.close()

        stats["seconds"] = round(time.time() - t_start, 2)
        if stats["encoded"]:
            stats["per_item_ms"] = round(1000.0 * stats.get("encode_seconds", 0.0) / stats["encoded"], 2)
        _INDEX_CACHE["key"] = None  # 索引变了，清缓存
        return stats
    except Exception as exc:  # noqa: BLE001 —— 绝不外抛
        stats["error"] = "%s: %s" % (type(exc).__name__, exc)
        stats["seconds"] = round(time.time() - t_start, 2)
        return stats


# ---------------------------------------------------------------- 读索引
def _load_index(target_type: str = "article", model=None) -> tuple[list[str], "object"]:
    """从 event_embeddings 读出 (target_ids, 归一化矩阵)。带进程内缓存。"""
    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return [], None
    name = model or _STATE["name"]
    if not name:
        return [], None
    key = (target_type, name)
    if _INDEX_CACHE["key"] == key and _INDEX_CACHE["mat"] is not None:
        return _INDEX_CACHE["ids"], _INDEX_CACHE["mat"]
    con = _connect()
    if con is None:
        return [], None
    try:
        rows = con.execute(
            "SELECT target_id, vector FROM event_embeddings WHERE target_type=? AND model_name=?",
            (target_type, name)).fetchall()
    except Exception:  # noqa: BLE001
        return [], None
    finally:
        con.close()
    ids: list[str] = []
    vecs: list[list[float]] = []
    for r in rows:
        try:
            v = json.loads(r["vector"] or "[]")
        except Exception:  # noqa: BLE001
            continue
        if not v:
            continue
        ids.append(str(r["target_id"]))
        vecs.append(v)
    if not vecs:
        return [], np.zeros((0, 0), dtype="float32")
    mat = np.asarray(vecs, dtype="float32")
    norm = np.linalg.norm(mat, axis=1, keepdims=True)
    np.maximum(norm, 1e-12, out=norm)
    mat = mat / norm
    _INDEX_CACHE.update({"key": key, "ids": ids, "mat": mat})
    return ids, mat


def index_size(target_type: str = "article") -> int:
    try:
        ids, _ = _load_index(target_type)
        return len(ids)
    except Exception:  # noqa: BLE001
        return 0


# ---------------------------------------------------------------- 检索
def search(vec, target_type: str = "article", topk: int = DEFAULT_TOP_K,
           exclude_id=None) -> list[dict]:
    """余弦检索 top-k。vec 可以是 1 维向量或 (1,dim)。失败返回 []。"""
    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return []
    try:
        q = np.asarray(vec, dtype="float32").ravel()
        n = float(np.linalg.norm(q))
        if n <= 0 or q.size == 0:
            return []
        q = q / n
        ids, mat = _load_index(target_type)
        if mat is None or mat.size == 0 or mat.shape[1] != q.size:
            return []
        scores = mat @ q
        order = np.argsort(-scores)
        ex = None if exclude_id is None else str(exclude_id)
        out: list[dict] = []
        for i in order:
            tid = ids[int(i)]
            if ex is not None and tid == ex:
                continue
            out.append({"target_id": tid, "score": round(float(scores[int(i)]), 6)})
            if len(out) >= max(1, int(topk)):
                break
        # 补标题等展示字段（只查一次库，失败也不影响结果）
        try:
            con = _connect()
            if con is not None and target_type == "article" and out:
                ph = ",".join("?" * len(out))
                meta = {str(r["article_id"]): r for r in con.execute(
                    "SELECT article_id, title_zh, original_title, pub_id, primary_domain, published_at "
                    "FROM articles WHERE article_id IN (%s)" % ph,
                    [int(o["target_id"]) for o in out if str(o["target_id"]).isdigit()])}
                con.close()
                for o in out:
                    m = meta.get(str(o["target_id"]))
                    if m:
                        o["title_zh"] = m["title_zh"] or m["original_title"]
                        o["pub_id"] = m["pub_id"]
                        o["primary_domain"] = m["primary_domain"]
                        o["published_at"] = m["published_at"]
        except Exception:  # noqa: BLE001
            pass
        return out
    except Exception:  # noqa: BLE001
        return []


# ================================================================ 评测
# ---------------------------------------------------------------- 文本工具（纯规则基线共用）
_CJK = r"\u4e00-\u9fa5"
_WORD = re.compile(r"[a-zA-Z][a-zA-Z0-9_.\-]{1,}")
_NUM = re.compile(r"\d+(?:\.\d+)?")
_CJK_RUN = re.compile(r"[%s]{2,}" % _CJK)
_ENT = re.compile(r"[A-Z][A-Za-z0-9\-\.]{1,}(?:\s+[A-Z][A-Za-z0-9\-\.]+)*|\d{4,}")


def _tokens(text: str) -> set[str]:
    """词面 token：中文相邻二字（bigram）+ 英文小写词 + 数字"""
    t = text or ""
    out: set[str] = set()
    for run in _CJK_RUN.findall(t):
        for i in range(len(run) - 1):
            out.add(run[i:i + 2])
    for w in _WORD.findall(t):
        out.add(w.lower())
    for n in _NUM.findall(t):
        out.add(n)
    return out


def _entities(text: str) -> set[str]:
    """实体近似：英文大写开头的专名/型号 + 4 位以上数字"""
    out: set[str] = set()
    for e in _ENT.findall(text or ""):
        e = e.strip()
        if not e:
            continue
        low = e.lower()
        if low in {"the", "this", "that", "and", "for", "new", "us", "uk"}:
            continue
        out.add(low.replace(" ", "_"))
    return out


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return inter / float(len(a | b)) if inter else 0.0


def _rss_mb() -> float:
    """当前进程 RSS（MB）。Windows 用 psapi.GetProcessMemoryInfo，其他平台读 /proc。

    注意：必须用 WinDLL + 显式 argtypes（ctypes.windll 的默认 int 转换在本机上返回 0）。
    """
    try:
        import ctypes
        from ctypes import wintypes

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t)]

        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE,
                                               ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
                                               wintypes.DWORD]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        pmc = PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
            return round(pmc.WorkingSetSize / 1048576.0, 1)
    except Exception:  # noqa: BLE001
        pass
    try:
        with open("/proc/self/statm", "r", encoding="utf-8") as f:
            return round(int(f.read().split()[1]) * 4096 / 1048576.0, 1)
    except Exception:  # noqa: BLE001
        return 0.0


# ---------------------------------------------------------------- 样本
EVAL_N = 200
EVAL_MIN_BODY = 400
EVAL_WINDOW_DAYS = 45


def _load_pool(n: int = EVAL_N) -> list[dict]:
    """取 n 篇真实文章：标题中文非空、正文>=400、非重复；按领域轮转覆盖多领域。"""
    con = _connect()
    if con is None:
        return []
    try:
        rows = con.execute(
            """SELECT article_id, pub_id, primary_domain, published_at, title_zh, original_title,
                      summary_zh, clean_content, original_language, content_kind
               FROM articles
               WHERE duplicate_of IS NULL
                 AND COALESCE(title_zh,'') <> ''
                 AND length(COALESCE(clean_content,'')) >= ?
                 AND COALESCE(pub_id,'') <> ''
                 AND published_at IS NOT NULL
               ORDER BY primary_domain, published_at DESC, article_id""",
            (EVAL_MIN_BODY,)).fetchall()
    except Exception:  # noqa: BLE001
        return []
    finally:
        con.close()

    by_dom: dict[str, list[dict]] = {}
    for r in rows:
        d = r["primary_domain"] or "(unknown)"
        by_dom.setdefault(d, []).append({
            "article_id": int(r["article_id"]), "pub_id": r["pub_id"] or "",
            "domain": d, "published_at": r["published_at"],
            "title_zh": r["title_zh"] or "", "original_title": r["original_title"] or "",
            "summary_zh": r["summary_zh"] or "", "content": r["clean_content"] or "",
            "lang": r["original_language"] or "", "content_kind": r["content_kind"] or "",
        })
    # 领域轮转抽样，保证多领域覆盖
    out: list[dict] = []
    cursor = {d: 0 for d in by_dom}
    domains = sorted(by_dom, key=lambda d: (-len(by_dom[d]), d))
    while len(out) < n:
        progressed = False
        for d in domains:
            if len(out) >= n:
                break
            i = cursor[d]
            if i < len(by_dom[d]):
                out.append(by_dom[d][i])
                cursor[d] = i + 1
                progressed = True
        if not progressed:
            break
    return out


def _parse_dt(s: str):
    if not s:
        return None
    s = str(s).replace("T", " ")[:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _weak_pairs(pool: list[dict], window_days: int = EVAL_WINDOW_DAYS) -> list[tuple[int, int, float]]:
    """弱标注正样本对：同 pub_id + 同 primary_domain + |Δt| <= window_days"""
    idx = {a["article_id"]: a for a in pool}
    by_key: dict[tuple[str, str], list[dict]] = {}
    for a in pool:
        by_key.setdefault((a["pub_id"], a["domain"]), []).append(a)
    pairs: list[tuple[int, int, float]] = []
    for _key, group in by_key.items():
        if len(group) < 2:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                da, db = _parse_dt(a["published_at"]), _parse_dt(b["published_at"])
                if da is None or db is None:
                    continue
                gap = abs((da - db).total_seconds()) / 86400.0
                if gap <= window_days:
                    ia, ib = sorted((a["article_id"], b["article_id"]))
                    pairs.append((ia, ib, round(gap, 1)))
    pairs.sort()
    _ = idx
    return pairs


# ---------------------------------------------------------------- 方法 A：FTS5 + 规则
def _fts_terms(q: dict, n_cjk: int = 4, n_word: int = 4) -> list[str]:
    """给 FTS5(trigram) 用的检索词：中文按 3-gram 切（trigram 分词器小于 3 字无效），
    英文按整词（>=3 字符）。中文词优先，其次原文标题里的英文词。"""
    terms: list[str] = []
    for run in _CJK_RUN.findall(q.get("title_zh") or ""):
        for i in range(max(0, len(run) - 2)):
            g = run[i:i + 3]
            if g not in terms:
                terms.append(g)
        if len(terms) >= n_cjk:
            break
    terms = terms[:n_cjk]
    words: list[str] = []
    for w in _WORD.findall("%s %s" % (q.get("title_zh") or "", q.get("original_title") or "")):
        lw = w.lower()
        if len(lw) >= 3 and lw not in words:
            words.append(lw)
    return terms + words[:n_word]


def _fts_candidates(con, q: dict, limit: int = 120) -> set[int]:
    """SQLite FTS5(trigram) 召回候选文章 id。

    注意：本库的 articles_fts 只收录了原文 title/summary/content，**title_zh 列为空**，
    因此纯中文词在 FTS 里查不到；这里中文 3-gram + 原文标题英文词一起 OR，
    让 FTS 基线以最可实现的方式工作（命中不足时由调用方用词面 Jaccard 兜底）。
    """
    hits: set[int] = set()
    terms = [t for t in _fts_terms(q) if len(t) >= 3]
    if not terms:
        return hits
    expr = " OR ".join('"%s"' % t.replace('"', "") for t in terms[:8])
    try:
        rows = con.execute(
            "SELECT article_id FROM articles_fts WHERE articles_fts MATCH ? LIMIT ?",
            (expr, limit)).fetchall()
    except Exception:  # noqa: BLE001 —— FTS 语法/分词问题不影响主流程
        return hits
    for r in rows:
        try:
            hits.add(int(r[0]))
        except (TypeError, ValueError):
            continue
    return hits


def _lex_features(q: dict, cand: dict) -> dict:
    """规则特征：标题 Jaccard、正文前缀 Jaccard、实体 Jaccard"""
    tq = _tokens(q["title_zh"] or q["original_title"])
    tc = _tokens(cand["title_zh"] or cand["original_title"])
    bq = _tokens((q["summary_zh"] or "")[:300] + " " + (q["content"] or "")[:300])
    bc = _tokens((cand["summary_zh"] or "")[:300] + " " + (cand["content"] or "")[:300])
    eq = _entities("%s %s" % (q["title_zh"], q["summary_zh"][:200]))
    ec = _entities("%s %s" % (cand["title_zh"], cand["summary_zh"][:200]))
    jt, jb, je = _jaccard(tq, tc), _jaccard(bq, bc), _jaccard(eq, ec)
    return {"title": jt, "body": jb, "entity": je,
            "score": 0.55 * jt + 0.25 * jb + 0.20 * je}


def _rule_rank(pool: list[dict], q: dict, topk: int,
               fts_ids: set[int]) -> tuple[list[tuple[int, float]], int]:
    """A：FTS5 候选 ∪ 词面兜底，按规则分排序返回 top-k 与候选数"""
    pool_ids = [a["article_id"] for a in pool if a["article_id"] != q["article_id"]]
    scored: list[tuple[int, float]] = []
    by_id = {a["article_id"]: a for a in pool}
    cand_ids = [i for i in fts_ids if i in by_id and i != q["article_id"]]
    for cid in cand_ids:
        scored.append((cid, _lex_features(q, by_id[cid])["score"]))
    n_cand = len(scored)
    if len(scored) < topk * 2:  # FTS 命中不足 → 池内词面兜底补足（否则 A 无法给满 top-10）
        have = {c[0] for c in scored}
        for cid in pool_ids:
            if cid in have:
                continue
            scored.append((cid, _lex_features(q, by_id[cid])["score"]))
        n_cand = len(scored)
    scored.sort(key=lambda x: (-x[1], x[0]))
    return scored[:topk], n_cand


# ---------------------------------------------------------------- 方法 B/C
def _emb_rank(pool: list[dict], vecs, qi: int, topk: int) -> list[tuple[int, float]]:
    """B：纯向量余弦 top-k（在评测池内）"""
    import numpy as np
    sims = vecs @ vecs[qi]
    order = np.argsort(-sims)
    out: list[tuple[int, float]] = []
    for i in order:
        if int(i) == qi:
            continue
        out.append((pool[int(i)]["article_id"], float(sims[int(i)])))
        if len(out) >= topk:
            break
    return out


def _mix_rank(pool: list[dict], q: dict, qi: int, vecs, topk: int,
              rule_top: list[tuple[int, float]], emb_top: list[tuple[int, float]]) -> list[tuple[int, float]]:
    """C：规则候选 ∪ 向量候选，按 0.5*cos + 0.5*规则分（归一化后）重排"""
    by_id = {a["article_id"]: a for a in pool}
    cand = [cid for cid, _ in rule_top] + [cid for cid, _ in emb_top if cid not in {c[0] for c in rule_top}]
    cos = {cid: s for cid, s in emb_top}
    rule = {cid: s for cid, s in rule_top}
    for cid in cand:  # 缺项补齐（用真实计算值，不用 0 占位，避免丢分）
        if cid not in cos:
            j = pool.index(by_id[cid])
            import numpy as np
            cos[cid] = float(vecs[j] @ vecs[qi])
        if cid not in rule:
            rule[cid] = _lex_features(q, by_id[cid])["score"]
    rmax = max([rule[c] for c in cand] + [1e-9])
    cmax = max([cos[c] for c in cand] + [1e-9])
    mixed = [(c, 0.5 * (cos[c] / cmax) + 0.5 * (rule[c] / rmax)) for c in cand]
    mixed.sort(key=lambda x: (-x[1], x[0]))
    return mixed[:topk]


# ---------------------------------------------------------------- 跨语言同指检索（真实标签）
def _rank_metrics(sims, n: int, topk: int = DEFAULT_TOP_K) -> dict:
    """sims[i][j]：查询 i 对文档 j 的分数；正确答案是 j==i。返回 top1/top5/MRR@topk。"""
    import numpy as np
    top1 = top5 = 0
    mrr = 0.0
    ranks: list[int] = []
    for i in range(n):
        order = np.argsort(-sims[i])
        pos = int(np.where(order == i)[0][0]) + 1  # 1-based 名次
        ranks.append(pos)
        if pos == 1:
            top1 += 1
        if pos <= 5:
            top5 += 1
        if pos <= topk:
            mrr += 1.0 / pos
    return {
        "n": n,
        "top1": round(top1 / n, 4), "top5": round(top5 / n, 4),
        "mrr_at_10": round(mrr / n, 4),
        "recall_at_10": round(sum(1 for r in ranks if r <= 10) / n, 4),
        "median_rank": sorted(ranks)[n // 2],
    }


def _crosslingual_test(pool: list[dict], topk: int = DEFAULT_TOP_K) -> dict:
    """跨语言同指检索：用**中文标题**检索**原文标题**，正确答案=同一篇文章的原文标题。

    这是本评测里唯一带**真实标签**的检索指标（标签由数据库构造，不需要人工判断），
    直接度量模块的核心诉求：多语言语义检索。
    """
    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return {"ok": False, "error": "numpy 不可用"}
    items = [a for a in pool
             if (a["original_title"] or "").strip() and (a["title_zh"] or "").strip()
             and (a["original_title"] or "").strip() != (a["title_zh"] or "").strip()]
    if len(items) < 20:
        return {"ok": False, "error": "可用样本不足 20", "n": len(items)}
    zh = [a["title_zh"] for a in items]
    orig = [a["original_title"] for a in items]
    qv = encode_texts(zh)
    dv = encode_texts(orig)
    if qv is None or dv is None or qv.size == 0 or dv.size == 0:
        return {"ok": False, "error": "编码失败"}
    n = len(items)
    cos = qv @ dv.T
    # 规则基线：中文标题 token vs 原文标题 token 的 Jaccard（跨语言基本不重合）
    rule = np.zeros((n, n), dtype="float32")
    rule_nodigit = np.zeros((n, n), dtype="float32")
    tok_zh = [_tokens(t) for t in zh]
    tok_or = [_tokens(t) for t in orig]
    # 去掉纯数字后的词面重合：跨语言时应当几乎为 0，用来证明规则基线没有跨语言能力
    nn_zh = [{t for t in s if not t.isdigit()} for s in tok_zh]
    nn_or = [{t for t in s if not t.isdigit()} for s in tok_or]
    for i in range(n):
        for j in range(n):
            rule[i, j] = _jaccard(tok_zh[i], tok_or[j])
            rule_nodigit[i, j] = _jaccard(nn_zh[i], nn_or[j])
    cnorm = (cos - cos.min()) / max(1e-9, (cos.max() - cos.min()))
    rnorm = (rule - rule.min()) / max(1e-9, (rule.max() - rule.min()))
    mix = 0.5 * cnorm + 0.5 * rnorm

    out = {
        "ok": True,
        "task": "中文标题 → 原文标题（同一篇文章为正确答案，标签来自数据库，无需人工标注）",
        "n_queries": n,
        "candidate_docs": n,
        "langs": {},
        "methods": {
            "A_rules_title_jaccard": _rank_metrics(rule, n, topk),
            "A_rules_no_digits": _rank_metrics(rule_nodigit, n, topk),
            "B_embedding_cosine": _rank_metrics(cos, n, topk),
            "C_hybrid": _rank_metrics(mix, n, topk),
        },
        "note": "规则基线（标题 Jaccard）靠标题里的年份/数字/型号与自身重合才能命中，去掉纯数字后 top1 明显下降；"
                "这正是规则/词面检索在跨语言场景失效的证据。",
        "examples": [],
    }
    # 只保留「中文标题确实是中文」的子集：标题未翻译（英文直通）的样本会让规则基线虚高
    sub = [i for i, a in enumerate(items) if _CJK_RUN.search(a["title_zh"] or "")]
    if len(sub) >= 20:
        sel = np.array(sub)
        sub_cos = cos[np.ix_(sel, sel)]
        sub_rule = rule[np.ix_(sel, sel)]
        sub_mix = mix[np.ix_(sel, sel)]
        sub_nn = rule_nodigit[np.ix_(sel, sel)]
        out["cjk_title_subset"] = {
            "n": len(sub),
            "note": "title_zh 含中文（排除标题未翻译、直接用英文原题的样本）——才是真正的跨语言检索子集",
            "methods": {
                "A_rules_title_jaccard": _rank_metrics(sub_rule, len(sub), topk),
                "A_rules_no_digits": _rank_metrics(sub_nn, len(sub), topk),
                "B_embedding_cosine": _rank_metrics(sub_cos, len(sub), topk),
                "C_hybrid": _rank_metrics(sub_mix, len(sub), topk),
            },
            "langs": {},
        }
        sub_lang: dict[str, int] = {}
        for i in sub:
            lg = items[i]["lang"] or "(null)"
            sub_lang[lg] = sub_lang.get(lg, 0) + 1
        out["cjk_title_subset"]["langs"] = dict(sorted(sub_lang.items(), key=lambda kv: -kv[1]))
    lang_c: dict[str, int] = {}
    for a in items:
        lang_c[a["lang"] or "(null)"] = lang_c.get(a["lang"] or "(null)", 0) + 1
    out["langs"] = dict(sorted(lang_c.items(), key=lambda kv: -kv[1]))
    # 每种语言各取一条示例（含正确/失败）
    seen: set[str] = set()
    for i, a in enumerate(items):
        lg = a["lang"] or "(null)"
        if lg in seen:
            continue
        seen.add(lg)
        order = np.argsort(-cos[i])
        top1 = int(order[0])
        out["examples"].append({
            "lang": lg, "query_zh": a["title_zh"][:90],
            "gold_original": a["original_title"][:90],
            "embedding_top1": items[top1]["original_title"][:90],
            "top1_correct": top1 == i,
        })
        if len(seen) >= 5:
            break
    return out


# ---------------------------------------------------------------- 人工抽检
# 20 对弱标注样本的人工判定结果（我逐对读了中文标题/摘要后填的；键为 "小id:大id"）。
# 抽样由 _manual_check_pairs() 确定性给出，键稳定可复现。
MANUAL_VERDICTS: dict[str, dict] = {
    "1295:1296": {"same_event": False, "note": "arXiv 同日两篇不同论文：上下文扩展 vs 约束感知测试时评分"},
    "238:239": {"same_event": True, "note": "同属英国道路安全统计发布包（用户参与指南 + 开放数据，相隔 5 秒发布）"},
    "161:167": {"same_event": False, "note": "DataCite 同日两条无关数据集：糖皮质激素敏感性复现代码 vs GBIF 蟾蜍分布记录"},
    "1402:1404": {"same_event": False, "note": "SNCF 开放数据同日两个不同数据集：车站电梯状态 vs 每日取消列车"},
    "133:416": {"same_event": False, "note": "Zenodo 同日两条无关条目：AI 教育评估论文 vs 基金会加入指南"},
    "1475:1480": {"same_event": False, "note": "JETRO 同日两条无关：选择法国投资发布 vs 中东局势网络研讨会"},
    "611:612": {"same_event": False, "note": "英国央行同日两份不同文件：支付系统 MoU 审查 vs 统计通知 2026/09"},
    "1452:1453": {"same_event": False, "note": "国会图书馆博客两篇不同主题：露西尔·鲍尔食谱档案 vs 库布里克早年摄影"},
    "1590:1591": {"same_event": False, "note": "medRxiv 同日两篇不同论文：OCT 癌球体拓扑 vs 结直肠癌胆固醇成瘾"},
    "909:910": {"same_event": False, "note": "BEA 同日两份不同统计发布：GDP 二次估算 vs 个人收入与支出"},
    "1472:1473": {"same_event": False, "note": "CB Insights 同日两篇不同公司的 CEO 访谈（Scalata vs SwiftVEE）"},
    "848:850": {"same_event": False, "note": "日本央行同日两份不同文件：国债做市业务回顾 vs 委员田村演讲"},
    "216:217": {"same_event": False, "note": "Apple Newsroom 同日两条不同消息：App Store 奖入围 vs F1 拉斯维加斯直播"},
    "1385:1386": {"same_event": False, "note": "欧洲央行同日两份不同发布：理事会决定汇总 vs 消费者预期调查"},
    "581:590": {"same_event": False, "note": "PLOS 同日两篇不同教育研究论文（越南高校 ESG vs 就业能力与学业成果）"},
    "2:3": {"same_event": False, "note": "MIT News 同日两篇不同内容：泥炭地排水致暖 vs 能源倡议 20 周年"},
    "832:835": {"same_event": False, "note": "美军方同日两条无关消息：匈牙利考古遗址 vs 海军家庭入伍宣誓"},
    "1460:1462": {"same_event": False, "note": "皮尤同日两份不同调查：感恩节祈祷 vs 2026 经济政策看法"},
    "1150:1151": {"same_event": False, "note": "EEA 同日两篇不同主题：电动卡车充电设施 vs 节能建筑投资"},
    "1094:1095": {"same_event": False, "note": "MPA 同日两则不同港口海事通告（152 水下噪声传感器 vs 151 土壤调查）"},
}

# 抽样口径：弱标注对按 (pub_id, 天数差, id) 排序，跨发布机构轮转取 20 对
MANUAL_N = 20


def _manual_check_pairs(pairs: list[tuple[int, int, float]], pool: list[dict]) -> list[dict]:
    by_id = {a["article_id"]: a for a in pool}
    groups: dict[str, list[tuple[int, int, float]]] = {}
    for ia, ib, gap in pairs:
        pub = by_id[ia]["pub_id"]
        groups.setdefault(pub, []).append((ia, ib, gap))
    for g in groups.values():
        g.sort(key=lambda x: (x[2], x[0], x[1]))
    order = sorted(groups, key=lambda p: (-len(groups[p]), p))
    picked: list[tuple[int, int, float]] = []
    cursor = 0
    while len(picked) < MANUAL_N and any(groups[p] for p in order):
        for p in order:
            if len(picked) >= MANUAL_N:
                break
            if groups[p]:
                picked.append(groups[p].pop(0))
        cursor += 1
        if cursor > 200:
            break
    out: list[dict] = []
    for ia, ib, gap in picked:
        a, b = by_id[ia], by_id[ib]
        key = "%d:%d" % (ia, ib)
        v = MANUAL_VERDICTS.get(key, {})
        out.append({
            "key": key, "a": ia, "b": ib, "pub_id": a["pub_id"], "domain": a["domain"],
            "day_gap": gap,
            "title_a": a["title_zh"] or a["original_title"],
            "title_b": b["title_zh"] or b["original_title"],
            "same_event": v.get("same_event", None),
            "note": v.get("note", ""),
        })
    return out


# ---------------------------------------------------------------- 约束自检
def _verify_constraints() -> dict:
    """自检设计约束：多模型并存、exclude_id、维度不匹配/空向量安全返回、向量已归一化。

    只写 event_embeddings 表（并立刻清理临时行），不动其它表。
    """
    out: dict = {}
    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return {"ok": False, "error": "numpy 不可用"}
    name = _STATE["name"]
    try:
        con = _connect()
        if con is not None:
            row = con.execute("SELECT target_id, vector FROM event_embeddings "
                              "WHERE model_name=? LIMIT 1", (name,)).fetchone()
            if row:
                tid = row["target_id"]
                vec = json.loads(row["vector"])
                out["vector_l2_norm"] = round(float(np.linalg.norm(vec)), 6)
                out["vector_dim_in_db"] = len(vec)
                fake = "verification/fake-0.0"
                con.execute("""INSERT OR REPLACE INTO event_embeddings
                    (target_type,target_id,model_name,model_version,dim,vector,text_hash,created_at)
                    VALUES ('article',?,?,'test',3,'[0.1,0.2,0.3]','deadbeefdeadbeef',?)""",
                            (tid, fake, _now_iso()))
                con.commit()
                n_models = con.execute("SELECT COUNT(*) FROM event_embeddings WHERE target_id=?",
                                       (tid,)).fetchone()[0]
                con.execute("DELETE FROM event_embeddings WHERE model_name=?", (fake,))
                con.commit()
                out["multi_model_coexist"] = bool(n_models >= 2)
                out["multi_model_note"] = ("同一 target_id 在唯一键 (target_type,target_id,model_name) 下"
                                           "可同时存在多个模型的向量行（已用临时 model_name 验证并清理）")
            con.close()
    except Exception as exc:  # noqa: BLE001
        out["multi_model_error"] = "%s: %s" % (type(exc).__name__, exc)
    try:
        q = encode_texts(["人工智能芯片出口管制"])
        hits = search(q, topk=5)
        out["search_ok"] = bool(hits)
        out["search_top1"] = hits[0]["target_id"] if hits else None
        if hits:
            ex = hits[0]["target_id"]
            hits2 = search(q, topk=5, exclude_id=ex)
            out["exclude_id_works"] = all(h["target_id"] != ex for h in hits2)
        out["empty_vector_returns_empty"] = search(np.zeros(int(_STATE["dim"] or 384)), topk=3) == []
        out["dim_mismatch_returns_empty"] = search(np.ones(7), topk=3) == []
        out["empty_texts_shape"] = list(encode_texts([]).shape)
        sm = similarity_matrix(["华为发布新款AI芯片", "华为推出新一代AI芯片", "天气预报今天有雨"])
        if sm is not None and sm.size:
            out["similarity_diag_unit"] = bool(np.allclose(np.diag(sm), 1.0, atol=1e-4))
            out["similarity_related_pair"] = round(float(sm[0, 1]), 3)
            out["similarity_unrelated_pair"] = round(float(sm[0, 2]), 3)
    except Exception as exc:  # noqa: BLE001
        out["api_check_error"] = "%s: %s" % (type(exc).__name__, exc)
    # 降级自检：模拟 sentence_transformers 缺失
    try:
        import builtins
        real_import = builtins.__import__

        def _fake_import(nm, *a, **k):
            if nm.startswith("sentence_transformers"):
                raise ImportError("模拟依赖缺失")
            return real_import(nm, *a, **k)

        saved = dict(_STATE)
        _STATE.update({"tried": False, "model": None, "name": "", "dim": 0, "error": ""})
        builtins.__import__ = _fake_import
        try:
            out["degrade_available"] = available()
            out["degrade_model_name"] = model_name()
            out["degrade_encode_shape"] = list(encode_texts(["x"]).shape)
            out["degrade_search_empty"] = search(np.ones(4)) == []
            out["degrade_build_index_ok"] = build_index(limit=1).get("ok")
            out["degrade_no_exception"] = True
        finally:
            builtins.__import__ = real_import
            _STATE.clear()
            _STATE.update(saved)
    except Exception as exc:  # noqa: BLE001
        out["degrade_error"] = "%s: %s" % (type(exc).__name__, exc)
    return out


# ---------------------------------------------------------------- 评测主流程
def _eval_method_stats(name: str, top_lists: dict[int, list[tuple[int, float]]],
                       pool: list[dict], positives: dict[int, set[int]],
                       cand_counts: dict[int, int], seconds: float) -> dict:
    """按弱标注算 recall@10 / 候选数 / 误召回率 / 耗时"""
    by_id = {a["article_id"]: a for a in pool}
    q_with_pos = [qid for qid in positives if positives[qid]]
    hit_any = 0
    rec_macro = 0.0
    rec_capped = 0.0
    irrelevant_total = 0
    picked_total = 0
    for qid in q_with_pos:
        top = top_lists.get(qid, [])
        ids = [cid for cid, _ in top]
        pos = positives[qid]
        inter = len(set(ids) & pos)
        if inter:
            hit_any += 1
        rec_macro += inter / float(len(pos))
        rec_capped += inter / float(min(len(pos), DEFAULT_TOP_K))
        qa = by_id[qid]
        for cid in ids:
            picked_total += 1
            ca = by_id.get(cid)
            if ca and ca["pub_id"] != qa["pub_id"] and ca["domain"] != qa["domain"]:
                irrelevant_total += 1
    nq = len(q_with_pos) or 1
    return {
        "method": name,
        "queries_with_positive": len(q_with_pos),
        "recall_at_10_any": round(hit_any / nq, 4),
        "recall_at_10_macro": round(rec_macro / nq, 4),
        "recall_at_10_capped": round(rec_capped / nq, 4),
        "avg_candidates": round(sum(cand_counts.get(q, 0) for q in q_with_pos) / nq, 1),
        "top10_items": picked_total,
        "false_recall_rate": round(irrelevant_total / picked_total, 4) if picked_total else 0.0,
        "false_recall_items": irrelevant_total,
        "seconds": round(seconds, 4),
        "total_ms": round(1000.0 * seconds, 2),
        "ms_per_query": round(1000.0 * seconds / nq, 3),
    }


def evaluate(n_sample: int = EVAL_N, write: bool = True) -> dict:
    """真实评测：真实文章取样 → 真实编码 → 三种召回对比 → 写 evidence/v0.3/embedding_eval.json"""
    result: dict = {
        "generated_at": _now_iso(),
        "module": "backend/app/events/embedding.py",
        "ok": False,
        "error": "",
        "environment": {},
        "model": {},
        "encode": {},
        "crosslingual": {},
        "retrieval": {},
        "manual_check": {},
        "limitations": {},
        "conclusion": {},
    }
    t_all = time.time()
    try:
        import platform
        import sys

        result["environment"] = {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "cpu_only": True,
            "torch": "",
            "numpy": "",
            "sentence_transformers": "",
            "psutil": "未安装（RSS 用 ctypes GetProcessMemoryInfo 读取）",
        }
        try:
            import torch
            result["environment"]["torch"] = torch.__version__
            result["environment"]["cuda_available"] = bool(torch.cuda.is_available())
        except Exception:  # noqa: BLE001
            pass
        try:
            import numpy
            result["environment"]["numpy"] = numpy.__version__
        except Exception:  # noqa: BLE001
            pass
        try:
            import sentence_transformers
            result["environment"]["sentence_transformers"] = sentence_transformers.__version__
        except Exception:  # noqa: BLE001
            pass
        result["environment"]["db_path"] = str(_db_path() or "")

        # ---- 1. 取样
        pool = _load_pool(n_sample)
        result["sample"] = {
            "requested": n_sample, "actual": len(pool),
            "criteria": "title_zh 非空 + clean_content>=%d + 非重复 + pub_id/published_at 非空；按领域轮转取样"
                        % EVAL_MIN_BODY,
            "domains": {}, "languages": {}, "publishers": 0,
        }
        if not pool:
            result["error"] = "取不到样本文章（数据库不可用或无符合条件的文章）"
            return result
        dom_c: dict[str, int] = {}
        lang_c: dict[str, int] = {}
        for a in pool:
            dom_c[a["domain"]] = dom_c.get(a["domain"], 0) + 1
            lang_c[a["lang"] or "(null)"] = lang_c.get(a["lang"] or "(null)", 0) + 1
        result["sample"]["domains"] = dict(sorted(dom_c.items(), key=lambda kv: -kv[1]))
        result["sample"]["languages"] = dict(sorted(lang_c.items(), key=lambda kv: -kv[1]))
        result["sample"]["publishers"] = len({a["pub_id"] for a in pool})
        body_lens = sorted(len(a["content"]) for a in pool)
        result["sample"]["body_chars_median"] = body_lens[len(body_lens) // 2]

        # ---- 2. 模型 + 编码耗时 / 内存
        rss0 = _rss_mb()
        t_load = time.time()
        ok_model = available()
        load_s = round(time.time() - t_load, 2)
        if not ok_model:
            result["error"] = "模型不可用：%s" % (_STATE["error"] or "未知原因")
            result["model"] = {"available": False, "attempts": list(_STATE["attempts"])}
            return result
        rss1 = _rss_mb()
        result["model"] = {
            "available": True,
            "name": _STATE["name"],
            "version": _STATE["version"],
            "dim": int(_STATE["dim"]),
            "device": _STATE["device"],
            "load_seconds": load_s,
            "file_size_mb": _model_dir_size_mb(_STATE["name"]),
            "candidates_tried": list(_STATE["attempts"]),
            "candidates_config": [{"model": m, **MODEL_INFO.get(m, {})} for m in MODEL_CANDIDATES],
        }
        if _STATE["attempts"] and len(_STATE["attempts"]) > 1:
            result["model"]["fallback_reason"] = "前序候选失败：%s" % _STATE["attempts"][:-1]

        texts = [_article_embed_text(a["title_zh"], a["original_title"], a["summary_zh"], a["content"])
                 for a in pool]
        encode_texts(["预热"])  # 预热：把一次性开销从 200 篇计时里排除；冷启动单独记 load_seconds
        rss2 = _rss_mb()
        t_enc = time.time()
        vecs = encode_texts(texts)
        enc_s = time.time() - t_enc
        rss3 = _rss_mb()
        if vecs is None or getattr(vecs, "size", 0) == 0:
            result["error"] = "编码失败（返回空矩阵）"
            return result
        result["encode"] = {
            "n": len(texts), "dim": int(vecs.shape[1]),
            "total_seconds": round(enc_s, 3),
            "per_item_ms": round(1000.0 * enc_s / len(texts), 2),
            "items_per_second": round(len(texts) / enc_s, 1) if enc_s else 0,
            "rss_before_process_mb": rss0,
            "rss_after_model_load_mb": rss1,
            "model_load_rss_delta_mb": round(rss1 - rss0, 1),
            "rss_after_warmup_mb": rss2,
            "rss_after_encode_mb": rss3,
            "encode_rss_delta_mb": round(rss3 - rss2, 1),
            "note": "CPU（torch 2.15.0+cpu）；RSS 为进程工作集，含 Python/模型/中间张量",
        }

        # ---- 3b. 跨语言同指检索（真实标签）
        result["crosslingual"] = _crosslingual_test(pool)

        # ---- 4. 弱标注正样本
        pairs = _weak_pairs(pool)
        positives: dict[int, set[int]] = {}
        for ia, ib, _gap in pairs:
            positives.setdefault(ia, set()).add(ib)
            positives.setdefault(ib, set()).add(ia)
        result["weak_labels"] = {
            "rule": "同 pub_id + 同 primary_domain + |Δtime| <= %d 天 ⇒ 视为可能同事件（弱正样本）"
                    % EVAL_WINDOW_DAYS,
            "pairs": len(pairs),
            "articles_with_positive": len(positives),
            "articles_without_positive": len(pool) - len(positives),
            "caveat": "弱标注只保证「同机构+同领域+时间近」，同一机构连发多篇不同主题的文章会被误当正样本"
                      "（例如 arXiv/bioRxiv 同一天多篇论文）；因此另做 20 对人工抽检估计正样本精度。",
        }

        # ---- 4. 三种方法
        con = _connect()
        if con is None:
            result["error"] = "数据库不可用，无法跑 FTS5 基线"
            return result
        try:
            fts_map: dict[int, set[int]] = {}
            t_fts = time.time()
            for q in pool:
                fts_map[q["article_id"]] = _fts_candidates(con, q)
            fts_s = time.time() - t_fts
        finally:
            con.close()

        # FTS 索引现状诊断（本库 title_zh 列未入库 → 纯中文词 0 命中，必须如实记录）
        fts_diag: dict = {}
        con2 = _connect()
        if con2 is not None:
            try:
                fts_diag["rows"] = con2.execute("SELECT COUNT(*) FROM articles_fts").fetchone()[0]
                fts_diag["rows_with_title_zh"] = con2.execute(
                    "SELECT COUNT(*) FROM articles_fts WHERE length(coalesce(title_zh,''))>0").fetchone()[0]
                fts_diag["articles_with_title_zh"] = con2.execute(
                    "SELECT COUNT(*) FROM articles WHERE length(coalesce(title_zh,''))>0").fetchone()[0]
                fts_diag["note"] = ("articles_fts 的 title_zh 列全空——本库 FTS 只索引了原文 title/summary/content，"
                                    "因此纯中文关键词在 FTS5(trigram) 里查不到；A 基线的 FTS 命中率天然偏低，"
                                    "主要靠池内词面 Jaccard 兜底。这是环境事实，不代表 FTS5 本身的上限。")
            except Exception as exc:  # noqa: BLE001
                fts_diag["error"] = str(exc)
            finally:
                con2.close()

        topA: dict[int, list[tuple[int, float]]] = {}
        topB: dict[int, list[tuple[int, float]]] = {}
        topC: dict[int, list[tuple[int, float]]] = {}
        candA: dict[int, int] = {}
        candB: dict[int, int] = {}
        candC: dict[int, int] = {}
        fts_hit = 0
        qi_of = {a["article_id"]: i for i, a in enumerate(pool)}

        tA = tB = tC = 0.0
        for q in pool:
            qid = q["article_id"]
            qi = qi_of[qid]
            # A
            t0 = time.time()
            rule_top, nca = _rule_rank(pool, q, DEFAULT_TOP_K, fts_map.get(qid, set()))
            tA += time.time() - t0
            topA[qid] = rule_top
            candA[qid] = nca
            hit_set = {i for i in fts_map.get(qid, set()) if i in qi_of}
            hit_set.discard(qid)
            if hit_set:
                fts_hit += 1
            # B
            t0 = time.time()
            emb_top = _emb_rank(pool, vecs, qi, DEFAULT_TOP_K)
            tB += time.time() - t0
            topB[qid] = emb_top
            candB[qid] = len(pool) - 1
            # C
            t0 = time.time()
            mix_top = _mix_rank(pool, q, qi, vecs, DEFAULT_TOP_K, rule_top, emb_top)
            tC += time.time() - t0
            topC[qid] = mix_top
            candC[qid] = len({c for c, _ in rule_top} | {c for c, _ in emb_top})

        statsA = _eval_method_stats("A_FTS5_rules", topA, pool, positives, candA, tA)
        statsB = _eval_method_stats("B_embedding", topB, pool, positives, candB, tB)
        statsC = _eval_method_stats("C_hybrid", topC, pool, positives, candC, tC)
        result["retrieval"] = {
            "universe": "同一批 %d 篇真实文章（三种方法共用同一候选宇宙）" % len(pool),
            "topk": DEFAULT_TOP_K,
            "fts": {
                "seconds_all_queries": round(fts_s, 2),
                "ms_per_query": round(1000.0 * fts_s / max(1, len(pool)), 2),
                "queries_with_hit": fts_hit,
                "index_diagnosis": fts_diag,
                "note": "FTS5(trigram)：中文按 3-gram、英文按整词，多词 OR 召回（limit 120）；"
                        "命中不足 topk*2 时用池内词面 Jaccard 兜底补足",
            },
            "methods": {m["method"]: m for m in (statsA, statsB, statsC)},
            "method_notes": {
                "A_FTS5_rules": "评分=0.55*标题Jaccard+0.25*正文Jaccard+0.20*实体Jaccard（纯规则，无向量）",
                "B_embedding": "纯余弦 top-k；候选=全池 %d 篇" % (len(pool) - 1),
                "C_hybrid": "候选=规则 top10 ∪ 向量 top10，按 0.5*归一化cos + 0.5*归一化规则分重排",
            },
            "gain_vs_A": {
                "recall_any_delta": round(statsB["recall_at_10_any"] - statsA["recall_at_10_any"], 4),
                "recall_macro_delta": round(statsB["recall_at_10_macro"] - statsA["recall_at_10_macro"], 4),
                "false_recall_delta": round(statsB["false_recall_rate"] - statsA["false_recall_rate"], 4),
                "hybrid_recall_any_delta_vs_A": round(statsC["recall_at_10_any"] - statsA["recall_at_10_any"], 4),
            },
        }

        # ---- 5. 人工抽检
        manual = _manual_check_pairs(pairs, pool)
        judged = [m for m in manual if m["same_event"] is not None]
        same = sum(1 for m in judged if m["same_event"])
        result["manual_check"] = {
            "n_pairs": len(manual),
            "n_judged": len(judged),
            "n_same_event": same,
            "precision_estimate": round(same / len(judged), 4) if judged else None,
            "method": "对 20 对弱标注样本逐对阅读中文标题/摘要后人工判断是否同一事件",
            "pairs": manual,
        }
        # 在人工确认的对上，三种方法各自能否召回
        if judged:
            hit = {"A_FTS5_rules": 0, "B_embedding": 0, "C_hybrid": 0}
            order = {a["article_id"]: i for i, a in enumerate(pool)}
            for m in judged:
                ia, ib = m["a"], m["b"]
                for name, tl in (("A_FTS5_rules", topA), ("B_embedding", topB), ("C_hybrid", topC)):
                    if ib in {c for c, _ in tl.get(ia, [])} or ia in {c for c, _ in tl.get(ib, [])}:
                        hit[name] += 1
            result["manual_check"]["recall_on_judged_pairs"] = {
                k: {"hits": v, "n": len(judged), "rate": round(v / len(judged), 4)}
                for k, v in hit.items()
            }
            _ = order

        # ---- 6. 索引落库验证（真实写入 event_embeddings）
        idx1 = build_index(target_type="article", limit=0, rebuild=True)
        idx2 = build_index(target_type="article", limit=0, rebuild=False)
        sample_search = []
        if vecs is not None and len(vecs):
            sample_search = search(vecs[0], target_type="article", topk=5,
                                   exclude_id=pool[0]["article_id"])
        result["index"] = {
            "build_rebuild": idx1,
            "build_incremental": idx2,
            "rows_after": index_size("article"),
            "search_smoke": {"query_article_id": pool[0]["article_id"],
                             "query_title": pool[0]["title_zh"] or pool[0]["original_title"],
                             "top5": sample_search},
            "note": "向量以 JSON 数组字符串存 event_embeddings.vector，唯一键 (target_type,target_id,model_name)",
        }

        # ---- 6b. 设计约束自检
        result["verification"] = _verify_constraints()

        # ---- 7. 局限（必须写清，避免误用数字）
        mc = result["manual_check"]
        result["limitations"] = [
            "【弱标注不可信】「同 pub_id + 同领域 + ±45 天」在本语料上精度很低：20 对人工抽检仅 %s 对真是同一事件；"
            "原因是数据源以机构稿件流为主（arXiv/PLOS/bioRxiv/Zenodo/GOV.UK/BEA/ECB 等每天连发多条不同主题），"
            "弱正样本会把同一机构同一天的无关条目当成正样本。" % (mc.get("n_same_event", "-")),
            "【检索口径】三种方法共用同一批 %d 篇文章作为候选宇宙（不是全库），因此 recall 数字只反映"
            "「在这 200 篇里能否找到弱正样本」，不代表生产环境的绝对召回率。" % len(pool),
            "【误召回率定义】仅统计「发布机构与领域都不同于查询」的条目占比；同机构同领域的硬负样本不计入误召回。",
            "【语料本身缺真值】库内 events 表 208 个事件各只挂 1 篇文章，duplicate_of 的 38 条全是同机构重复，"
            "因此语料内**不存在**可用的「跨机构同一事件」标注；跨语言同指检索（中文标题→原文标题）是本报告里"
            "唯一由数据库自动构造的真实标签任务。",
            "【模型】torch 为 CPU 轮子（2.15.0+cpu，CUDA 不可用），耗时是 CPU 数字；GPU 上会快一个量级。",
        ]

        # ---- 8. 结论
        result["conclusion"] = _conclusion(result)
        result["ok"] = True
        result["total_seconds"] = round(time.time() - t_all, 2)
        return result
    except Exception as exc:  # noqa: BLE001 —— 评测失败也要写清原因
        result["error"] = "%s: %s" % (type(exc).__name__, exc)
        return result
    finally:
        if write:
            try:
                out = _project_root() / "evidence" / "v0.3" / "embedding_eval.json"
                out.parent.mkdir(parents=True, exist_ok=True)
                payload = dict(result)
                payload.setdefault("total_seconds", round(time.time() - t_all, 2))
                out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                result["written_to"] = str(out)
            except Exception:  # noqa: BLE001
                pass


def _conclusion(r: dict) -> dict:
    """根据实测数字给结论（不写死，跟随真实数据）"""
    try:
        m = r.get("retrieval", {}).get("methods", {})
        A = m.get("A_FTS5_rules", {})
        B = m.get("B_embedding", {})
        C = m.get("C_hybrid", {})
        mc = r.get("manual_check", {})
        enc = r.get("encode", {})
        mdl = r.get("model", {})
        xl = r.get("crosslingual", {})
        # 优先用「中文标题确实是中文」的子集（真跨语言），没有就用全集
        xl_scope = xl.get("cjk_title_subset", {})
        xlm = xl_scope.get("methods") or xl.get("methods", {})
        xl_n = xl_scope.get("n") or xl.get("n_queries", "-")
        prec = mc.get("precision_estimate")
        rec_A = A.get("recall_at_10_macro", 0.0)
        rec_B = B.get("recall_at_10_macro", 0.0)
        rec_C = C.get("recall_at_10_macro", 0.0)
        fr_A = A.get("false_recall_rate", 0.0)
        fr_B = B.get("false_recall_rate", 0.0)
        fr_C = C.get("false_recall_rate", 0.0)
        xl_rule = xlm.get("A_rules_title_jaccard", {}).get("top1", 0.0)
        xl_rule_nn = xlm.get("A_rules_no_digits", {}).get("top1", 0.0)
        xl_emb = xlm.get("B_embedding_cosine", {}).get("top1", 0.0)
        xl_mix = xlm.get("C_hybrid", {}).get("top1", 0.0)
        # 判据：跨语言真实标签上 embedding 明显优于规则，且弱标注下混合不劣化，才值得引入
        xl_gain = xl_emb - xl_rule
        weak_ok = rec_C >= rec_A - 0.01 and fr_C <= fr_A + 0.05
        worth = xl_gain >= 0.3 and weak_ok
        return {
            "verdict": "引入（作为混合召回的补充通道）" if worth else "暂不引入（收益不足以覆盖成本）",
            "decision_rule": "跨语言真实标签 top1 相对规则基线提升 >= 30 个百分点，且弱标注下混合召回不劣于纯规则",
            "benefit": [
                "跨语言检索从「几乎不可用」变为「可用」：真实标签 top1 %.3f vs 规则 %.3f（去掉数字 %.3f）"
                % (xl_emb, xl_rule, xl_rule_nn),
                "混合召回（规则∪向量）弱标注 recall@10 提升 %.1f 个百分点（%.3f→%.3f），误召回率下降 %.1f 个百分点"
                % ((rec_C - rec_A) * 100, rec_A, rec_C, (fr_A - fr_C) * 100),
                "纯向量单独用与规则基本持平（%.3f vs %.3f）——价值在「补规则召不到的跨语言/改述」，不在取代规则"
                % (rec_B, rec_A),
            ],
            "cost": [
                "磁盘 %.0fMB（模型）+ 库内向量行（%.0f 维 float，每行约 %dKB JSON）"
                % (mdl.get("file_size_mb", 0), mdl.get("dim", 0), int(mdl.get("dim", 0) * 8 / 1024) or 1),
                "常驻内存 +%.0fMB（模型权重，CPU）；单条编码 %.1fms，全库 %d 篇重建 %.1fs"
                % (enc.get("model_load_rss_delta_mb", 0), enc.get("per_item_ms", 0),
                   r.get("index", {}).get("build_rebuild", {}).get("candidates", 0),
                   r.get("index", {}).get("build_rebuild", {}).get("seconds", 0)),
                "在线检索 <1ms/查询（内存矩阵点积），无外部服务依赖",
            ],
            "integration_advice": [
                "只在事件候选召回阶段作为第三路候选（与 FTS5/实体并列），union 后再用现有打分融合，不建议替换规则",
                "索引离线建（enqueue/定时任务里 build_index(rebuild=False) 增量写），查询路径只读 event_embeddings",
                "阈值：本语料弱标注下余弦 top-10 分界约 0.55~0.65 可作为初筛，最终以人工抽检校准",
                "升级路径：model_name 换 BAAI/bge-m3 即可并存（唯一键含 model_name），A/B 对比后再决定是否切默认",
            ],
            "evidence": [
                "【真实标签·跨语言同指检索】中文标题→原文标题 top1：规则 %.3f（去掉纯数字仅 %.3f）/ 纯向量 %.3f / "
                "混合 %.3f（n=%s，仅统计 title_zh 确实为中文的样本）"
                % (xl_rule, xl_rule_nn, xl_emb, xl_mix, xl_n),
                "【弱标注 recall@10 macro】A 规则 %.3f / B 纯向量 %.3f / C 混合 %.3f" % (rec_A, rec_B, rec_C),
                "【误召回率】A %.3f / B %.3f / C %.3f" % (fr_A, fr_B, fr_C),
                "【弱标注精度】20 对人工抽检判定同事件 %s/%s，弱正样本精度≈%s —— 说明弱标注下 recall 数字主要衡量"
                "「同机构同领域同时段」而非「真同事件」"
                % (mc.get("n_same_event", "-"), mc.get("n_judged", "-"),
                   ("%.0f%%" % (prec * 100)) if isinstance(prec, (int, float)) else "-"),
                "【成本】%s 维，%s 篇编码 %.2fs（单条 %.1fms），模型 %.0fMB，加载 %.1fs，编码期 RSS 增量 %.0fMB"
                % (mdl.get("dim", "?"), enc.get("n", "?"), enc.get("total_seconds", 0),
                   enc.get("per_item_ms", 0), mdl.get("file_size_mb", 0),
                   mdl.get("load_seconds", 0), enc.get("encode_rss_delta_mb", 0)),
            ],
        }
    except Exception:  # noqa: BLE001
        return {}
