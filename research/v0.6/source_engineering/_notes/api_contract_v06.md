# v0.6 生产 API 契约（registry / import / health / review）

> 本文件是**前后端并行开发的唯一契约来源**。字段名一旦写入这里，实现方不得擅自改名；
> 新增字段只能追加，不得改变既有字段语义（v0.5 前端已在消费 `/api/v1/sources` 等旧接口，旧接口一律不动）。
> 所有响应统一 `application/json`；错误响应沿用既有格式 `{"error": {"code": "...", "message": "...", "detail": {...}}}`。

## 0. 通用约定

- 前缀：`/api/v1/registry/*`（新），旧 `/api/v1/sources|endpoints|subscriptions|publishers|channels|health|jobs` 保持不变。
- 分页：`page`（1 起）、`page_size`（默认 50，上限 200）。响应含 `total`、`page`、`page_size`。
- 排序：`sort` 取值 `quality_desc|quality_asc|name_asc|updated_desc|status_asc|probe_desc`。
- 时间：ISO8601 UTC 字符串（`2026-11-29T09:00:00Z`）。
- 枚举（与 `06_SOURCE_REGISTRY_SCHEMA.json` 一致）：
  - `status`: candidate|probed|verified|active|degraded|suspended|dead|retired
  - `endpoint_kind`: rss|atom|json_api|xml_api|open_data|html_list|html_detail|pdf_doc|sitemap|js_render|calendar|email|manual_only
  - `access_mode`: open|free_key|institutional|manual|blocked|unknown
  - `domain_category`: ai_compute|research|macro_econ|gov_policy|listed_filings|jobs_demand|engineering|energy_env|social_pop|health|other
  - `observed_format`: rss|atom|rdf|xml_other|json|html|pdf|csv|text|binary|empty|unknown|not_probed
  - `tier`: A|B|C|D|E
  - `publisher_role`: primary|index|aggregator|mirror|syndication|republisher|manual

## 1. 注册中心列表

`GET /api/v1/registry/sources`

查询参数（全部可选，多个用逗号分隔表示 OR）：
`q`（名称/机构/URL 模糊搜索）、`status`、`domain_category`、`access_mode`、`tier`、`endpoint_kind`、`organization_id`、`source_group_id`、`independence_key`、`needs_review`（true/false）、`min_quality`、`sort`、`page`、`page_size`

```jsonc
{
  "items": [{
    "source_id": "src_xxxxxxxxxxxxxxxx",
    "display_name": "国家统计局·最新发布",
    "organization_id": "org_xxx", "organization_name": "国家统计局",
    "publisher_id": "pub_xxx", "publisher_name": "国家统计局",
    "publisher_role": "primary",
    "source_group_id": "grp_xxx", "group_reason": "same_org_multi_channel",
    "independence_key": "org_xxx",
    "country": "CN", "languages": ["zh"], "domain_category": "macro_econ",
    "endpoint": "https://www.stats.gov.cn/sj/zxfb/",
    "endpoint_kind": "html_list", "observed_format": "html",
    "access_mode": "open", "status": "verified",
    "quality": {"score": 88.0, "tier": "A", "access": 1.0, "metadata": 0.9,
                "freshness": 0.9, "authority": 0.95, "stability": 0.5, "legal": 0.9},
    "probe": {"tested_at": "...", "http_status": 200, "sample_obtained": true,
              "sample_parsed": true, "sample_count": 23, "text_chars": 3400,
              "date_available": true, "elapsed_ms": 420, "bytes": 21484,
              "failure_stage": null, "failure_reason": null, "lts_stable": null},
    "health": {"state": "healthy", "consecutive_failures": 0, "next_run_at": "...",
               "backoff_until": null, "drift_flags": []},
    "needs_manual_review": false,
    "updated_at": "..."
  }],
  "total": 141, "page": 1, "page_size": 50,
  "facets": {
    "status": {"verified": 60, "degraded": 12, "...": 0},
    "domain_category": {"research": 29, "...": 0},
    "access_mode": {"open": 120, "...": 0},
    "tier": {"A": 50, "...": 0}
  }
}
```

## 2. 来源详情

`GET /api/v1/registry/sources/{source_id}`

```jsonc
{
  "source": { /* 同列表项，另加如下字段 */ 
    "alt_endpoints": [], "auth_notes": "", "rate_policy": {"min_interval_s": 2.0,
      "recommended_poll": "1h", "honors_robots": true, "etag_supported": true,
      "last_modified_supported": false},
    "legal": {"robots_status": "allowed", "terms_url": "...", "license": "gov_open_data", "notes": ""},
    "adapter": {"name": "html_trafilatura", "config": {}, "degradation_path": "html_to_selector"},
    "evidence": ["https://..."], "notes": "...", "legacy_ep_id": 1234,
    "created_at": "...", "status_changed_at": "..."
  },
  "identity": {
    "organization": {"organization_id": "org_xxx", "display_name": "国家统计局",
                     "homepage": "https://www.stats.gov.cn/", "independence_key": "org_xxx",
                     "source_count": 2, "publisher_count": 1},
    "publisher": {"publisher_id": "pub_xxx", "display_name": "国家统计局", "role": "primary"},
    "group": {"source_group_id": "grp_xxx", "reason": "same_org_multi_channel",
              "members": [{"source_id": "src_a", "display_name": "..."}]}
  },
  "probes": [{ /* 最近 20 次，结构同 probe_runs */ }],
  "status_history": [{"from": "candidate", "to": "verified", "at": "...", "by": "probe",
                      "reason": "sample_parsed"}],
  "review_items": [{"item_id": 12, "severity": "warning", "code": "GROUP_REASON_MISSING",
                    "message": "...", "state": "open"}],
  "drift_events": [{"at": "...", "kind": "format_change", "detail": {"from": "rss", "to": "html"}}]
}
```

404：`{"error":{"code":"SOURCE_NOT_FOUND","message":"..."}}`

## 3. 更新来源（治理动作，全部留审计）

`PATCH /api/v1/registry/sources/{source_id}`

```jsonc
{"status": "suspended", "access_mode": "manual", "notes": "robots 禁止",
 "source_group_id": "grp_xxx", "group_reason": "syndication",
 "independence_key": "org_xxx", "quality_overrides": {"legal": 0.0},
 "adapter": {"name": "html_selector", "config": {"selectors": ["div.article"]}}}
```

- 全部字段可选；`status` 变更必须符合状态机白名单，否则 409 `{"error":{"code":"INVALID_STATUS_TRANSITION",...}}`
- 返回 `{"source": {...}, "changed": ["status", "notes"]}`
- 每次变更写 `status_history` / `audit_log`

## 4. 探测

`POST /api/v1/registry/sources/{source_id}/probe` → 同步执行（限速、每源 1 次，15 分钟内重复请求返回缓存结果并置 `cached=true`）

```jsonc
{"probe_run_id": 881, "cached": false, "result": {
  "tested_at": "...", "http_status": 200, "dns_ok": true, "robots_status": "allowed",
  "observed_format": "html", "levels": {"official_entry_reachable": true,
    "endpoint_reachable": true, "sample_obtained": true, "sample_parsed": true},
  "sample_count": 23, "text_chars": 3400, "date_available": true,
  "elapsed_ms": 420, "bytes": 21484, "capability_score": 100,
  "capability_class": "direct", "recommended_strategy": "...",
  "failure": null, "issues": []}}
```

`POST /api/v1/registry/probe-batch`
```jsonc
{"source_ids": ["src_a", "src_b"], "filter": {"status": ["probed"], "domain_category": ["gov_policy"]},
 "limit": 50}
```
→ `{"job_id": "v06_probe_batch", "queued": 2}`（后台任务，进度见 `/api/v1/jobs`）

`GET /api/v1/registry/sources/{source_id}/probes?limit=20` → `{"items": [{...probe_runs...}]}`

## 5. 健康与漂移

`GET /api/v1/registry/health/overview`
```jsonc
{"generated_at": "...", "totals": {"sources": 141, "healthy": 98, "degraded": 12,
  "suspended": 4, "dead": 11, "probing": 0},
 "by_domain_category": [{"domain_category": "research", "sources": 29, "healthy": 20, "degraded": 5}],
 "by_organization": [{"organization_id": "org_x", "organization_name": "SEC",
   "sources": 4, "failing": 4, "avg_quality": 45.0}],
 "top_failures": [{"source_id": "...", "display_name": "...", "consecutive_failures": 7,
   "last_error": "HTTP 403", "backoff_until": "..."}],
 "drift_open": 3}
```

`GET /api/v1/registry/health/drift?since=&limit=`
```jsonc
{"items": [{"drift_id": 5, "source_id": "...", "display_name": "...",
  "kind": "item_count_collapse|format_change|date_field_lost|body_length_shift|http_streak",
  "detected_at": "...", "before": {"items": 40}, "after": {"items": 0}, "severity": "high"}]}
```

## 6. 独立性与分组

`GET /api/v1/registry/independence/summary`
```jsonc
{"naive_source_count": 141, "publisher_count": 122, "organization_count": 109,
 "group_count": 127, "primary_only_organization_count": 89, "inflation_ratio": 1.58,
 "by_domain_category": [{"domain_category": "research", "sources": 29, "organizations": 21,
   "groups": 24, "inflation_ratio": 1.38}]}
```

`GET /api/v1/registry/groups` → `{"items":[{"source_group_id","reason","member_count","organizations":[...],"avg_quality"}]}`
`GET /api/v1/registry/organizations` → `{"items":[{"organization_id","display_name","country","source_count","publisher_count","avg_quality","domains":[...]}]}`

## 7. 批量导入

`POST /api/v1/registry/import/dry-run`
- `multipart/form-data`：`file`（.json/.csv），或 `application/json`：`{"format":"json|csv","content":"<raw text>"}`
- 可选 `mode=merge|replace`（默认 merge）

```jsonc
{"batch_id": 7, "status": "dry_run", "summary": {
   "total": 141, "valid": 132, "errors": 6, "warnings": 11,
   "duplicates": 2, "identity_conflicts": 1, "new": 130, "updated": 11},
 "issues": [{"severity": "error", "code": "DUPLICATE_ENDPOINT",
   "candidate_id": "src_b", "field": "endpoint", "message": "..."}],
 "preview": [{"source_id": "src_xxx", "display_name": "...", "action": "create|update|skip",
   "diff": {"status": ["probed", "verified"]}}],
 "probe_tasks": 132}
```

`POST /api/v1/registry/import/{batch_id}/commit` → `{"batch_id":7,"status":"committed","created":130,"updated":11,"skipped":0,"probe_queued":132}`
`GET /api/v1/registry/import/batches?limit=20` → `{"items":[{"batch_id","filename","status","summary","created_at","committed_at"}]}`

## 8. 人工复核

`GET /api/v1/registry/review?state=open&severity=error,warning&limit=100`
```jsonc
{"items": [{"item_id": 3, "source_id": "src_x", "display_name": "...",
  "severity": "error", "code": "NO_EVIDENCE", "message": "...", "created_at": "...",
  "reviewer": null, "review_result": null}], "total": 17}
```
`POST /api/v1/registry/review/{item_id}` → `{"decision":"valid|invalid|needs_more","note":"...","reviewer":"..."}`
`GET /api/v1/registry/review/summary` → `{"open": 17, "resolved_today": 5, "by_code": {"NO_EVIDENCE": 3}}`

## 9. 导出

`GET /api/v1/registry/export?format=csv|json&status=&domain_category=` → 文件下载（`text/csv; charset=utf-8-sig` 或 `application/json`）

## 10. 错误码清单

| code | HTTP | 含义 |
|---|---|---|
| `SOURCE_NOT_FOUND` | 404 | source_id 不存在 |
| `INVALID_STATUS_TRANSITION` | 409 | 状态机不允许该迁移 |
| `IMPORT_FORMAT_ERROR` | 400 | 上传文件无法解析 |
| `IMPORT_SCHEMA_ERROR` | 422 | 校验未通过（dry-run 仍返回 200，commit 前必须 0 error） |
| `IMPORT_BATCH_NOT_FOUND` | 404 | batch_id 不存在 |
| `IMPORT_ALREADY_COMMITTED` | 409 | 批次已提交 |
| `PROBE_RATE_LIMITED` | 429 | 同源 15 分钟内重复探测 |
| `PROBE_BUDGET_EXCEEDED` | 429 | 全局预算耗尽 |
| `REGISTRY_DISABLED` | 503 | `settings.registry.enabled=false` |
