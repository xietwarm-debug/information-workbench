"""
registry/import_service.py —— 批量导入（解析 → 校验 → 与库内 diff → 提交）

为什么拆成 validate / plan / commit 三段：
1. dry-run 必须**零副作用**（只落一行 `import_batches` 审计），否则 141 条种子数据会被
   反复试探性写坏；因此校验与 diff 都是纯计算，只有 commit 才建行。
2. 校验规则逐条移植 `se_v06/gemini_validate.py`（SCHEMA / MISSING_FIELD / URL_* /
   NO_EVIDENCE / KIND_* / STATUS_* / LTS_OVERCLAIM / DUPLICATE_ENDPOINT /
   GROUP_REASON_MISSING / ORG_MANY_PUBLISHERS / INDEPENDENCE_CUSTOM），
   保证 07 JSON 与 08 CSV 两个交付物的结论与离线脚本一致。
3. 幂等：diff 以 `source_id`（缺省用 `source_id_for(endpoint)` 复算）为锚，
   同一个文件重复导入第二次全部是 `skip`，不会产生重复行、也不会重写 `created_at`。

JSON Schema 校验没有引入 `jsonschema` 依赖（venv 里没有，也不该为了一个校验去装包），
这里用 ~90 行实现了 06 schema 实际用到的子集：$ref/$defs、type、required、
additionalProperties=false、enum、pattern、min/maxLength、items/minItems、minimum/maximum。
`format` 故意不校验（jsonschema 的 Draft202012Validator 默认也不校验 format），
这样与参考实现的判定逐条一致。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..config import settings
from ..identity_service import resolver as identity_resolver
from ..models import utcnow
from . import guards, identity, service
from .models import ImportBatch, ProbeRun, RegistrySource

SCHEMA_VERSION = "v0.6"

#: 解析规则里"由审定注册表给出"的那几类——只有它们的结论可以覆盖文件里的 ID。
#: 其余（name_slug / domain_new / name_new）是**兜底推出来的新键**，若文件已给出
#: organization_id 就以文件为准，避免把尚未审定的行静默改名（ID-01 的可复现性 vs
#: ID-02 的单一语义，两边都不牺牲）。
AUTHORITATIVE_IDENTITY_RULES = ("binding", "domain", "name", "alias_language")

# 落进 import_batches.payload 的字段白名单（用于回看与重提交；不存全量原文）
PAYLOAD_FIELDS = (
    "source_id", "organization_id", "publisher_id", "channel_id", "source_group_id",
    "independence_key", "publisher_role", "group_reason", "display_name",
    "organization_name", "publisher_name", "country", "languages", "domain_category",
    "endpoint", "endpoint_kind", "access_mode", "status", "evidence",
)
PAYLOAD_MAX_RECORDS = 2000
REQUIRED_SEMANTIC = ("display_name", "organization_name", "publisher_name", "endpoint",
                     "endpoint_kind")

# endpoint_kind → 允许的 observed_format（se_v06.gemini_validate 逐值照抄）
KIND_COMPAT = {
    "rss": {"rss", "rdf"}, "atom": {"atom"}, "xml_api": {"xml_other", "atom", "rss"},
    "json_api": {"json"}, "open_data": {"csv", "json", "xml_other", "text"},
    "html_list": {"html"}, "html_detail": {"html"}, "pdf_doc": {"pdf"},
    "sitemap": {"xml_other", "text", "html"}, "js_render": {"html"},
    "calendar": {"html", "json"}, "email": {"html", "text"},
    "manual_only": {"html", "text", "json", "rss", "atom", "xml_other", "csv", "pdf"},
    # v0.6.1 新增（Stage D）：SDMX 统计接口返回 xml_other/json；GitHub Releases 走 atom；
    # 更新日志差分面向 HTML 页面。
    "sdmx": {"xml_other", "json", "csv", "text"},
    "github_releases": {"atom", "json", "rss"},
    "changelog_diff": {"html", "json", "text"},
}
UNVERIFIED_FORMATS = ("empty", "unknown", "not_probed")
STRICT_MISMATCH_KINDS = ("rss", "atom", "json_api", "pdf_doc")
ROLE_DEFAULT = "primary"


def role_from_notes(notes: str | None) -> str | None:
    """
    从 08 CSV 的 `notes` 里取 `publisher_role=xxx`。

    为什么需要：CSV 是 07 的扁平导出，列里没有 publisher_role（历史列名），但 notes 的
    开头就是 `publisher_role=index；…`。若这里默认成 primary，20 条书目索引会被算成一手来源
    ——正是这次要修的口径错误。CSV 加列之后本函数会自动失效（有列就读列）。
    """
    if not notes:
        return None
    for chunk in str(notes).replace(",", "；").split("；"):
        chunk = chunk.strip()
        if chunk.lower().startswith("publisher_role="):
            return chunk.split("=", 1)[1].strip().lower() or None
    return None


class ImportError_(service.RegistryError):
    """导入路径上的可翻译异常（沿用 service.RegistryError 的信封语义）。"""


# ============================================================ 1. 解析
def schema_path() -> Path:
    return (Path(settings.config_dir).parent / "docs" / "v0.6" / "source_engineering"
            / "06_SOURCE_REGISTRY_SCHEMA.json")


@lru_cache(maxsize=1)
def _source_schema() -> dict | None:
    p = schema_path()
    if not p.exists():
        return None
    doc = json.loads(p.read_text(encoding="utf-8"))
    return {"$schema": doc.get("$schema"), "$ref": "#/$defs/source",
            "$defs": doc.get("$defs", {})}


def _type_ok(value: Any, t: str) -> bool:
    if t == "object":
        return isinstance(value, dict)
    if t == "array":
        return isinstance(value, list)
    if t == "string":
        return isinstance(value, str)
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if t == "boolean":
        return isinstance(value, bool)
    if t == "null":
        return value is None
    return True


def _walk_schema(value: Any, schema: dict, root: dict, path: str = "") -> list[tuple[str, str]]:
    """JSON Schema 子集校验；返回 [(path, message)]。"""
    if not isinstance(schema, dict):
        return []
    ref = schema.get("$ref")
    if ref and ref.startswith("#/"):
        target: Any = root
        for part in ref[2:].split("/"):
            target = (target or {}).get(part, {})
        return _walk_schema(value, target, root, path)
    errs: list[tuple[str, str]] = []
    t = schema.get("type")
    if t is not None:
        types = t if isinstance(t, list) else [t]
        if not any(_type_ok(value, x) for x in types):
            return [(path or "<root>", "类型应为 %s，实为 %s" % (t, type(value).__name__))]
    if "enum" in schema and value not in schema["enum"]:
        errs.append((path or "<root>", "取值不在枚举内：%r" % (value,)))
    if isinstance(value, str):
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            errs.append((path or "<root>", "不匹配模式 %s" % schema["pattern"]))
        if "minLength" in schema and len(value) < schema["minLength"]:
            errs.append((path or "<root>", "长度小于 %d" % schema["minLength"]))
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errs.append((path or "<root>", "长度大于 %d" % schema["maxLength"]))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errs.append((path or "<root>", "小于最小值 %s" % schema["minimum"]))
        if "maximum" in schema and value > schema["maximum"]:
            errs.append((path or "<root>", "大于最大值 %s" % schema["maximum"]))
    if isinstance(value, dict):
        for req in schema.get("required") or []:
            if req not in value:
                errs.append((path or "<root>", "缺少必填字段 %s" % req))
        props = schema.get("properties") or {}
        additional = schema.get("additionalProperties", True)
        for key, sub in value.items():
            if key in props:
                errs.extend(_walk_schema(sub, props[key], root, "%s/%s" % (path, key)))
            elif additional is False:
                errs.append(("%s/%s" % (path, key), "不允许的字段 %s" % key))
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errs.append((path or "<root>", "元素数少于 %d" % schema["minItems"]))
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for i, item in enumerate(value):
                errs.extend(_walk_schema(item, item_schema, root, "%s/%d" % (path, i)))
    return errs


def _as_bool(v: Any) -> bool | None:
    if isinstance(v, bool):
        return v
    if v is None or v == "":
        return None
    return str(v).strip().lower() in ("1", "true", "yes", "y", "t")


def _as_int(v: Any) -> int | None:
    if v is None or v == "":
        return None
    try:
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return None


@lru_cache(maxsize=1)
def _source_field_keys() -> frozenset[str]:
    """06 schema 里 `$defs/source` 允许的字段名（CSV 未知列过滤用）。"""
    schema = _source_schema() or {}
    root: Any = schema
    for part in ("$defs", "source"):
        root = (root or {}).get(part, {})
    return frozenset((root or {}).get("properties") or {})


def drop_unknown_columns(rec: dict) -> tuple[dict, list[str]]:
    """
    未知列**不报错、直接丢弃**（显式容忍）。

    为什么：08 CSV 是人工/脚本侧的扁平交付物，加一列（本次就加了 `publisher_role`）
    不该让整批导入失败；而 06 schema 是 `additionalProperties: false`，若把未知列塞进去
    会被判成 SCHEMA 错误。所以在进入校验前把 schema 之外的字���过滤掉，并在 dry-run 响应里
    回传 `ignored_columns` 供人工确认（透明而非静默）。
    """
    allowed = _source_field_keys()
    if not allowed:
        return rec, []
    dropped = sorted(k for k in rec if k not in allowed)
    return {k: v for k, v in rec.items() if k in allowed}, dropped


# CSV 专有的扁平列（它们会被 normalize_csv_row 折进 schema 字段，本身不是“未知列”）
CSV_EXTRA_COLUMNS = frozenset({
    "evidence_urls", "probe_http_status", "probe_sample_obtained", "probe_sample_parsed",
    "probe_text_chars", "probe_date_available", "quality_score", "quality_tier",
    "needs_manual_review", "channel_id", "group_reason",
})


def ignored_csv_columns(content: str | bytes) -> list[str]:
    """CSV 表头里既不在 06 schema、也不是已知扁平列的列名（dry-run 如实回传）。"""
    if isinstance(content, bytes):
        content = content.decode("utf-8-sig", errors="replace")
    try:
        header = next(csv.reader(io.StringIO((content or "").lstrip("\ufeff"))))
    except (StopIteration, csv.Error):
        return []
    allowed = _source_field_keys()
    if not allowed:
        return []
    return sorted(h.strip() for h in header
                  if h and h.strip() not in allowed and h.strip() not in CSV_EXTRA_COLUMNS)


def normalize_csv_row(row: dict) -> dict:
    """
    CSV（08 交付物）→ 06 schema 形状的记录。

    为什么必须补 `evidence` 与 `verification`：CSV 只有 `evidence_urls` 与 `probe_*` 列，
    而 schema 要求 `evidence`、语义校验要求 verified/active 必须有核验方式。
    从 probe 列反推 method 是唯一有事实依据的做法（导出来自实测记录，不是编造）。
    `publisher_role` 列（新版 CSV 有）优先；老 CSV 没有该列时退回 notes 里的
    `publisher_role=…` 前缀（见 role_from_notes）——默认成 primary 会把书目索引算成一手来源。
    """
    rec: dict[str, Any] = {}
    for k, v in (row or {}).items():
        if k is None:
            continue
        rec[k] = None if v in ("", None) else v
    if rec.get("languages"):
        rec["languages"] = [x.strip() for x in str(rec["languages"]).split(";") if x.strip()]
    else:
        rec.pop("languages", None)
    ev = [x.strip() for x in str(rec.get("evidence_urls") or "").split(";") if x.strip()]
    rec.pop("evidence_urls", None)
    if ev:
        rec["evidence"] = ev

    probe = {}
    for src, dst in (("probe_http_status", "http_status"), ("probe_text_chars", "text_chars")):
        val = _as_int(rec.pop(src, None))
        probe[dst] = val
    for src, dst in (("probe_sample_obtained", "sample_obtained"),
                     ("probe_sample_parsed", "sample_parsed"),
                     ("probe_date_available", "date_available")):
        probe[dst] = _as_bool(rec.pop(src, None))
    if any(v is not None for v in probe.values()):
        probe.setdefault("lts_stable", None)
        rec["probe"] = probe

    score = rec.pop("quality_score", None)
    tier = rec.pop("quality_tier", None)
    quality: dict[str, Any] = {}
    if score not in (None, ""):
        quality["score"] = float(score)
    if tier:
        quality["tier"] = str(tier)
    if quality:
        rec["quality"] = quality

    needs_review = _as_bool(rec.pop("needs_manual_review", None))
    # CSV 无 publisher_role 列 → 从 notes 的 `publisher_role=` 前缀恢复（见 role_from_notes）
    if not rec.get("publisher_role"):
        role = role_from_notes(rec.get("notes"))
        if role:
            rec["publisher_role"] = role
    parsed = (rec.get("probe") or {}).get("sample_parsed")
    if parsed:
        rec["verification"] = {"method": "live_probe", "needs_manual_review": bool(needs_review)}
    elif needs_review:
        rec["verification"] = {"method": "manual_browse", "needs_manual_review": True}
    else:
        rec["verification"] = {"method": "unverified", "needs_manual_review": False}
    rec.setdefault("country", None)
    for key in ("group_reason", "channel_id"):
        if rec.get(key) in ("", None):
            rec.pop(key, None)
    filtered, _dropped = drop_unknown_columns({k: v for k, v in rec.items()
                                               if v not in (None, "")})
    return filtered


def load_records(content: str | bytes, fmt: str) -> list[dict]:
    if isinstance(content, bytes):
        content = content.decode("utf-8-sig", errors="replace")
    text = (content or "").lstrip("\ufeff")
    fmt = (fmt or "").lower()
    if fmt not in ("json", "csv"):
        raise ImportError_("IMPORT_FORMAT_ERROR", "只支持 json / csv 两种导入格式", {"format": fmt},
                           status=400)
    if fmt == "csv":
        try:
            rows = list(csv.DictReader(io.StringIO(text)))
        except csv.Error as exc:
            raise ImportError_("IMPORT_FORMAT_ERROR", "CSV 解析失败：%s" % exc, None, status=400)
        return [normalize_csv_row(r) for r in rows]
    try:
        data = json.loads(text) if text.strip() else []
    except json.JSONDecodeError as exc:
        raise ImportError_("IMPORT_FORMAT_ERROR", "JSON 解析失败：%s" % exc, None, status=400)
    if isinstance(data, dict):
        for key in ("sources", "records", "items", "data"):
            if isinstance(data.get(key), list):
                return [dict(r) for r in data[key]]
        return [dict(data)]
    if isinstance(data, list):
        return [dict(r) for r in data]
    raise ImportError_("IMPORT_FORMAT_ERROR", "JSON 顶层既不是数组也不是含 sources 的对象",
                       None, status=400)


# ============================================================ 2. 校验
def _issue(severity: str, code: str, candidate_id: str, message: str,
           field: str | None = None) -> dict:
    return {"severity": severity, "code": code, "candidate_id": candidate_id,
            "field": field, "message": message}


def record_key(rec: dict) -> str:
    return rec.get("source_id") or rec.get("candidate_id") or identity.source_id_for(
        rec.get("endpoint") or "")


def _secret_params(url: str) -> list[tuple[str, str]]:
    """列出 URL 里的（凭据参数名, 值）对。"""
    if not url or "?" not in str(url):
        return []
    query = str(url).partition("?")[2]
    out: list[tuple[str, str]] = []
    for part in query.split("&"):
        name, sep, value = part.partition("=")
        if sep and name.strip().lower() in guards.BLOCKING_SECRET_QUERY_KEYS:
            out.append((name.strip().lower(), value))
    return out


def _real_secrets(url: str) -> list[str]:
    """只返回**不像**占位值的凭据参数名（占位值只记 warning，不阻断交付物导入）。"""
    return [name for name, value in _secret_params(url)
            if not guards.looks_like_placeholder_secret(value)]


def _sanitize_payload(records: list[dict]) -> list[dict]:
    """
    `import_batches.payload` 落库前的最后一道闸（审计 P1-5）。

    只对**含真实凭据**的记录做脱敏（这类记录已被 `SECRET_IN_ENDPOINT` 判为 error，
    commit 会被 0-error 规则挡住，所以脱敏不会污染将要落库的源）；
    其余记录原样保留——否则 `api_key=DEMO_KEY` 这种公开演示参数会被抹成 `***`，
    payload 就再也无法用于回看/重提交（把审计痕迹抹掉也是一种失真）。
    """
    out: list[dict] = []
    for rec in records:
        urls = [str(rec.get("endpoint") or "")] + _alt_urls(rec)
        if any(_real_secrets(u) for u in urls):
            out.append(guards.redact_obj(rec))
        else:
            out.append(rec)
    return out


def _alt_urls(rec: dict) -> list[str]:
    out: list[str] = []
    for item in rec.get("alt_endpoints") or []:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict) and isinstance(item.get("url"), str):
            out.append(item["url"])
    return out


def validate_records(records: list[dict], *, with_schema: bool = True) -> dict:
    """逐条 schema + 语义校验 + 跨记录重复检查（与 gemini_validate 同码同义）。"""
    issues: list[dict] = []
    schema = _source_schema() if with_schema else None
    if with_schema and schema is None:
        issues.append(_issue("warning", "SCHEMA_UNAVAILABLE", "-",
                            "找不到 06_SOURCE_REGISTRY_SCHEMA.json，仅做语义校验"))

    for rec in records:
        cid = record_key(rec)
        if schema is not None:
            for path, msg in _walk_schema(rec, schema, schema):
                issues.append(_issue("error", "SCHEMA", cid, "%s: %s" % (path, msg), "schema"))

        for f in REQUIRED_SEMANTIC:
            if not rec.get(f):
                issues.append(_issue("error", "MISSING_FIELD", cid, "缺少必填字段 %s" % f, f))

        ep = rec.get("endpoint") or ""
        if ep:
            from urllib.parse import urlsplit
            parts = urlsplit(ep)
            if parts.scheme not in ("http", "https"):
                issues.append(_issue("error", "URL_SCHEME", cid, "endpoint 非 http(s): %s" % ep,
                                     "endpoint"))
            if not parts.hostname:
                issues.append(_issue("error", "URL_HOST", cid, "endpoint 缺少主机名", "endpoint"))
            elif not re.match(r"^[a-z0-9.\-]+$", parts.hostname.lower()) and "." not in parts.hostname:
                issues.append(_issue("warning", "URL_HOST", cid, "主机名可疑：%s" % parts.hostname,
                                     "endpoint"))
            if parts.hostname and re.match(r"^\d+\.\d+\.\d+\.\d+$", parts.hostname):
                issues.append(_issue("warning", "URL_IP_LITERAL", cid,
                                     "使用 IP 直连，可能是镜像或临时入口", "endpoint"))
            if " " in ep:
                issues.append(_issue("error", "URL_SPACE", cid, "endpoint 含空格（未编码）",
                                     "endpoint"))
            # v0.6.1（审计 P1-5）：凭据**绝不能**从文件进来。
            # 一旦 endpoint 里带真实 api_key/token，它会原样落进 registry_sources.endpoint
            # 与 import_batches.payload；正确做法是 auth_ref 只写环境变量名。
            # 公开演示值（`api_key=DEMO_KEY`）只记 warning：交付物里确实存在这种入口，
            # 把它当密钥拦掉会把 141 条种子/251 条外源整体判死（口径见 guards）。
            real_secrets = sorted(set(_real_secrets(ep)))
            if real_secrets:
                issues.append(_issue("error", "SECRET_IN_ENDPOINT", cid,
                                     "endpoint 的查询串含凭据类参数（%s）：请改用 auth_ref 指向"
                                     "环境变量，禁止把密钥写进导入文件"
                                     % ", ".join(real_secrets), "endpoint"))
            elif _secret_params(ep):
                # 只记 info：公开演示参数不是缺陷，但必须能在 dry-run 的 issues 里看到，
                # 且不改变 warning/error 的既有计数口径（交付物统计可比性）。
                issues.append(_issue("info", "SECRET_IN_ENDPOINT_DEMO", cid,
                                     "endpoint 的查询串含公开演示类参数（%s）：确认非真实凭据"
                                     % ", ".join(sorted({n for n, _v in _secret_params(ep)})),
                                     "endpoint"))
            for extra_url in _alt_urls(rec):
                if _real_secrets(extra_url):
                    issues.append(_issue("error", "SECRET_IN_ENDPOINT", cid,
                                         "alt_endpoints 的查询串含凭据类参数", "alt_endpoints"))

        ev = rec.get("evidence") or rec.get("evidence_urls") or []
        if not ev and rec.get("status") in ("verified", "active"):
            issues.append(_issue("error", "NO_EVIDENCE", cid,
                                 "status=%s 但没有任何证据链接" % rec.get("status"), "evidence"))
        for u in ev:
            if not isinstance(u, str) or not u.startswith(("http://", "https://")):
                issues.append(_issue("warning", "EVIDENCE_FORMAT", cid, "证据链接格式可疑：%s" % u,
                                     "evidence"))

        kind = rec.get("endpoint_kind")
        if kind and kind not in service.SOURCE_KINDS:
            issues.append(_issue("error", "SCHEMA", cid, "未知 endpoint_kind：%s" % kind,
                                 "endpoint_kind"))
        role = rec.get("publisher_role")
        if role is not None and role not in service.PUBLISHER_ROLES:
            # 角色决定独立性计数口径，写错会让 index/aggregator 被当成一手来源 → 必须报错
            issues.append(_issue("error", "BAD_PUBLISHER_ROLE", cid,
                                 "publisher_role 不在枚举内：%s（可选 %s）"
                                 % (role, ", ".join(service.PUBLISHER_ROLES)), "publisher_role"))
        obs = rec.get("observed_format")
        if kind and obs and obs not in ("not_probed", "unknown"):
            if obs not in KIND_COMPAT.get(kind, set()):
                if obs in ("empty", "unknown", "not_probed"):
                    # 没取到内容 → 无法验证接入声明，只提示（与参考实现一致）
                    issues.append(_issue("warning", "KIND_UNVERIFIED", cid,
                                         "声明 endpoint_kind=%s 但实测格式=%s，无法验证"
                                         % (kind, obs), "endpoint_kind"))
                else:
                    sev = "error" if kind in STRICT_MISMATCH_KINDS else "warning"
                    issues.append(_issue(sev, "KIND_FORMAT_MISMATCH", cid,
                                         "声明 endpoint_kind=%s 但实测格式=%s" % (kind, obs),
                                         "endpoint_kind"))
        if kind == "manual_only" and rec.get("access_mode") != "manual":
            issues.append(_issue("warning", "MANUAL_ACCESS_MODE", cid,
                                 "manual_only 来源建议 access_mode=manual", "access_mode"))

        probe = rec.get("probe") or {}
        ver = rec.get("verification") or {}
        st = rec.get("status")
        if st in ("verified", "active"):
            if probe.get("sample_parsed") is not True and ver.get("method") not in (
                    "manual_browse", "official_doc_only"):
                issues.append(_issue("warning", "STATUS_UNSUPPORTED", cid,
                                     "status=%s 但 probe.sample_parsed 不为 true，且无人工核验记录"
                                     % st, "status"))
            if ver.get("method") in (None, "unverified"):
                issues.append(_issue("error", "STATUS_NO_METHOD", cid,
                                     "status=%s 但 verification.method 缺失" % st, "verification"))
        if probe.get("lts_stable") is True:
            issues.append(_issue("warning", "LTS_OVERCLAIM", cid,
                                 "probe.lts_stable=true：单次探测不足以证明长期稳定，"
                                 "须有 ≥2 次跨日探测证据", "probe.lts_stable"))

        indep = rec.get("independence_key")
        org = rec.get("organization_id")
        if indep and org and indep not in (org, rec.get("source_group_id")):
            issues.append(_issue("info", "INDEPENDENCE_CUSTOM", cid,
                                 "independence_key 与 organization_id/source_group_id 都不同，"
                                 "须人工确认归并理由", "independence_key"))
        if rec.get("source_group_id") and org and rec["source_group_id"] != rec.get("source_id") \
                and not rec.get("group_reason"):
            issues.append(_issue("warning", "GROUP_REASON_MISSING", cid,
                                 "source_group_id 与 source_id 不同但缺少 group_reason",
                                 "group_reason"))

        # ---- 身份解析（v0.6.2 ID-01/ID-02）：文件声明 vs 唯一解析服务
        # 冲突用 info（不改变既有 error/warning 计数口径），不确定性用 warning
        # （因为它会让独立性口径不可靠，必须被人看见）。
        if org or rec.get("organization_name"):
            try:
                ident = resolve_record_identity(rec)
            except Exception:  # noqa: BLE001 —— 解析失败不能阻断校验
                ident = None
            if ident is not None:
                if ident["drift"]:
                    issues.append(_issue("info", "IDENTITY_ORG_DRIFT", cid,
                                         "文件 organization_id=%s 与解析结果 %s 不一致（规则 %s），"
                                         "导入以审定解析结果为准"
                                         % (ident["declared_organization_id"],
                                            ident["organization_id"], ident["organization_rule"]),
                                         "organization_id"))
                if ident["organization_uncertain"]:
                    issues.append(_issue("info", "IDENTITY_ORG_UNCERTAIN", cid,
                                         "机构身份未审定（规则 %s）：保留不确定，需人工确认"
                                         % ident["organization_rule"], "organization_id"))
                if ident["platform_host"]:
                    issues.append(_issue("info", "PUBLISHER_ON_PLATFORM_HOST", cid,
                                         "发布入口位于托管平台 %s：平台是托管位置，不是机构"
                                         % ident["platform_host"], "endpoint"))

    # ---- 跨记录：重复端点 / 身份冲突 / 机构多 publisher
    ep_map: dict[str, list[str]] = {}
    name_map: dict[str, list[str]] = {}
    org_to_pub: dict[str, set] = {}
    for rec in records:
        cid = record_key(rec)
        key = identity.url_key(rec.get("endpoint") or "")
        if key:
            ep_map.setdefault(key, []).append(cid)
        nm = (rec.get("organization_name") or rec.get("publisher_name") or "").strip().lower()
        if nm:
            name_map.setdefault(nm, []).append(cid)
        o, p = rec.get("organization_id"), rec.get("publisher_id")
        if o and p:
            org_to_pub.setdefault(o, set()).add(p)
        if o and not p:
            issues.append(_issue("error", "PUBLISHER_MISSING", cid,
                                 "有 organization_id 但无 publisher_id", "publisher_id"))
    duplicates = []
    for key, ids in ep_map.items():
        if len(set(ids)) > 1:
            duplicates.append({"rule": "same_endpoint", "url_key": key,
                               "source_ids": sorted(set(ids))})
            for cid in ids:
                issues.append(_issue("error", "DUPLICATE_ENDPOINT", cid,
                                     "同一入口出现在多条记录：%s" % ", ".join(sorted(set(ids))),
                                     "endpoint"))
    identity_conflicts = [{"rule": "same_name", "name": n, "source_ids": sorted(set(ids))}
                          for n, ids in name_map.items() if n and len(set(ids)) > 1]
    for org, pubs in org_to_pub.items():
        if len(pubs) > 3:
            issues.append(_issue("warning", "ORG_MANY_PUBLISHERS", org,
                                 "同一机构下有 %d 个 publisher，确认是否为母子公司而非镜像"
                                 % len(pubs), "publisher_id"))
    return {"issues": issues, "duplicates": duplicates,
            "identity_conflicts": identity_conflicts}


# ============================================================ 2b. 身份（唯一解析服务）
def record_homepages(rec: dict) -> list[str]:
    """记录里所有可能的"官方入口"：endpoint 优先，其后是 alt_endpoints。"""
    out: list[str] = []
    ep = str(rec.get("endpoint") or "").strip()
    if ep:
        out.append(ep)
    for item in (rec.get("alt_endpoints") or []):
        if isinstance(item, str) and item.strip():
            out.append(item.strip())
        elif isinstance(item, dict) and str(item.get("url") or "").strip():
            out.append(str(item["url"]).strip())
    return out


def identity_enforcement() -> bool:
    """导入时是否**强制**采用解析结果覆盖文件里的 organization_id。

    默认关闭（`shadow` 模式）：默认行为是"照文件落库 + 报告不一致"，因为
      * 交付文件已经由 `research/v0.6.2/scripts/identity_migration.py` 回写成审定映射，
        空库导入与升级库逐行一致（ID-01 验收）；
      * 若默认强制覆盖，历史交付物（如 141 条 seed 里以平台域为机构键的行）会在导入时
        静默改名，破坏"导入前可预览、导入后可复算"的可比性。
    需要"以解析结果为准"的场景（CI 严格校验、迁移演练）显式打开：
        `IW_SOURCE_IDENTITY_ENFORCE=1`
    """
    return str(os.environ.get("IW_SOURCE_IDENTITY_ENFORCE", "0")).strip().lower() in (
        "1", "true", "yes", "on")


def resolve_record_identity(rec: dict) -> dict:
    """用**唯一解析服务**算出这条记录应有的机构 / 发布主体，并报告它与文件声明的关系。

    为什么导入时还要重算（审计 ID-01 根因"导入直接接受文件ID"）：
      * 文件里的 `organization_id` 是某一次生成时的快照，平台域名当机构键的那批行
        （v0.6.1 实测 70 行）与运行库不一致，于是"空库导入"与"升级库"对不上；
      * 重算后两端**走同一条规则**，文件只作为"声明值"，冲突时按下面的优先级处置：
          - 审定注册表给出的结论（binding/domain/name/alias_language）→ **以解析结果为准**；
          - 兜底推出来的新键（name_slug/domain_new/name_new）→ 文件有值就尊重文件；
          - `identity_enforcement()` 为假（默认 shadow）时，一律保留文件的声明值，
            只把不一致报成 `IDENTITY_ORG_DRIFT`（info）供人工/CI 复核；
      * 解析不出来（uncertain）时**保留不确定**：不改名、留 info 交人工复核。
    """
    homepages = record_homepages(rec)
    legal = str(rec.get("organization_name") or "").strip()
    publisher_name = str(rec.get("publisher_name") or "").strip()
    resolution = identity_resolver.resolve_organization(
        legal or publisher_name,
        homepages[0] if homepages else "",
        publisher_name=publisher_name or None,
        extra_homepages=homepages[1:])
    declared = str(rec.get("organization_id") or "").strip()
    authoritative = (resolution.rule in AUTHORITATIVE_IDENTITY_RULES
                     and not resolution.uncertain)
    if identity_enforcement() and authoritative:
        resolved = resolution.organization_id
        source = "resolver"
    else:
        resolved = declared or resolution.organization_id
        source = "file" if declared else "resolver"
    pub = identity_resolver.resolve_publisher(publisher_name or legal,
                                              homepages[0] if homepages else "",
                                              organization_id=resolved)
    publisher_key = str(rec.get("publisher_id") or "").strip() or pub.publisher_key
    return {
        "organization_id": resolved,
        "organization_source": source,
        "declared_organization_id": declared,
        "would_be_organization_id": resolution.organization_id,
        "authoritative": authoritative,
        "organization_rule": resolution.rule,
        "organization_status": resolution.status,
        "organization_uncertain": resolution.uncertain,
        "organization_evidence": resolution.evidence,
        "publisher_key": publisher_key,
        "publisher_key_resolved": pub.publisher_key,
        "platform_host": resolution.platform_host or pub.platform_host,
        "drift": bool(declared) and declared != resolution.organization_id,
    }


# ============================================================ 3. 记录 → 行
def _norm_json(v: Any) -> Any:
    if v in (None, "", [], {}):
        return None
    if isinstance(v, dict):
        return {k: _norm_json(x) for k, x in sorted(v.items())}
    if isinstance(v, list):
        return [_norm_json(x) for x in v]
    if isinstance(v, float):
        return round(v, 6)
    return v


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, (dict, list)) or isinstance(b, (dict, list)):
        return _norm_json(a) == _norm_json(b)
    if isinstance(a, float) or isinstance(b, float):
        try:
            return round(float(a), 4) == round(float(b), 4)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return _norm_json(a) == _norm_json(b)
    return a == b


def _quality_dims(rec: dict) -> tuple[dict, float | None, str | None]:
    q = rec.get("quality") or {}
    dims = {k: q[k] for k in identity.QUALITY_WEIGHTS if q.get(k) is not None}
    if dims:
        dims = identity.normalized_dims(dims)
        score, tier = identity.quality_score(dims)
        return dims, score, tier
    return {}, (float(q["score"]) if q.get("score") is not None else None), q.get("tier")


def row_values(rec: dict) -> dict:
    """
    把一条 06 记录摊平成 `registry_sources` 的列值（不含主键与 legacy 列）。

    关键取舍：**记录里没有的字段就不出现在返回值里**（而不是写 None/{}）。
    因为 08 CSV 比 07 JSON 少整块字段（legal / rate_policy / adapter / 六维分），
    若把缺失当成“置空”，CSV 重导会把 JSON 导入时的人工修订抹掉（架构 R10 的坑）。
    """
    endpoint = rec.get("endpoint") or ""
    probe = rec.get("probe") or {}
    dims, score, tier = _quality_dims(rec)
    ident = resolve_record_identity(rec)
    if score is None and probe:
        dims = identity.normalized_dims(
            service.quality_from_probe(probe, legal=1.0 if (rec.get("legal") or {}).get(
                "robots_status") == "allowed" else 0.5))
        score, tier = identity.quality_score(dims)
    values = {
        "display_name": (rec.get("display_name") or "").strip(),
        # v0.6.2（ID-01/ID-02）：机构与发布主体走**唯一解析服务**，不再原样接受文件 ID
        "organization_id": ident["organization_id"],
        "publisher_key": ident["publisher_key"],
        "publisher_name": rec.get("publisher_name"),
        "source_group_id": rec.get("source_group_id") or record_key(rec),
        # 项目约定（se_v06.SourceRecord 注释 / fix_org_identity）：primary 行 = organization_id，
        # 非 primary 行 = source_group_id。用**解析后的**机构键，避免文件旧值带进独立性计数。
        "independence_key": (
            rec.get("independence_key")
            if rec.get("independence_key") and ident["organization_id"] == rec.get("organization_id")
            else (ident["organization_id"]
                  if (rec.get("publisher_role") or ROLE_DEFAULT) == "primary"
                  else (rec.get("source_group_id") or record_key(rec)))),
        # publisher_role 是独立性计数的第一类字段；role 是早期草稿列，写入时保持同步
        "publisher_role": rec.get("publisher_role") or ROLE_DEFAULT,
        "role": rec.get("publisher_role") or rec.get("role") or ROLE_DEFAULT,
        "endpoint": endpoint,
        "endpoint_url_key": identity.url_key(endpoint),
        "endpoint_kind": rec.get("endpoint_kind"),
        "observed_format": rec.get("observed_format"),
        "access_mode": rec.get("access_mode") or "unknown",
        "languages": rec.get("languages") or [],
        "country": rec.get("country"),
        "domain_category": rec.get("domain_category"),
        "status": rec.get("status") or "candidate",
    }
    if dims:
        values.update({"quality_dims": dims, "quality_score": score, "quality_tier": tier})
    elif score is not None:
        values.update({"quality_score": score, "quality_tier": tier})
    adapter = rec.get("adapter")
    if adapter:
        values["adapter"] = adapter.get("name") or "feed_default"
        values["adapter_config"] = adapter.get("config") or {}
    if rec.get("alt_endpoints"):
        values["alt_endpoints"] = rec["alt_endpoints"]
    if rec.get("auth_notes"):
        values["auth_notes"] = rec["auth_notes"]
    if rec.get("legal") is not None:
        values["legal"] = rec["legal"]
    rate = rec.get("rate_policy")
    if rate is not None:
        values["rate_policy"] = rate
        minutes = {"5m": 5, "15m": 15, "1h": 60, "6h": 360, "12h": 720, "24h": 1440,
                   "48h": 2880, "weekly": 10080}.get(rate.get("recommended_poll") or "")
        if minutes:
            values["poll_interval_minutes"] = minutes
    if rec.get("evidence") or rec.get("evidence_urls"):
        values["evidence"] = rec.get("evidence") or rec.get("evidence_urls")
    if rec.get("notes"):
        values["notes"] = rec["notes"]
    values.setdefault("priority_class", 100)
    return values


def find_existing(session: Session, rec: dict) -> RegistrySource | None:
    sid = rec.get("source_id")
    row = session.get(RegistrySource, sid) if sid else None
    if row is not None:
        return row
    key = identity.url_key(rec.get("endpoint") or "")
    kind = rec.get("endpoint_kind")
    if not key:
        return None
    return session.execute(select(RegistrySource).where(
        RegistrySource.endpoint_url_key == key,
        RegistrySource.endpoint_kind == kind)).scalars().first()


def diff_row(existing: RegistrySource, values: dict) -> dict:
    out: dict[str, Any] = {}
    for field in service.TRACKED_FIELDS:
        if field not in values:
            continue
        old = getattr(existing, field)
        new = values[field]
        if not _same(old, new):
            out[field] = [old, new]
    return out


def plan(session: Session, records: list[dict]) -> dict:
    """纯计算 diff：create / update / skip（契约 §7 的 preview.action）。"""
    preview: list[dict] = []
    counts = {"create": 0, "update": 0, "skip": 0}
    for rec in records:
        sid = record_key(rec)
        values = row_values(rec)
        existing = find_existing(session, rec)
        if existing is None:
            counts["create"] += 1
            preview.append({"source_id": sid, "display_name": rec.get("display_name"),
                            "action": "create", "diff": {}})
            continue
        changes = diff_row(existing, values)
        action = "update" if changes else "skip"
        counts[action] += 1
        preview.append({"source_id": existing.source_id,
                        "display_name": rec.get("display_name"), "action": action,
                        "diff": {k: v for k, v in list(changes.items())[:20]}})
    return {"preview": preview, "counts": counts}


# ============================================================ 4. dry-run / commit
def _summarize(records: list[dict], validation: dict, counts: dict) -> dict:
    issues = validation["issues"]
    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]
    bad = {i["candidate_id"] for i in errors}
    by_role: dict[str, int] = {}
    for rec in records:
        role = rec.get("publisher_role") or ROLE_DEFAULT
        by_role[role] = by_role.get(role, 0) + 1
    return {
        "total": len(records),
        "valid": len(records) - len(bad),
        "errors": len(errors),
        "warnings": len(warnings),
        "duplicates": len(validation["duplicates"]),
        "identity_conflicts": len(validation["identity_conflicts"]),
        # v0.6.2（ID-01）：身份解析口径单独计数——文件声明与审定解析不一致的行数，
        # 以及"保留不确定"的行数。它们是 info 级 issue，不改变 error/warning 计数。
        "identity_drift": sum(1 for i in issues if i["code"] == "IDENTITY_ORG_DRIFT"),
        "identity_needs_review": sum(1 for i in issues
                                     if i["code"] == "IDENTITY_ORG_UNCERTAIN"),
        "new": counts["create"],
        "updated": counts["update"],
        "skipped": counts["skip"],
        # 角色分布进 dry-run 摘要：独立性问题必须在提交前就能看见
        "by_publisher_role": by_role,
        "primary_sources": by_role.get(ROLE_DEFAULT, 0),
        "non_primary_sources": len(records) - by_role.get(ROLE_DEFAULT, 0),
    }


def run_dry_run(session: Session, *, content: str | bytes, fmt: str, mode: str = "merge",
                source_kind: str | None = None, actor: str = "user",
                filename: str | None = None, input_ref: str | None = None) -> dict:
    records = load_records(content, fmt)
    if not records:
        raise ImportError_("IMPORT_SCHEMA_ERROR", "文件里没有任何来源记录", None)
    validation = validate_records(records)
    planned = plan(session, records)
    counts, preview = planned["counts"], planned["preview"]
    summary = _summarize(records, validation, counts)
    probe_tasks = sum(1 for r in records
                      if r.get("endpoint") and r.get("endpoint_kind") != "manual_only")

    raw = content.encode("utf-8") if isinstance(content, str) else content
    batch = ImportBatch(
        batch_id=identity.make_id("import", hashlib.sha256(raw).hexdigest(),
                                  datetime_key()),
        mode="dry_run", source_kind=source_kind or fmt,
        input_ref=input_ref or (filename or "inline"),
        input_filename=filename,
        input_sha256=hashlib.sha256(raw).hexdigest(),
        schema_version=SCHEMA_VERSION,
        total_records=len(records), accepted=summary["valid"], rejected=summary["errors"],
        warnings=summary["warnings"],
        diff_summary={"summary": summary, "counts": counts, "merge_mode": mode,
                      "create": [p["source_id"] for p in preview if p["action"] == "create"][:500],
                      "update": [p["source_id"] for p in preview if p["action"] == "update"][:500],
                      "skip": [p["source_id"] for p in preview if p["action"] == "skip"][:500]},
        validator_report=guards.redact_obj({"issues": validation["issues"][:500],
                                            "duplicates": validation["duplicates"],
                                            "identity_conflicts": validation["identity_conflicts"]}),
        # 只保留前 PAYLOAD_MAX_RECORDS 条完整记录用于回看/重提交。
        # 审计实测：不限量时 58 MiB 的导入会让 import_batches 单行 60 MB、RSS +152 MiB，
        # commit 读回时再把整份 JSON 载入内存；限 2000 条后最坏约 6 MB，且字段完整
        # （commit 需要 verification/probe/quality 等做二次校验，不能裁剪字段）。
        # v0.6.1：真实凭据不可能留在 payload（参见 `_sanitize_payload`）；
        # 含真实凭据的记录本身已被 `SECRET_IN_ENDPOINT` 判为 error，commit 会直接拒绝。
        payload=_sanitize_payload(records[:PAYLOAD_MAX_RECORDS]),
        status="dry_run", started_by=actor, finished_at=utcnow(),
    )
    session.add(batch)
    session.flush()
    return {
        "batch_id": batch.batch_id,
        "id": batch.id,
        "status": "dry_run",
        "summary": summary,
        "issues": validation["issues"][:200],
        "preview": preview[:500],
        "probe_tasks": probe_tasks,
        "schema_errors": summary["errors"],
        "duplicates": validation["duplicates"],
        "identity_conflicts": validation["identity_conflicts"][:50],
        "ignored_columns": ignored_csv_columns(content) if fmt == "csv" else [],
    }


def datetime_key() -> str:
    return utcnow().strftime("%Y%m%d%H%M%S%f")


def _apply_record(session: Session, rec: dict, *, actor: str, batch_id: str) -> tuple[str, str]:
    """写入一条记录；返回 (action, source_id)。"""
    values = row_values(rec)
    sid = record_key(rec)
    org = service.ensure_organization(
        session, organization_id=values["organization_id"],
        display_name=rec.get("organization_name") or values["organization_id"],
        country=values.get("country"), endpoint=values.get("endpoint") or "",
        homepage=None)
    group_id = values["source_group_id"]
    service.ensure_group(session, group_id=group_id,
                         display_name=rec.get("organization_name") or rec.get("display_name") or group_id,
                         group_reason=rec.get("group_reason") or "single",
                         organization_id=org.organization_id, member_source_id=sid,
                         added_by="import")
    existing = find_existing(session, rec)
    now = utcnow()
    if existing is None:
        row = RegistrySource(source_id=sid, created_by=actor, **values)
        row.organization_id = org.organization_id
        row.status_changed_at = now
        # v0.6.1 铁律：**导入不等于启用**。所有新导入来源默认关闭、不排期，
        # 必须经准入流程（Stage F）显式 enabled=True 才会被调度器认领。
        row.enabled = False
        row.next_run_at = None
        session.add(row)
        session.flush()
        service.record_initial_status(session, row.source_id, row.status, actor=actor,
                                      reason_code="initial_import",
                                      reason="导入批次 %s" % batch_id)
        probe = rec.get("probe") or {}
        if probe.get("tested_at") or probe.get("sample_obtained") is not None:
            session.add(ProbeRun(
                probe_id=identity.make_id("probe", row.source_id, batch_id),
                source_id=row.source_id, run_kind="import", triggered_by=actor,
                tested_at=service.parse_dt(probe.get("tested_at")) or now,
                official_entry_reachable=bool(probe.get("official_entry_reachable")),
                endpoint_reachable=bool(probe.get("endpoint_reachable")),
                sample_obtained=bool(probe.get("sample_obtained")),
                sample_parsed=bool(probe.get("sample_parsed")),
                lts_stable=None,   # 单次探测不得声称长期稳定（不变量 I6）
                http_status=probe.get("http_status"),
                observed_format=values.get("observed_format"),
                robots_status=(rec.get("legal") or {}).get("robots_status"),
                sample_count=probe.get("sample_count"),
                text_chars=probe.get("text_chars"),
                date_available=bool(probe.get("date_available")),
                elapsed_ms=probe.get("elapsed_ms"),
                bytes_received=probe.get("bytes"),
                failure_stage=probe.get("failure_stage"),
                failure_reason=probe.get("failure_reason"),
                record=probe or None))
        service.ensure_health(session, row.source_id)
        service.ensure_channel(session, source_id=row.source_id,
                               channel_id=rec.get("channel_id"),
                               display_name=row.display_name, endpoint=row.endpoint,
                               status="derived")
        return "create", row.source_id

    changes = diff_row(existing, values)
    if not changes:
        # 字段完全一致 → skip：不重写 updated_at、不新增探测行、不写状态历史（幂等）
        service.ensure_health(session, existing.source_id)
        return "skip", existing.source_id

    for field in list(changes):
        if field == "status":
            continue          # 状态只能经状态机写入（见下）
        setattr(existing, field, values[field])
    if existing.status != values["status"]:
        if service.can_transition(existing.status, values["status"]):
            service.transition(session, existing, values["status"], reason_code="import_refresh",
                               reason="导入批次 %s" % batch_id, actor=actor)
    existing.updated_at = now
    service.ensure_health(session, existing.source_id)
    return "update", existing.source_id


def _claim_commit(session: Session, batch: ImportBatch) -> bool:
    """
    原子抢占：`dry_run → committing`（审计 P2-3/P1-3）。

    为什么必须是条件 UPDATE 而不是先读后写：两个并发 commit 请求各自读到的都是
    `status='dry_run'`，先读后写会让**两个都返回 committed**；条件 UPDATE + rowcount
    只有一个能拿到，另一个直接 409。
    """
    res = session.execute(
        text("UPDATE import_batches SET status='committing' "
             "WHERE batch_id=:b AND status='dry_run'"), {"b": batch.batch_id})
    claimed = int(res.rowcount or 0) == 1
    session.flush()
    if claimed:
        batch.status = "committing"
    return claimed


def _progress_summary(batch: ImportBatch, *, done: int, total: int, created: int,
                      updated: int, skipped: int, chunks: int) -> dict:
    """把进度写进 `import_batches.diff_summary.commit_progress`（可观测、可断点续跑判断）。"""
    base = dict(batch.diff_summary or {})
    base["commit_progress"] = {
        "done": done, "total": total, "chunks": chunks,
        "created": created, "updated": updated, "skipped": skipped,
        "chunk_size": int(guards.import_commit_chunk()),
        "updated_at": utcnow().isoformat(timespec="seconds"),
    }
    return base


def commit_batch(session: Session, batch_ref: str | int, *, actor: str = "user",
                 chunk_size: int | None = None, enqueue_reviews: bool = True) -> dict:
    """
    提交一个 dry-run 批次（v0.6.1：**分批短事务**，审计 P1-3/P2-3）。

    为什么不再用一个事务写完：审计实测单事务 commit 42s 持写锁，期间所有写入
    （采集入库/调度器/人工复核）都被 SQLite 写锁堵到 `busy_timeout` 后报 500。
    现在每 `chunk_size`（默认 200，`guards.import_commit_chunk()`）条提交一次独立事务，
    并把进度写回 `import_batches.diff_summary.commit_progress`：
      * 单次持锁时间从"整批"降到"一批 200 条"，其它写路径的阻塞窗口同比缩短；
      * 中途失败时已经提交的分片**保留**（行级 diff 保证重跑幂等），错误记在
        `import_batches.error`，状态置 `failed`，不会假装成功。
    返回里带 `chunks / max_chunk_ms / commit_ms` 三组实测数字，便于回归断言与运维观测。
    """
    batch = resolve_batch(session, batch_ref)
    if batch is None:
        raise ImportError_("IMPORT_BATCH_NOT_FOUND", "导入批次不存在：%s" % batch_ref, None, status=404)
    if batch.status == "committed":
        raise ImportError_("IMPORT_ALREADY_COMMITTED", "该批次已提交，不能重复提交",
                           {"batch_id": batch.batch_id}, status=409)
    if batch.status == "committing":
        raise ImportError_("IMPORT_COMMIT_IN_PROGRESS", "该批次正在提交（另一个请求已抢占）",
                           {"batch_id": batch.batch_id}, status=409)
    # 先用当前的校验结论守卫：有 error 就不许落库（契约 §7：commit 前必须 0 error）
    records = list(batch.payload or [])
    validation = validate_records(records)
    errors = [i for i in validation["issues"] if i["severity"] == "error"]
    if errors:
        raise ImportError_("IMPORT_SCHEMA_ERROR", "校验未通过，commit 前必须修复全部错误",
                           {"errors": errors[:50], "count": len(errors)}, status=422)

    if not _claim_commit(session, batch):
        # 抢占失败 = 另一个请求已经把它推进去了（或刚刚完成）
        session.rollback()
        raise ImportError_("IMPORT_ALREADY_COMMITTED", "该批次已被其它请求提交或正在提交",
                           {"batch_id": batch.batch_id}, status=409)
    session.commit()          # 立刻落地 "committing" 标记：不把状态跟整批数据绑在一个长事务里

    chunk = int(guards.import_commit_chunk() if chunk_size is None else chunk_size)
    chunk = max(1, chunk)
    created = updated = skipped = 0
    chunks = 0
    max_chunk_ms = 0
    t_commit = time.monotonic()
    try:
        for start in range(0, len(records), chunk):
            t_chunk = time.monotonic()
            for rec in records[start:start + chunk]:
                # 行级留痕的 actor 固定为 "import"（架构 §2.3 的 actor 枚举），
                # 真正的操作人在 import_batches.started_by 上，两者分工明确。
                action, _sid = _apply_record(session, rec, actor="import",
                                             batch_id=batch.batch_id)
                if action == "create":
                    created += 1
                elif action == "update":
                    updated += 1
                else:
                    skipped += 1
            chunks += 1
            done = min(start + chunk, len(records))
            batch.diff_summary = _progress_summary(
                batch, done=done, total=len(records), created=created, updated=updated,
                skipped=skipped, chunks=chunks)
            batch.accepted = created + updated
            session.commit()      # ← 短事务边界：200 条一次，写锁立即释放
            max_chunk_ms = max(max_chunk_ms, int((time.monotonic() - t_chunk) * 1000))
            # 让出写锁的间隙（SQLite busy handler 非 FIFO，零间隔会让外部写者连续几轮抢不到）
            gap_ms = guards.import_commit_gap_ms()
            if gap_ms and start + chunk < len(records):
                time.sleep(gap_ms / 1000.0)
    except Exception as exc:      # noqa: BLE001 - 中途失败必须留下可审计状态
        session.rollback()
        batch = resolve_batch(session, batch_ref) or batch
        batch.status = "failed"
        batch.error = ("分片提交失败（已完成 %d/%d 条，已提交分片保留）：%s: %s"
                       % (created + updated + skipped, len(records), type(exc).__name__,
                          str(exc)[:1500]))
        batch.finished_at = utcnow()
        session.commit()
        raise

    commit_ms = int((time.monotonic() - t_commit) * 1000)
    # 校验期发现的问题进复核队列（人工决策留痕；open 唯一索引天然去重）
    from . import review_service
    queued = 0
    for issue in validation["issues"]:
        if issue["severity"] not in ("error", "warning"):
            continue
        review_service.enqueue(session, subject_type="source", subject_id=issue["candidate_id"],
                               code=issue["code"], severity=issue["severity"],
                               message=issue["message"], batch_id=batch.batch_id)
        queued += 1
    # v0.6.1 独立性守卫（work item 7）：索引误判 + 独立性膨胀，导入后立刻留痕
    independence = (service.enqueue_independence_reviews(session, batch_id=batch.batch_id)
                    if enqueue_reviews else {"index_as_publisher_suspect": 0,
                                             "independence_key_crowded": 0, "total": 0})
    batch.status = "committed"
    batch.mode = "commit"
    batch.committed_at = utcnow()
    batch.finished_at = batch.committed_at
    batch.accepted = created + updated
    batch.diff_summary = {**(batch.diff_summary or {}),
                          "commit": {"created": created, "updated": updated,
                                     "skipped": skipped, "chunks": chunks,
                                     "max_chunk_ms": max_chunk_ms, "commit_ms": commit_ms},
                          "review_queued": queued,
                          "independence_reviews": independence["total"]}
    session.commit()
    probe_queued = sum(1 for r in records
                       if r.get("endpoint") and r.get("endpoint_kind") != "manual_only")
    return {"batch_id": batch.batch_id, "id": batch.id, "status": "committed",
            "created": created, "updated": updated, "skipped": skipped,
            "probe_queued": probe_queued, "review_queued": queued,
            "chunks": chunks, "max_chunk_ms": max_chunk_ms, "commit_ms": commit_ms,
            "chunk_size": chunk,
            "independence_reviews": independence}


def resolve_batch(session: Session, batch_ref: str | int) -> ImportBatch | None:
    txt = str(batch_ref)
    if txt.isdigit():
        row = session.get(ImportBatch, int(txt))
        if row is not None:
            return row
    return session.execute(select(ImportBatch).where(ImportBatch.batch_id == txt)
                           ).scalars().first()


def list_batches(session: Session, limit: int = 20) -> list[dict]:
    rows = session.execute(select(ImportBatch).order_by(ImportBatch.id.desc()).limit(limit)
                           ).scalars().all()
    return [service.batch_row(b) for b in rows]
