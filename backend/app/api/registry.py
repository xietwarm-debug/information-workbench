"""
api/registry.py —— v0.6 信源注册中心 API（契约 §1–§3、§6–§9）

实现约定（与 api/sources.py 完全一致）：
- 端点都是 **同步 `def`**：FastAPI/Starlette 会把同步端点丢进线程池执行，
  因此同步 SQLAlchemy 会话不会阻塞事件循环（见 `db.py` 模块注释）。
  唯一例外是导入端点：它要先 `await request.form()/json()` 读上传体，
  所以写成 `async def`，把真正的解析/校验/落库交给
  `starlette.concurrency.run_in_threadpool` —— 线程池边界显式可见。
- 错误信封统一 `{"error": {"code", "message", "detail"}}`，用 `JSONResponse` 直接产出。
  不抛 `HTTPException` 是因为 `main.py`（由 lead 维护）没有注册 HTTPException 处理器，
  抛异常会被 FastAPI 渲染成 `{"detail": ...}`，与契约不符。
- 探测执行（契约 §4）与健康/漂移（§5）不在这里实现（另外的 owner）；
  这里只保留 `GET /registry/sources/{id}/probes` 这一只读附属端点，
  因为契约 §2 的详情页要展示历史探测。
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, select
from starlette.concurrency import run_in_threadpool

from ..config import settings
from ..db import session_scope
from ..models import utcnow
from ..registry import admission, import_service, review_service, service
from ..registry.models import (Organization, ProbeRun, RegistrySource, ReviewQueueItem,
                               SourceGroup)

router = APIRouter(tags=["registry"])

PAGE_MAX = 200

PATCH_FIELDS = {
    "display_name", "access_mode", "notes", "role", "priority_class", "poll_interval_minutes",
    "enabled", "legal", "rate_policy", "evidence", "alt_endpoints", "auth_notes", "country",
    "languages", "domain_category", "schedule_rule", "adapter_config",
}
PATCH_SPECIAL = {"status", "source_group_id", "group_reason", "independence_key",
                 "quality_overrides", "adapter", "reason", "reason_code", "notes", "actor",
                 "publisher_role"}


# ---------------------------------------------------------------- 通用部件
def _fail(status: int, code: str, message: str, detail: Any = None) -> JSONResponse:
    return JSONResponse(status_code=status,
                        content={"error": {"code": code, "message": message, "detail": detail}})


def _guard() -> JSONResponse | None:
    """`settings.registry.enabled=false` → 503 REGISTRY_DISABLED（契约 §10）。"""
    if not service.registry_enabled():
        return _fail(503, "REGISTRY_DISABLED",
                     "信源注册中心已关闭（settings.registry.enabled=false）")
    return None


def _source_or_404(s, source_id: str) -> RegistrySource:
    row = s.get(RegistrySource, source_id)
    if row is None:
        raise service.RegistryError("SOURCE_NOT_FOUND", "来源不存在：%s" % source_id,
                                    {"source_id": source_id}, status=404)
    return row


def _apply_filters(q, *, status: str | None, domain_category: str | None, access_mode: str | None,
                   tier: str | None, endpoint_kind: str | None, organization_id: str | None,
                   source_group_id: str | None, independence_key: str | None,
                   min_quality: float | None, needs_review: bool | None, search: str | None,
                   publisher_role: str | None = None):
    if search:
        q = q.where(service.search_clause(search))
    for col, raw in ((RegistrySource.status, status),
                     (RegistrySource.domain_category, domain_category),
                     (RegistrySource.access_mode, access_mode),
                     (RegistrySource.quality_tier, tier),
                     (RegistrySource.endpoint_kind, endpoint_kind),
                     (RegistrySource.organization_id, organization_id),
                     (RegistrySource.source_group_id, source_group_id),
                     (RegistrySource.independence_key, independence_key),
                     (RegistrySource.publisher_role, publisher_role)):
        vals = service.split_multi(raw)
        if vals:
            q = q.where(col.in_(vals))
    if min_quality is not None:
        q = q.where(RegistrySource.quality_score >= min_quality)
    if needs_review is not None:
        open_ids = select(ReviewQueueItem.subject_id).where(
            ReviewQueueItem.subject_type == "source", ReviewQueueItem.status == "open")
        q = q.where(RegistrySource.source_id.in_(open_ids) if needs_review
                    else RegistrySource.source_id.notin_(open_ids))
    return q


def _sorted(q, sort: str):
    if sort == "quality_asc":
        return q.order_by(RegistrySource.quality_score.asc().nullsfirst(),
                          RegistrySource.source_id)
    if sort == "name_asc":
        return q.order_by(RegistrySource.display_name.asc())
    if sort == "updated_desc":
        return q.order_by(RegistrySource.updated_at.desc(), RegistrySource.source_id)
    if sort == "status_asc":
        return q.order_by(RegistrySource.status.asc(), RegistrySource.source_id)
    if sort == "probe_desc":
        latest = select(func.max(ProbeRun.tested_at)).where(
            ProbeRun.source_id == RegistrySource.source_id).scalar_subquery()
        return q.order_by(latest.desc().nullslast(), RegistrySource.source_id)
    return q.order_by(RegistrySource.quality_score.desc().nullslast(), RegistrySource.source_id)


# ============================================================ §1 列表
@router.get("/registry/sources")
def list_sources(q: str | None = None, status: str | None = None,
                 domain_category: str | None = None, access_mode: str | None = None,
                 tier: str | None = None, endpoint_kind: str | None = None,
                 organization_id: str | None = None, source_group_id: str | None = None,
                 independence_key: str | None = None, needs_review: bool | None = None,
                 min_quality: float | None = None, sort: str = Query("quality_desc"),
                 publisher_role: str | None = None,
                 page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=PAGE_MAX)):
    blocked = _guard()
    if blocked is not None:
        return blocked
    if sort not in service.SORT_OPTIONS:
        return _fail(400, "BAD_FILTER", "不支持的排序：%s（可选 %s）"
                     % (sort, ", ".join(service.SORT_OPTIONS)))
    with session_scope() as s:
        base = _apply_filters(select(RegistrySource), status=status,
                              domain_category=domain_category, access_mode=access_mode,
                              tier=tier, endpoint_kind=endpoint_kind,
                              organization_id=organization_id, source_group_id=source_group_id,
                              independence_key=independence_key, min_quality=min_quality,
                              needs_review=needs_review, search=q,
                              publisher_role=publisher_role)
        total = s.execute(select(func.count()).select_from(base.subquery())).scalar_one()
        rows = s.execute(_sorted(base, sort).offset((page - 1) * page_size).limit(page_size)
                         ).scalars().all()
        items = service.snapshot(s, rows)
        # facets 在“过滤后、分页前”统计，否则翻页会看到自相矛盾的计数
        dim = base.with_only_columns(RegistrySource.status, RegistrySource.domain_category,
                                     RegistrySource.access_mode, RegistrySource.quality_tier
                                     ).subquery()

        def _facet(col) -> dict:
            return {k: int(v) for k, v in s.execute(
                select(col, func.count()).where(col.is_not(None)).group_by(col)).all()}

        facets = {"status": _facet(dim.c.status),
                  "domain_category": _facet(dim.c.domain_category),
                  "access_mode": _facet(dim.c.access_mode),
                  "tier": _facet(dim.c.quality_tier)}
    return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size,
            "pages": (int(total or 0) + page_size - 1) // page_size, "facets": facets}


# ============================================================ §2 详情
@router.get("/registry/sources/{source_id}")
def get_source(source_id: str):
    blocked = _guard()
    if blocked is not None:
        return blocked
    try:
        with session_scope() as s:
            return service.detail_payload(s, _source_or_404(s, source_id))
    except service.RegistryError as exc:
        return _fail(exc.status, exc.code, exc.message, exc.detail)


@router.get("/registry/sources/{source_id}/probes")
def list_source_probes(source_id: str, limit: int = Query(20, ge=1, le=200)):
    """只读探测历史（探测**执行**归另一个 owner，见契约 §4）。"""
    blocked = _guard()
    if blocked is not None:
        return blocked
    try:
        with session_scope() as s:
            _source_or_404(s, source_id)
            rows = s.execute(select(ProbeRun).where(ProbeRun.source_id == source_id)
                             .order_by(ProbeRun.tested_at.desc(), ProbeRun.id.desc()).limit(limit)
                             ).scalars().all()
            items = [service.probe_payload(r) | {"probe_id": r.probe_id, "run_kind": r.run_kind,
                                                 "source_id": r.source_id} for r in rows]
    except service.RegistryError as exc:
        return _fail(exc.status, exc.code, exc.message, exc.detail)
    return {"items": items, "total": len(items)}


# ============================================================ §3 更新
@router.patch("/registry/sources/{source_id}")
def patch_source(source_id: str, payload: dict):
    blocked = _guard()
    if blocked is not None:
        return blocked
    payload = payload or {}
    unknown = [k for k in payload if k not in PATCH_FIELDS and k not in PATCH_SPECIAL]
    if unknown:
        return _fail(400, "BAD_FIELD", "不允许修改的字段：%s" % ", ".join(sorted(unknown)),
                     {"allowed": sorted(PATCH_FIELDS | PATCH_SPECIAL)})

    target_status = payload.get("status")
    new_role = payload.get("publisher_role")
    if new_role is not None and new_role not in service.PUBLISHER_ROLES:
        return _fail(422, "BAD_PUBLISHER_ROLE",
                     "publisher_role 不在枚举内：%s（可选 %s）"
                     % (new_role, ", ".join(service.PUBLISHER_ROLES)),
                     {"source_id": source_id, "allowed": list(service.PUBLISHER_ROLES)})
    # 状态迁移先在独立短事务里判定：非法迁移要 409 **并且**把这次越权尝试留在复核队列，
    # 因此不能和后面的字段更新共用同一个（会回滚的）事务（架构 §6.2）。
    current_status: str | None = None
    current_enabled: bool = False
    try:
        with session_scope() as s:
            row = _source_or_404(s, source_id)
            current_status = row.status
            current_enabled = bool(row.enabled)
            if target_status and target_status != current_status \
                    and not service.can_transition(current_status, target_status):
                review_service.enqueue(s, subject_type="source", subject_id=source_id,
                                       code="MANUAL_STATUS_OVERRIDE", severity="warning",
                                       message="人工尝试非法迁移 %s → %s" % (current_status,
                                                                              target_status))
    except service.RegistryError as exc:
        return _fail(exc.status, exc.code, exc.message, exc.detail)
    if target_status and target_status != current_status \
            and not service.can_transition(current_status, target_status):
        return _fail(409, "INVALID_STATUS_TRANSITION",
                     "状态机不允许 %s → %s" % (current_status, target_status),
                     {"source_id": source_id, "from": current_status, "to": target_status})

    # ---------------------------------------------------------------- 准入闸门（AUD-ADM-01）
    # 只有"让源变成可被调度器认领"的写入才需要证据准入：
    #   * `enabled` 由 false → true；
    #   * `status` 迁移到 `active`。
    # 停用（enabled=false）/降级/停采永远允许（那只是收紧），但必须让调度器的取消缓存立刻失效。
    enable_requested = payload.get("enabled") is not None and bool(payload.get("enabled"))
    active_requested = bool(target_status) and target_status == "active"
    needs_admission = (enable_requested and not current_enabled) or \
                      (active_requested and current_status != "active")
    decision = None
    if needs_admission:
        actor = payload.get("actor") or "user"
        reason = payload.get("reason") or payload.get("notes") or "人工治理动作"
        try:
            with session_scope() as s:
                decision = admission.admit(s, source_id, actor=actor, reason=reason,
                                           target_enabled=True)
                if not decision.ok:
                    # 拒绝启用必须留痕（复核队列），不允许静默失败
                    admission.enqueue_denial(s, decision)
        except service.RegistryError as exc:
            return _fail(exc.status, exc.code, exc.message, exc.detail)
        if not decision.ok:
            # 状态迁移冲突 → 409；纯属性写入（enabled）不满足前置条件 → 422
            code_status = 409 if active_requested else 422
            return _fail(code_status, "ADMISSION_DENIED",
                         "准入未通过（%s）：%s" % (decision.code, decision.summary()),
                         {"source_id": source_id, "decision_code": decision.code,
                          "failed_codes": [c.code for c in decision.failed],
                          "checks": [c.as_dict() for c in decision.checks],
                          "actor": decision.actor, "reason": decision.reason})

    try:
        with session_scope() as s:
            row = _source_or_404(s, source_id)
            changed: list[str] = []
            audit: dict[str, tuple] = {}

            for key in PATCH_FIELDS:
                # `enabled` 不允许在这里被直接赋值：开启必须经 `admission.apply_admission()`
                # （证据准入的唯一落库点，AUD-ADM-01），关闭走下面的显式分支。
                if key == "enabled":
                    continue
                if payload.get(key) is not None and getattr(row, key) != payload[key]:
                    audit[key] = (getattr(row, key), payload[key])
                    setattr(row, key, payload[key])
                    changed.append(key)

            # publisher_role 是独立性计数的口径字段：必须与早期草稿列 role 同步写入，
            # 并留下审计行（谁把 index 改成 primary 直接改变独立性结论）。
            if new_role and new_role != service.role_of(row):
                audit["publisher_role"] = (service.role_of(row), new_role)
                row.publisher_role = new_role
                row.role = new_role
                changed.append("publisher_role")

            if payload.get("adapter") is not None:
                adapter = payload["adapter"] or {}
                if isinstance(adapter, str):
                    adapter = {"name": adapter}
                if adapter.get("name"):
                    row.adapter = adapter["name"]
                    changed.append("adapter")
                if "config" in adapter:
                    row.adapter_config = adapter.get("config") or {}
                    changed.append("adapter_config")

            if payload.get("quality_overrides"):
                merged = dict(row.quality_overrides or {})
                merged.update(payload["quality_overrides"])
                row.quality_overrides = merged
                audit["quality_overrides"] = (None, payload["quality_overrides"])
                service.recompute_quality(row, payload["quality_overrides"])
                changed.append("quality")

            new_key = payload.get("independence_key")
            if new_key and new_key != row.independence_key:
                if not (payload.get("reason") or payload.get("notes")):
                    return _fail(422, "REASON_REQUIRED",
                                 "修改 independence_key 必须给出 reason（人工归并理由要留痕）",
                                 {"source_id": source_id})
                audit["independence_key"] = (row.independence_key, new_key)
                row.independence_key = new_key
                changed.append("independence_key")

            new_group = payload.get("source_group_id")
            if new_group and new_group != row.source_group_id:
                service.ensure_group(
                    s, group_id=new_group, display_name=new_group,
                    group_reason=payload.get("group_reason") or "same_org_multi_channel",
                    organization_id=row.organization_id, member_source_id=row.source_id,
                    added_by="review")
                audit["source_group_id"] = (row.source_group_id, new_group)
                row.source_group_id = new_group
                changed.append("source_group_id")

            if payload.get("group_reason") and row.source_group_id:
                grp = s.get(SourceGroup, row.source_group_id)
                if grp is not None and grp.group_reason != payload["group_reason"]:
                    grp.group_reason = payload["group_reason"]
                    changed.append("group_reason")

            # 非状态类变更统一写一行审计（from=to=当前状态，reason_code=MANUAL_PATCH）
            service.record_governance_change(s, row, audit,
                                             actor=payload.get("actor") or "user")

            if target_status and target_status != row.status:
                service.transition(s, row, target_status,
                                   reason_code=payload.get("reason_code") or "manual_patch",
                                   reason=payload.get("reason") or payload.get("notes")
                                   or "人工治理动作",
                                   actor=payload.get("actor") or "user")
                changed.append("status")

            # `enabled` 的两个方向都在这里落地：
            #   开 → 只能经 `admission.apply_admission()`（decision 已在上面通过）；
            #   关 → 随时允许（收紧），并且要立刻让调度器的取消缓存失效。
            if enable_requested and not row.enabled:
                admission.apply_admission(s, row, decision,
                                          actor=payload.get("actor") or "user",
                                          reason=payload.get("reason") or payload.get("notes")
                                          or "人工治理动作",
                                          target_status=None)
                changed.append("enabled")
            elif payload.get("enabled") is not None and not bool(payload.get("enabled")) \
                    and row.enabled:
                audit["enabled"] = (True, False)
                row.enabled = False
                changed.append("enabled")

            s.flush()
            card = service.snapshot(s, [row])[0]
            card.update(service.source_detail_extra(row))
    except service.RegistryError as exc:
        return _fail(exc.status, exc.code, exc.message, exc.detail)
    if "enabled" in changed or "status" in changed:
        # 同进程内的调度器不用等缓存 TTL：暂停/取消立刻生效（AUD-SCH-02）
        admission.note_pause(source_id)
    return {"source": card, "changed": changed}


# ---------------------------------------------------------------- 准入预检（只读）
@router.get("/registry/sources/{source_id}/admission")
def get_source_admission(source_id: str, actor: str | None = None):
    """
    只读预检：这台源**现在**能不能被启用（六项检查 + 暂停/取消闸门状态）。

    与 `PATCH` 用的是同一个 `admission.admit()`，因此"预检通过 ⇔ 启用会成功"，
    前端不必靠试错来猜，也方便审计直接取证。
    """
    blocked = _guard()
    if blocked is not None:
        return blocked
    try:
        with session_scope() as s:
            _source_or_404(s, source_id)
            decision = admission.admit(s, source_id, actor=actor or "user",
                                       reason="准入预检（只读）", target_enabled=False)
    except service.RegistryError as exc:
        return _fail(exc.status, exc.code, exc.message, exc.detail)
    return {"source_id": source_id, "admission": decision.as_dict(),
            "pause": admission.pause_state(source_id, refresh=True).as_dict()}


# ============================================================ §6 独立性与分组
@router.get("/registry/independence/summary")
def independence_summary(domain_category: str | None = None, window_days: int | None = None):
    blocked = _guard()
    if blocked is not None:
        return blocked
    with session_scope() as s:
        return service.independence_summary(s, domain_category=domain_category)


@router.get("/registry/groups")
def list_groups(organization_id: str | None = None, reason: str | None = None,
                page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=PAGE_MAX)):
    blocked = _guard()
    if blocked is not None:
        return blocked
    with session_scope() as s:
        rows = service.groups_summary(s, organization_id=organization_id, reason=reason)
    total = len(rows)
    start = (page - 1) * page_size
    return {"items": rows[start:start + page_size], "total": total, "page": page,
            "page_size": page_size, "pages": (total + page_size - 1) // page_size}


@router.get("/registry/organizations")
def list_organizations(q: str | None = None, page: int = Query(1, ge=1),
                       page_size: int = Query(50, ge=1, le=PAGE_MAX)):
    blocked = _guard()
    if blocked is not None:
        return blocked
    with session_scope() as s:
        rows = service.organizations_summary(s)
    if q:
        needle = q.lower()
        rows = [r for r in rows
                if needle in (r["display_name"] or "").lower()
                or needle in (r["organization_id"] or "").lower()
                or any(needle in d for d in r["domains"])]
    total = len(rows)
    start = (page - 1) * page_size
    return {"items": rows[start:start + page_size], "total": total, "page": page,
            "page_size": page_size, "pages": (total + page_size - 1) // page_size}


# ============================================================ §7 批量导入
def _decode_upload(raw: bytes, filename: str | None) -> tuple[str, str]:
    fmt = "csv" if str(filename or "").lower().endswith(".csv") else "json"
    try:
        return raw.decode("utf-8-sig"), fmt
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace"), fmt


def _parse_multipart_fallback(body: bytes, ctype: str) -> dict[str, tuple[str | None, bytes]]:
    """
    标准库实现的 multipart 解析回退。

    为什么需要它：FastAPI 的 `request.form()` 依赖可选依赖 `python-multipart`，
    而本仓 venv 并没有安装它（也不该为了一个上传端点装包）。装了就用官方实现，
    没装就用 `email` 模块解析同一份字节流——契约 §7 的 `file` 上传因此始终可用。
    """
    from email.parser import BytesParser
    from email.policy import HTTP

    msg = BytesParser(policy=HTTP).parsebytes(
        b"Content-Type: " + ctype.encode("latin-1") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
    out: dict[str, tuple[str | None, bytes]] = {}
    if not msg.is_multipart():
        return out
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        payload = part.get_payload(decode=True) or b""
        filename = part.get_filename()
        out[name] = (filename, payload)
    return out


async def _read_upload(request: Request) -> dict[str, tuple[str | None, bytes]]:
    try:
        form = await request.form()
    except (AssertionError, RuntimeError):
        return _parse_multipart_fallback(await request.body(),
                                         request.headers.get("content-type") or "")
    out: dict[str, tuple[str | None, bytes]] = {}
    for key, value in form.multi_items():
        if hasattr(value, "read"):
            out[key] = (getattr(value, "filename", None), await value.read())
        else:
            out[key] = (None, str(value).encode("utf-8"))
    return out


def _do_dry_run(content: str | bytes, fmt: str, mode: str, filename: str | None) -> dict:
    with session_scope() as s:
        return import_service.run_dry_run(s, content=content, fmt=fmt, mode=mode,
                                          actor="user", filename=filename)


@router.post("/registry/import/dry-run")
async def import_dry_run(request: Request):
    """
    支持两种入参（契约 §7）：
      1) multipart/form-data：`file=<.json|.csv>`（可带 `mode=merge|replace`）
      2) application/json：`{"format":"json|csv","content":"<raw text>","mode":"merge"}`
    全模块唯一的 `async def`：读上传体必须在事件循环里做，随后把解析/校验/落库
    交给 `run_in_threadpool`，与 api/sources.py 的“同步实现 + 线程池执行”同构。
    """
    blocked = _guard()
    if blocked is not None:
        return blocked
    ctype = (request.headers.get("content-type") or "").lower()
    mode, filename, content, fmt = "merge", None, None, "json"
    if "multipart/form-data" in ctype:
        upload = await _read_upload(request)
        if "file" not in upload:
            return _fail(400, "IMPORT_FORMAT_ERROR", "multipart 请求必须提供 file 字段")
        filename, raw = upload["file"]
        content, fmt = _decode_upload(raw, filename)
        mode = (upload.get("mode", (None, b"merge"))[1] or b"merge").decode("utf-8", "replace")
    elif "application/json" in ctype:
        body = await request.json() or {}
        content = body.get("content") or body.get("payload")
        fmt = (body.get("format") or "json").lower()
        mode = body.get("mode") or "merge"
        filename = body.get("filename")
        if isinstance(content, (dict, list)):
            content = json.dumps(content, ensure_ascii=False)
    else:
        content = (await request.body()).decode("utf-8-sig", errors="replace")
    if not content:
        return _fail(400, "IMPORT_FORMAT_ERROR", "请求体为空：需要 file 或 content")
    # 上传体积上限：审计实测 58 MiB 的 JSON 会让 dry-run 常驻 60 MB 行 + RSS +152 MiB、
    # commit 单事务持锁 42 秒并造成并发写 500。这里在解析前就拒绝，避免"先爆内存再报错"。
    max_bytes = int(getattr(settings, "registry_import_max_bytes", 8 * 1024 * 1024))
    if len(content.encode("utf-8")) > max_bytes:
        return _fail(413, "IMPORT_TOO_LARGE",
                     "导入内容超过上限（%d MiB）：请拆分文件后分批导入" % (max_bytes // (1024 * 1024)))
    try:
        return await run_in_threadpool(_do_dry_run, content, fmt, mode, filename)
    except service.RegistryError as exc:
        return _fail(exc.status, exc.code, exc.message, exc.detail)
    except ValueError as exc:                      # 空 id / 非法行导致的兜底
        return _fail(400, "IMPORT_FORMAT_ERROR", "导入内容无法解析：%s" % str(exc)[:200])


def _do_commit(batch_ref: str) -> dict:
    with session_scope() as s:
        return import_service.commit_batch(s, batch_ref)


@router.post("/registry/import/{batch_id}/commit")
def import_commit(batch_id: str):
    blocked = _guard()
    if blocked is not None:
        return blocked
    try:
        return _do_commit(batch_id)
    except service.RegistryError as exc:
        return _fail(exc.status, exc.code, exc.message, exc.detail)


@router.get("/registry/import/batches")
def import_batches(limit: int = Query(20, ge=1, le=200)):
    blocked = _guard()
    if blocked is not None:
        return blocked
    with session_scope() as s:
        rows = import_service.list_batches(s, limit=limit)
    return {"items": rows, "total": len(rows)}


# ============================================================ §8 人工复核
@router.get("/registry/review")
def list_review(state: str | None = "open", severity: str | None = None,
                subject_type: str | None = None, reason_code: str | None = None,
                limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    blocked = _guard()
    if blocked is not None:
        return blocked
    with session_scope() as s:
        return review_service.list_items(s, state=state, severity=severity,
                                         subject_type=subject_type, reason_code=reason_code,
                                         limit=limit, offset=offset)


@router.get("/registry/review/summary")
def review_summary():
    blocked = _guard()
    if blocked is not None:
        return blocked
    with session_scope() as s:
        return review_service.summary(s)


@router.post("/registry/review/{item_id}")
def post_review(item_id: str, payload: dict):
    blocked = _guard()
    if blocked is not None:
        return blocked
    payload = payload or {}
    decision = payload.get("decision") or payload.get("review_result")
    if not decision:
        return _fail(400, "BAD_DECISION", "必须提供 decision（%s）"
                     % "/".join(review_service.DECISIONS))
    try:
        with session_scope() as s:
            return review_service.resolve(s, item_id, decision,
                                          note=payload.get("note") or payload.get("review_note"),
                                          reviewer=payload.get("reviewer") or "user")
    except service.RegistryError as exc:
        return _fail(exc.status, exc.code, exc.message, exc.detail)


@router.post("/registry/review/{item_id}/assign")
def assign_review(item_id: str, payload: dict):
    blocked = _guard()
    if blocked is not None:
        return blocked
    assignee = (payload or {}).get("assignee")
    if not assignee:
        return _fail(400, "BAD_REQUEST", "必须提供 assignee")
    try:
        with session_scope() as s:
            return review_service.assign(s, item_id, assignee)
    except service.RegistryError as exc:
        return _fail(exc.status, exc.code, exc.message, exc.detail)


# ============================================================ §9 导出
@router.get("/registry/export")
def export_registry(format: str = Query("csv"), status: str | None = None,
                    domain_category: str | None = None, access_mode: str | None = None,
                    organization_id: str | None = None):
    blocked = _guard()
    if blocked is not None:
        return blocked
    if format not in ("csv", "json"):
        return _fail(422, "BAD_FORMAT", "不支持的导出格式：%s（csv/json）" % format)
    with session_scope() as s:
        base = _apply_filters(select(RegistrySource), status=status,
                              domain_category=domain_category, access_mode=access_mode,
                              tier=None, endpoint_kind=None, organization_id=organization_id,
                              source_group_id=None, independence_key=None, min_quality=None,
                              needs_review=None, search=None)
        rows = s.execute(base.order_by(RegistrySource.source_id)).scalars().all()
        ids = [r.source_id for r in rows]
        org_ids = {r.organization_id for r in rows}
        gids = {r.source_group_id for r in rows if r.source_group_id}
        orgs = {o.organization_id: o for o in s.execute(
            select(Organization).where(Organization.organization_id.in_(org_ids))
        ).scalars().all()} if org_ids else {}
        groups = {g.group_id: g for g in s.execute(
            select(SourceGroup).where(SourceGroup.group_id.in_(gids))
        ).scalars().all()} if gids else {}
        probes = service.fetch_probe_map(s, ids)
        review_ids = service.open_review_source_ids(s, ids)
        records = [service.export_record(r, org=orgs.get(r.organization_id),
                                         group=groups.get(r.source_group_id or ""),
                                         probe=probes.get(r.source_id),
                                         needs_review=r.source_id in review_ids) for r in rows]
    if format == "json":
        return {"registry_version": "v0.6", "generated_at": service.iso_z(utcnow()),
                "generator": "information-workbench registry-export", "sources": records}
    body = service.export_csv(records)
    return Response(content=body.encode("utf-8-sig"),
                    media_type="text/csv; charset=utf-8-sig",
                    headers={"Content-Disposition":
                             'attachment; filename="registry_v0.6.csv"'})
