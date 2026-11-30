# 04 · 统一来源身份与独立性体系（Phase C）

> 关联缺陷：**ID-01（P1）/ ID-02（P2）/ ID-03（P1）/ SIG-04（P2）**
> 数字来源：`docs/v0.6.2/01_DEFECT_RESOLUTION_REGISTER.json`、`research/v0.6.2/records/identity_repro/`、
> `records/identity_review.json`、`records/identity_after_fix.json`、`records/identity_rollback_check.json`、
> `config/source_identity.rules.v1.json`、验收库 `data/runtime/v062_acceptance.db`

**一句话结论**：机构/发布者/材料身份从"三处各自硬编码"收敛为**一个版本化规则文件 + 一个解析服务**；
独立性只在「原始机构 × 来源角色」层计数，平台托管、索引、镜像、转载、同材料多版本都不再增数。
空库与升级库对 390 条来源逐行比较 **org/group/publisher/independence/role 0 差异**。

---

## 1. 身份模型（这是本轮最需要说清楚的一张表）

| 类别 | 定义 | 在本系统的体现 | 计入独立信源？ |
|---|---|---|---|
| **托管平台** | 只提供存放能力的域名（github.com、medium.com、gov.uk 的 Publishing Service、zenodo.org 等，共 44 项） | `source_identity.rules.v1.json: platform_domains`；命中即**不得**用作机构键 | 否（平台不是机构） |
| **原始发布者** | 直接发布该材料的实体（可以是机构下属部门） | `registry_sources.publisher_key` → `publishers` | 视角色 |
| **所属机构** | 对内容负责的法人/机构实体（独立性计数的单位） | `registry_sources.organization_id`（= `independence_key`） | **是（仅 primary）** |
| **关联机构** | 母子公司/集团关系（不合并，记关系） | 规则文件 `org_parent` + `registry_sources.notes` | 不合并计数 |
| **原始材料** | 一次真实的发布事件（文章/公告/数据集版本） | `articles` + `material_links.material_key` | 材料层计数单位 |
| **索引记录** | 只做元数据聚合的库（Crossref/OpenAlex/PubMed…） | `publisher_role ∈ {index, aggregator}` | 否（不增独立信源） |
| **镜像** | 同一材料的另一站点副本 | `material_links.link_kind='mirror'`、`group_reason='mirror_site'` | 否 |
| **转载/转发** | 非原始发布者再次发布同一材料 | `material_links.link_kind='reprint'`、`publisher_role='republisher'` | 否 |
| **同一材料不同版本** | 预印本/正式版、更新版 | `material_links` + `article_content_versions`（正文版本） | 不重复计 |
| **引用与独立评议** | 提到别人的 DOI ≠ 自己拥有它 | `material_links.link_kind='cites'`（`cites` 关系边） | 评议材料各自独立 |

---

## 2. 单一真源：`config/source_identity.rules.v1.json`

| 内容 | 规模/说明 |
|---|---|
| `version` | `v1`（带哈希，可审计、可回滚） |
| 机构审定注册表 | **275 家**（`organizations[]`，含 `canonical_name`、`aliases`、`homepage`、`parent`） |
| 平台域名 | **44 项**（精确匹配 registrable domain，不做后缀匹配——`customs.gov.cn`/`ons.gov.uk` 仍按域名归并） |
| 法律形式后缀 | `inc/ltd/gmbh/co/corp/llc/plc/ag/sa/…`（归一化时丢弃） |
| 语言别名 | 中英双语机构名（如 "国家统计局" ↔ "National Bureau of Statistics of China"，**仅显式声明才合并**） |
| 角色集合 | `independent_roles`（primary 等） / `non_independent_roles`（index/aggregator/mirror/syndication/republisher/manual） |

**加载方式（同一引擎，零复制）**：

| 侧 | 入口 | 实现 |
|---|---|---|
| 生产 | `backend/app/identity_service/resolver.py` | 直接 `R.load()` 读规则 |
| 研究 | `research/v0.6/source_engineering/src/se_v06/registry.py` | 通过 `importlib` 加载**同一个** `resolver`（不再硬编码平台域名） |
| 迁移脚本 | `scripts/migrate_v062.py --steps identity_rekey` | 用同一 resolver 重算并写库 |

parity 测试：`backend/tests/test_v062_identity.py`（生产侧）+ 研究侧 parity 用例（`research/.../tests`，
本轮研究工具合计 **64 passed**，基线 50）。

---

## 3. 四个缺陷的 before → after

| 缺陷 | 审计反例 | before | after | 证据 |
|---|---|---|---|---|
| **ID-01** | 比较 `merged_registry.json` 与运行库同 `source_id` 的 `organization_id` | **70 条不同**（文件保留平台域旧机构 ID）；`independence_key` 另一组 56 条不同 | **0 条**（org 与 independence_key 均一致）；空库 vs 升级库 390 条逐行 0 差异 | `records/identity_repro/`、`records/identity_after_fix.json` |
| **ID-02** | 同一输入调两端 `organization_id_for` | 对拍失败 **5/10**；语义错（错并 4 + 错拆 3）= **7/10** | 对拍失败 **0/10**；语义错 **0/10**；390 条交付记录两端同键 | 同上 + 研究侧 parity |
| **ID-03** | 独立性只认 `PUB:<pub_id>` | 同机构两栏目 = **2**；同一论文两索引 = **2**；无角色概念 | 同机构两栏目 = **1**；同平台两独立机构 = **2（正确区分）**；同论文两索引 = **1**；两真实机构 = **2（正例保留）**；未知角色 `uncertain=true` 且不计独立 | `test_v062_identity.py`、`records/identity_repro/` |
| **SIG-04** | 两篇独立评议（复现 vs 反驳）引同一 DOI | 两条都返回 `DOI:10.1234/example` → 合并成 **1** 材料 | **2 个材料** + 1 条 `cites` 边（`cited_materials()/citing_articles()` 可查）；同论文两索引仍 **1** 材料 | 同上 |

**ID-03 的收尾（本轮 lead 补）**：`signals/detector.py` 的 `pub_key`/`publisher_entropy` 原先仍按 `pub_id`。
现已改为调用 `identity_service.resolver.resolve_independence()`：独立角色 → `ORG:<org>`、
非独立角色 → `GROUP:<group>`、机构未知（v0.5 老文章）→ `LEGACY:<pub_id>` 并标 `indep_uncertain`。
为兼容只有 v0.5 表结构的最小夹具库，`registry_sources` JOIN 改为**有表才 JOIN**（缺表时退回旧键并标不确定）。
实测：`detect_candidates()` 返回 `as_of_source=REAL_NOW`、候选带 `independent_source_count=2` /
`publisher_entropy=0.6365`（新口径计算）。

---

## 4. 独立性计数规则（唯一口径）

| 情形 | 结果 | 依据 |
|---|---|---|
| 同一机构多个栏目 / 多语言版本 | **1** | `ORG:<org>` 键相同 |
| 同一平台上的多个独立机构（如 github.com 上的 DeepSeek / PyTorch / MITRE） | **分别计** | 平台域名不作机构键 → 按机构名 slug |
| 同一论文被多个索引收录 | **1** | 索引角色 → `publisher_role ∈ index/aggregator` → 不计独立 |
| 两篇独立评议引用同一 DOI | **2** | 引用建 `cites` 边，不作材料身份 |
| 镜像/转载/转发 | **不计**（同组只算 1） | 非独立角色 → `GROUP:<group>` |
| 机构未知 | **不计**（标 uncertain） | `UNCERTAIN:` 键，绝不猜成 primary |

---

## 5. 迁移、一致性与回滚

| 项目 | 结果 | 证据 |
|---|---|---|
| 空库导入 vs 升级库逐行比较 | 390 源 **0 差异**（org/group/publisher/independence/role）；两库均 275 机构 / 343 组 | `records/identity_repro/`、`records/deploy_repro/dep01_row_compare.json` |
| 迁移幂等性 | 二次 `--apply` **0 改动** | `records/migration_acceptance.json` |
| 回滚实测 | 59 个 group 行 + 343 组 + 390 源全部还原 | `records/identity_rollback_check.json` |
| 迁移形态 | **纯数据迁移，无表结构变更**（`required=true, revision=null`） | 台账 `ID-01.migration` |

---

## 6. 8 个同名 publisher 跨 org 与 70 条 group：**一个都没有硬合并**

| 项目 | 处理 | 数量 |
|---|---|---|
| 同名 publisher 跨 org | 保留为不同机构，逐条 `needs_review` | **8**（另 12 个歧义域名 + 7 个歧义名称一并列入 `records/identity_review.json`） |
| 待复核 group 关系 | 只把 `source_groups.organization_id` 指向当前机构，**不并组**；写入复核队列 | **70** 行 → `review_queue` 中 `IDENTITY_GROUP_REVIEW` **59 条** |
| 显式"不合并"裁决 | 记录在案（World Bank Group、arXiv/Cornell） | 2 条 |

```sql
-- 复核入口（验收库）
SELECT code, COUNT(*) FROM review_queue WHERE code LIKE 'IDENTITY%' GROUP BY code;
```

---

## 7. 未解决 / 残余风险（如实列出）

1. **同机构多域名仍可能拆成两个机构**：无显式 alias 时按域名键并标 `needs_review`
   （宁可漏并不可错并）。已列在 `records/identity_review.json`。
2. **70 条分组只修了 `organization_id` 外键，未并组**：并组会改变事件级独立性口径，必须人工裁决。
3. **带标签文头 DOI 的极端误判**：`本文评论 DOI: 10.x` 写在摘要里仍会被当作自身标识
   （语料中未出现，属已知残余）。
4. **引用只建边不做语义判断**：不区分支持/反驳，评议关系仍需人工或模型复核。
5. **纯附件 PDF（无 URL 无 meta）** 仍走 TITLE/REPRINT 指纹，可能低估独立性。
6. **legacy 文章**退 `LEGACY:<pub_id>` 并标 uncertain：对 v0.5 老数据的独立性计数是保守估计。
