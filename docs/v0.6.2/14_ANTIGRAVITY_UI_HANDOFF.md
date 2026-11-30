# 14 Antigravity 前端交接（v0.6.2 Phase H · 4 项）

本轮只修实际缺陷，未重做视觉体系，未新增动画/徽章体系/仪表盘，未改动 `backend/**`。

- 前端代码：`frontend/src/**`（详见下表）
- 验收脚本：`research/v0.6.2/experiments/ui_acceptance_v062.py`（Playwright，真实后端 + 真实本地库）
- 验收记录：`research/v0.6.2/records/ui_acceptance_v062.json`（**70 条断言全部通过 / 0 失败**）
- 截图：`research/v0.6.2/records/ui_shots/*.png`（**25 张**，命名 `theme_width_state.png`）
- 后端待配合项：`research/v0.6.2/records/ui_backend_requests.md`
- 复现环境：后端 `127.0.0.1:8099`，`IW_DB_PATH=data/runtime/v062_ui.db`（由 `workbench.db` 经 sqlite3 backup API 复制，`workbench.db` 未被写入），
  `IW_SCHEDULER=false`；前端 `frontend/dist` 由后端同源托管。
- 构建：机器上没有 `npm` 脚本可用，按本仓已验证的方式用托管 Node 直跑
  `node node_modules/typescript/bin/tsc -b` + `node node_modules/vite/bin/vite.js build`；
  `node_modules` 由托管 pnpm 安装（未在仓库留下 `pnpm-lock.yaml`）。

## 一、已修复（本轮完成）

| 项 | 缺陷 | 关键改动文件 | 验收证据 |
| --- | --- | --- | --- |
| UI-01 | 领域菜单出现 `carbonbrief.org`、`www.gov.uk` 等主机名（数据源错用 `Publisher.domain`） | `frontend/src/lib/domains.ts`（新增）、`frontend/src/pages/Latest.tsx` | 菜单 14 个选项、主机名 0 个；选「未分类」取到 3 条 `www.gov.uk` 原文；受控领域筛选 111 条全部同域；`light_1366_domain_unknown.png`、`light_1366_domain_controlled.png` |
| UI-02 | 默认信息流先看到未来预定 / 无正文 / 索引噪音 | `frontend/src/lib/materialView.ts`（新增）、`frontend/src/components/MaterialViewBar.tsx`（新增）、`Latest.tsx`、`pages/Today.tsx`、`pages/EventDetail.tsx` | 默认视图 0 条 `MISSING`、0 条 `FUTURE_DATE`；开关后 40/40 条全部回来（`missing=12` 重新出现）；历史补采沿用既有 `TimeStateChip`（slate 语义色）；`light_1366_show_all.png` |
| UI-03 | 摘要条目挂「完整正文」标题、`&#8217;` 等 HTML 实体残留、出处需多步 | `components/ui.tsx`（`ContentStateChip`/`BackfillChip`）、`components/ArticleDetail.tsx`、`components/ArticleList.tsx` | 三态 chip「完整原文/仅摘要/正文缺失」；`SUMMARY_ONLY` 段落标题改为「可用内容（仅摘要，非全文）」+ 明确提示；正文渲染前 `decodeHtmlEntities()`；出处一行含原始 URL（可点）+ `registry_source_id` → `/sources/registry/<id>`（实测 2572 → `src_smasq3bajhqrji35` 可跳）；`light_1366_detail.png`、`light_1366_registry.png` |
| UI-04 | 双主题 × 双分辨率 + 四态未实测；阅读保存工作流未复验 | `ArticleDetail.tsx`（note 保存区 `data-testid`）、`ArticleList.tsx`（行属性）| 浅/深色 × 1366×768 / 1920×1080 全矩阵；加载/空/失败/正常四态；真实用户任务全流程通过（见下） |

### 真实用户任务（唯一"必须真的操作"的验收）

浅色 1366 与深色 1920 各跑一遍，逐步 DOM 断言记录在 JSON 的 `checks` 中：

1. `/latest?value_tier=S,A&since_hours=168` → 找到 12 条近 7 天高价值材料（默认视图已排除未来/无正文）；
2. 点开第 1 条 → 正文三态 chip = `FULL`（完整原文）；
3. 核对出处：原始 URL 可见且可点（`https://www.gov.uk/government/consultations/...`）；登记来源链接缺失时显示「此条非注册中心采集链路入库」，另一条带 `registry_source_id` 的样本已验证可跳注册中心；
4. 写入研究笔记 → 点「保存笔记」→ 状态显示「已保存至本地笔记库」；
5. **刷新页面后笔记仍在**（浅色标记 `UI验收笔记 light-1366 …`、深色 `dark-1920 …`），并额外用 `GET /api/v1/notes/{id}` 核对服务端内容一致。

截图：`light_1366_note_saved.png`、`light_1366_note_reloaded.png`、`dark_1920_note_saved.png`、`dark_1920_note_reloaded.png`。

### 构建

- `tsc -b`：0 错误
- `vite build`：通过，`dist` 合计 744,399 字节（+约 7 kB）
- 变化：`index` 主包 359.37 → 359.42 kB（gzip 114.77 → 114.78），`Latest` 10.22 → 13.75 kB（gzip 4.08 → 5.80），`ArticleDetail` 20.58 → 23.11 kB（gzip 6.74 → 7.51），`EventDetail` 29.63 → 29.95 kB（gzip 8.62 → 8.76）

## 二、仍需要进一步优化的前端问题（未完成 / 待后端字段）

1. **领域筛选仍是客户端收敛**
   - 页面：`/latest` 领域下拉。
   - 复现：`GET /api/v1/articles?domain=信息技术与人工智能&size=40` 返回 `total=916`，首 40 条混 7 个领域（后端 `secondary_domains LIKE` 过宽，见 `ui_backend_requests.md` 第 6 条）。
   - 期望：后端改为主域精确匹配后，前端去掉 `baseItems` 里的精确收敛，恢复服务端分页与 `total` 一致。
2. **「未分类」只扫最近 ≤1000 条**
   - 页面：`/latest` 选「未分类」。
   - 复现：库内主域为空的 132 条与主机名条目发布时间早于最近 200 条，需要翻 5 页才能命中（实测命中 3 条 `www.gov.uk`）。
   - 期望：后端提供 `domain_state=UNKNOWN` 过滤，前端改为单次分页查询并去掉扫描上限。
3. **材料视图分页计数不一致**
   - 页面：`/latest` 分页脚。
   - 复现：默认隐藏 12/40 条时，右下 `page/pages` 与 `total` 仍按后端全量算。
   - 期望：后端支持 `readable_only=1`（排除未来/正文缺失），前端可直接使用服务端计数。
4. **索引/聚合条目暂无法识别**
   - 页面：`/latest`、事件详情「原始材料清单」。
   - 复现：`articles.publisher_role` 列与 `is_primary_material` 字段当前库/接口均不存在，隐藏计数里 `index` 恒为 0。
   - 期望：字段落地后自动生效（前端已按字段名接入），需一次回归确认。
5. **仅摘要条目默认保留**
   - 页面：`/latest` 默认视图。
   - 复现：默认视图仍会显示带「仅摘要」chip 的条目（遵循「只隐藏确实无正文」的口径）。
   - 期望：若产品希望默认也隐藏仅摘要，只需把 `materialView.cardHideReasons` 里的判定改为 `!== "FULL"`（一处开关），需产品确认后再动。
6. **阅读器正文为纯文本渲染**
   - 页面：`/article/:id` 阅读区。
   - 复现：正文段落、小标题、列表均按原样文本流展示，长文可读性一般。
   - 期望：如后续要结构化排版，需先在后端保留段落边界（当前 `clean_content` 已无结构信息），属新需求，非本轮缺陷。
7. **`Sources` / `Topics` 页仍用机构站点域名选择器**
   - 页面：`/sources`、`/topics`。
   - 复现：这两个页面的「域名」下拉仍是 `Publisher.domain`（`carbonbrief.org` 等）。
   - 期望：语义上此处就是**机构站点域名**（不是研究领域），本轮未改；若产品希望统一术语，需要单独一轮文案与交互调整。
8. **「今日」页与事件详情的材料开关不跨页记忆**
   - 页面：`/home`、`/events/:id`。
   - 复现：开关只存在组件状态，切换页面后回到默认「可读一手材料」。
   - 期望：如需要持久化，可写入 `localStorage`（与 `iw-density` 同机制），待确认默认值后再做。

## 三、明确未投入（按交接要求）

不做：新动画、主题重设计、更多徽章、模型配置装饰、"批量启用 107 来源"按钮、后端改动、
注册中心创建/导入交互重做、键盘无障碍全量补测。
