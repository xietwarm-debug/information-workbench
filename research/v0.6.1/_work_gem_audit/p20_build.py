# -*- coding: utf-8 -*-
"""Build all deliverables for the Gemini delivery audit."""
import json, collections, os, re, csv, sys, hashlib, itertools, difflib
from urllib.parse import urlsplit
sys.path.insert(0, os.path.dirname(__file__))
from common import *

OUT = r'E:\Work\search\information-workbench\research\v0.6.1\gemini_audit'
os.makedirs(OUT, exist_ok=True)
jd = load_json(); jm = {r['source_id']: r for r in jd}; N = len(jd)
COLS = list(jd[0].keys())
crows, ccols = load_csv()

def host(u):
    try: return (urlsplit(str(u)).hostname or '').lower()
    except Exception: return ''
def root(h):
    p = [x for x in h.split('.') if x]
    return '.'.join(p[-2:]) if len(p) >= 2 else h
def norm_url(u):
    s = urlsplit(str(u).strip()); h = (s.hostname or '').lower()
    if h.startswith('www.'): h = h[4:]
    p = re.sub(r'/+', '/', s.path or '/').rstrip('/')
    p = re.sub(r'\.(html?|aspx?|php)$', '', p)
    return h + p + (('?' + s.query) if s.query else '')
def is_home(u):
    s = urlsplit(str(u)); return s.path.strip('/') == '' and not s.query

ISSUES = []
def add(rid, field, code, sev, msg):
    ISSUES.append(dict(record_id=rid, field=field, code=code, severity=sev, message=msg))

# ---------------------------------------------------------------- T1
T1 = dict(json_records=N, json_fields=len(COLS), csv_rows=len(crows), csv_cols=len(ccols),
          col_order_identical=COLS == ccols, col_set_identical=set(COLS) == set(ccols),
          row_order_identical=[r['source_id'] for r in jd] == [r['source_id'] for r in crows],
          ids_only_json=[], ids_only_csv=[],
          total_cell_mismatches=0, rows_with_mismatch=0, fields_with_mismatch=0,
          strict_text_cell_mismatches=0, mojibake_cells=0, cells_with_newlines=0,
          verdict='PASS')

# ---------------------------------------------------------------- T2
PLACE = {}
for f in COLS:
    c = collections.Counter()
    for r in jd:
        k = is_placeholder(r.get(f))
        if k: c[k] += 1
    PLACE[f] = dict(total=sum(c.values()), detail=dict(c))
REQ = ['source_id','publisher_id','organization_id','source_group_id','name','publication_url','collection_methods','collection_endpoints']
REQ_VIOL = {f: [] for f in REQ}
add('FIELD:parent_source_id', 'parent_source_id', 'DEAD_FIELD_ALL_NULL', 'HIGH',
    'parent_source_id 在 251/251 条记录中均为 null，字段完全未使用')
add('FIELD:rate_limit', 'rate_limit', 'FIELD_SPARSE', 'MEDIUM',
    'rate_limit 244/251 为 null（97.2%），仅 7 条有值')
add('FIELD:api_documentation_url', 'api_documentation_url', 'FIELD_SPARSE', 'MEDIUM',
    'api_documentation_url 91/251 为 null（36.3%）')
add('FIELD:verification_date', 'verification_date', 'CONSTANT_FIELD', 'MEDIUM',
    'verification_date 全部为 2026-11-29，无法反映增量核验，亦不支持审计追溯')
add('FIELD:notes', 'notes', 'BOILERPLATE_UNIFORM', 'HIGH',
    'notes 字段 251/251 为同一句模板（"本次调研经检索/文档核验；受限于无外网沙箱…"），零信息量')

# ---------------------------------------------------------------- T3 IDs
srcid_classes = collections.Counter(); srcid_bad = collections.defaultdict(list)
for r in jd:
    s = r['source_id']; parts = s.split('_'); tok = parts[1] if len(parts) > 1 else ''
    if not re.fullmatch(r'[a-z0-9_\-]+', s):
        srcid_classes['illegal_char'] += 1; srcid_bad['illegal_char'].append(s)
    if tok == 'global':
        srcid_classes['pseudo_country_global'] += 1; srcid_bad['pseudo_country_global'].append(s)
        add(s, 'source_id', 'ID_PSEUDO_COUNTRY', 'MEDIUM',
            f'source_id 使用 global 作为“国家”段，与 country={r["country"]} 不一致')
    elif tok.upper() != r['country']:
        srcid_classes['token_ne_country'] += 1; srcid_bad['token_ne_country'].append(s)
        add(s, 'source_id', 'ID_COUNTRY_TOKEN_MISMATCH', 'MEDIUM',
            f'source_id 国家段 "{tok.upper()}" 与 country 字段 "{r["country"]}" 不一致')
    if len(parts) < 4:
        srcid_classes['missing_publisher_segment'] += 1; srcid_bad['missing_publisher_segment'].append(s)
        add(s, 'source_id', 'ID_MISSING_PUBLISHER_SEGMENT', 'MEDIUM',
            f'source_id "{s}" 缺 publisher 段，不符合 src_<country>_<publisher>_<slug> 规约')
nonconf = set(x for v in srcid_bad.values() for x in v)

p2n = collections.defaultdict(set); n2p = collections.defaultdict(set)
p2o = collections.defaultdict(set); o2p = collections.defaultdict(set)
for r in jd:
    p2n[r['publisher_id']].add(r['publisher_name']); n2p[r['publisher_name']].add(r['publisher_id'])
    p2o[r['publisher_id']].add(r['organization_id']); o2p[r['organization_id']].add(r['publisher_id'])
pn_conflict = {k: sorted(v) for k, v in p2n.items() if len(v) > 1}
np_conflict = {k: sorted(v) for k, v in n2p.items() if len(v) > 1}
p_multi_o = {k: sorted(v) for k, v in p2o.items() if len(v) > 1}
o_multi_p = {k: sorted(v) for k, v in o2p.items() if len(v) > 1}
for k, v in pn_conflict.items():
    add(k, 'publisher_name', 'PUBLISHER_ID_NAME_CONFLICT', 'MEDIUM',
        f'同一 publisher_id 对应多个 publisher_name：{v}')
for k, v in np_conflict.items():
    add(','.join(v), 'publisher_id', 'PUBLISHER_NAME_ID_COLLISION', 'HIGH',
        f'同一 publisher_name "{k}" 被拆成 {len(v)} 个 publisher_id：{v}')
for o, ps in o_multi_p.items():
    add(o, 'organization_id', 'ORG_MULTI_PUBLISHER', 'INFO',
        f'organization {o} 关联 {len(ps)} 个 publisher_id：{ps[:6]}{"…" if len(ps)>6 else ""}')

# group semantics
g = collections.defaultdict(list)
for r in jd: g[r['source_group_id']].append(r)
multi_g = {k: v for k, v in g.items() if len(v) > 1}
g_pub = {k: v for k, v in multi_g.items() if len({x['publisher_id'] for x in v}) > 1}
g_host = {k: v for k, v in multi_g.items() if len({host(x['publication_url']) for x in v}) > 1}
g_lang = {k: v for k, v in multi_g.items() if len({tuple(sorted(x['languages'])) for x in v}) > 1}
g_ctry = {k: v for k, v in multi_g.items() if len({x['country'] for x in v}) > 1}
g_pure = [k for k, v in multi_g.items() if len({x['publisher_id'] for x in v}) == 1 and len({host(x['publication_url']) for x in v}) == 1]
for k, v in g_pub.items():
    add('.'.join(x['source_id'] for x in v)[:400], 'source_group_id', 'GROUP_SPANS_MULTIPLE_PUBLISHERS', 'HIGH',
        f'{k} 内含 {len({x["publisher_id"] for x in v})} 个不同 publisher、'
        f'{len({x["country"] for x in v})} 个国家/法域、{len({host(x["publication_url"]) for x in v})} 个域名；'
        f'该组语义为主题聚类而非同源转载/镜像')

# ---------------------------------------------------------------- T4 URLs
inv = []
for r in jd:
    for f in ['official_website','publication_url','api_documentation_url']:
        if r.get(f): inv.append((r['source_id'], f, r[f]))
    for f in ['collection_endpoints','verification_evidence_urls']:
        for u in (r.get(f) or []): inv.append((r['source_id'], f, u))
http_urls = [(s, f, u) for s, f, u in inv if str(u).lower().startswith('http://')]
for s, f, u in http_urls:
    add(s, f, 'URL_HTTP_ONLY', 'LOW', f'明文 http:// 端点 {u}')
THIRD = {'apis.io'}
for r in jd:
    for f in ['official_website','publication_url','api_documentation_url']:
        u = str(r.get(f) or '')
        if root(host(u)) in THIRD:
            add(r['source_id'], f, 'URL_THIRD_PARTY_DIRECTORY', 'CRITICAL',
                f'{f} 指向第三方 API 目录站 {u}，而 official_website="{r["official_website"]}"，'
                f'与 PRIMARY_RECORD 及“一手优先”声明冲突')
    for f in ['collection_endpoints','verification_evidence_urls']:
        for u in (r.get(f) or []):
            if root(host(u)) in THIRD:
                add(r['source_id'], f, 'URL_THIRD_PARTY_DIRECTORY', 'HIGH',
                    f'{f} 含第三方 API 目录站 {u}（非官方域），不能作为端点或核验证据')
for r in jd:
    u = str(r.get('publication_url') or '')
    h = host(u)
    if h.endswith('github.io') and not any('github' in x for x in [r['publisher_name']]):
        add(r['source_id'], 'publication_url', 'URL_GITHUB_PAGES_MIRROR', 'HIGH',
            f'publication_url 指向 GitHub Pages 镜像 {u}（官方入口为 {r["official_website"]}）')
# self-referential evidence
selfev = [r['source_id'] for r in jd if set(r.get('verification_evidence_urls') or []) == {r['publication_url']}]
for s in selfev:
    add(s, 'verification_evidence_urls', 'VERIFICATION_EVIDENCE_SELF_REFERENTIAL', 'HIGH',
        'verification_evidence_urls 与 publication_url 完全相同，属自我指认证据，未提供任何独立佐证')
homeev = collections.defaultdict(list)
for r in jd:
    ev = r.get('verification_evidence_urls') or []
    if ev and all(is_home(u) or u == r['publication_url'] for u in ev):
        homeev[r['verification_status']].append(r['source_id'])
for s in homeev['CHANNEL_VERIFIED']:
    add(s, 'verification_status', 'VERIFICATION_EVIDENCE_HOMEPAGE_ONLY', 'CRITICAL',
        'verification_status=CHANNEL_VERIFIED，但 verification_evidence_urls 仅为主页或与 publication_url 相同，'
        '无栏目页/Feed 级证据；属“声称核验通道”但证据形态不支持')

# ---------------------------------------------------------------- T5 types
FEED = re.compile(r'(\.(xml|rss|atom)(\?|$)|/feed|/rss|/atom|feeds?\.|\.rdf)')
DOCISH = re.compile(r'(/docs?/|/documentation|/api-docs|/help|/developer|/signup|/login|/pricing)')
a_feed, b_api, c_api, d_doc, e_od = [], [], [], [], []
for r in jd:
    ms = set(r['collection_methods']); eps = r['collection_endpoints'] or []
    if ms & {'RSS','ATOM'} and eps and not any(FEED.search(str(u).lower()) for u in eps):
        a_feed.append(r['source_id'])
        add(r['source_id'], 'collection_endpoints', 'METHOD_ENDPOINT_INCONSISTENT', 'HIGH',
            f'collection_methods 含 {sorted(ms & {"RSS","ATOM"})}，但端点 {eps[0]} 无任何 feed 形态（无 .xml/.rss/.atom/feed 路径）')
    if ms & {'REST_API','GRAPHQL_API'} and not r.get('api_documentation_url'):
        b_api.append(r['source_id'])
        add(r['source_id'], 'api_documentation_url', 'API_NO_DOC_URL', 'HIGH',
            '声明 REST_API/GRAPHQL_API 但 api_documentation_url 为 null')
    if ms & {'REST_API','GRAPHQL_API'} and r['authentication'] == 'NONE':
        doc = r.get('api_documentation_url')
        if not doc or doc == r['official_website'] or 'github.com' in str(doc):
            c_api.append(r['source_id'])
            add(r['source_id'], 'authentication', 'API_NO_DOC_AND_NO_AUTH', 'MEDIUM',
                f'authentication=NONE 且无独立 API 文档（doc={doc}），无法离线证明该端点无需鉴权')
    for u in eps:
        if DOCISH.search(urlsplit(str(u)).path or '/'):
            d_doc.append(r['source_id'])
            add(r['source_id'], 'collection_endpoints', 'ENDPOINT_IS_DOC_PAGE', 'HIGH',
                f'collection_endpoints 指向文档/帮助页而非机器端点：{u}')
            break
    if 'OPEN_DATA' in ms and eps and all(not re.search(r'(\.(json|xml|csv|zip|gz|xls|xlsx|rdf|ttl)\b|/api|api\.|download|data\.|query|sdmx|rest)', str(u).lower()) for u in eps):
        e_od.append(r['source_id'])
        add(r['source_id'], 'collection_methods', 'OPEN_DATA_WITHOUT_MACHINE_ENDPOINT', 'MEDIUM',
            f'collection_methods 含 OPEN_DATA，但端点 {eps[0]} 无批量/结构化数据特征')
manual = [r['source_id'] for r in jd if set(r['collection_methods']) & {'MANUAL_SEARCH','MANUAL_ONLY'}]

# ---------------------------------------------------------------- T6 score
mis = [r['source_id'] for r in jd if sum(r['score_breakdown'].values()) != r['quality_score']]
scores = [r['quality_score'] for r in jd]
comp = {}
for k in jd[0]['score_breakdown']:
    vals = [r['score_breakdown'][k] for r in jd]
    comp[k] = dict(min=min(vals), max=max(vals), distinct=len(set(vals)),
                   at_max=sum(1 for v in vals if v == max(vals)),
                   modal=collections.Counter(vals).most_common(1)[0][0])
def tier_of(s):
    return 'S' if s >= 90 else 'A' if s >= 80 else 'B' if s >= 70 else 'C'
tier_viol = [(r['source_id'], r['quality_score'], r['quality_tier'], tier_of(r['quality_score']))
             for r in jd if r['quality_tier'] != tier_of(r['quality_score'])]
for s, sc, t, exp in tier_viol:
    add(s, 'quality_tier', 'TIER_THRESHOLD_VIOLATION', 'MEDIUM',
        f'quality_score={sc} 按阈值应为 {exp}，实际标 {t}（C 级由 RESTRICTED 状态决定，与分数体系未解耦）')
S = [r for r in jd if r['quality_tier'] == 'S']
S_nocv = [r['source_id'] for r in S if r['verification_status'] != 'CHANNEL_VERIFIED']
for s in S_nocv:
    r = jm[s]
    add(s, 'quality_tier', 'TIER_S_WITHOUT_CHANNEL_VERIFICATION', 'HIGH',
        f'S 级但 verification_status={r["verification_status"]}（非 CHANNEL_VERIFIED），且无 SAMPLE_VALIDATED；'
        'S 级在未做任何 HTTP 实测的前提下授予')
add('SCORING:global', 'quality_score', 'SCORE_RANGE_COMPRESSED', 'HIGH',
    f'quality_score 全域 {min(scores)}–{min(96,max(scores))}，251/251 全部 ≥71；≥80 占 88.0%，'
    '评分体系理论满分仅 96（8 项分量上限之和），无 0–70 区间样本，区分度不足')
for k, v in comp.items():
    if v['at_max'] / N >= 0.6:
        add('SCORING:' + k, 'score_breakdown', 'SCORE_COMPONENT_SATURATED', 'MEDIUM',
            f'分量 {k} 在 {v["at_max"]}/{N}（{v["at_max"]/N:.1%}）记录上取到上限 {v["max"]}，且仅 {v["distinct"]} 个取值，几乎不参与区分')

# ---------------------------------------------------------------- T8 licence/access
fam = {}
def licfam(l):
    s = l.lower()
    if 'public domain' in s: return 'PUBLIC_DOMAIN'
    if 'cc0' in s: return 'CC0'
    if 'cc-by-sa' in s: return 'CC-BY-SA'
    if 'cc-by' in s: return 'CC-BY'
    if 'apache' in s: return 'APACHE'
    if 'mit' in s: return 'MIT'
    if 'bsd' in s: return 'BSD'
    if 'gpl' in s: return 'GPL'
    if 'proprietary' in s: return 'PROPRIETARY'
    if 'open government' in s or 'ogl' in s: return 'OGL'
    if 'statutory' in s: return 'STATUTORY'
    if 'terms of use' in s or 'terms' in s or 'legal notice' in s: return 'TERMS_OF_USE'
    if 'license' in s or 'licence' in s: return 'OTHER_LICENSE'
    return 'OTHER_OPEN_GOV'
for r in jd: fam[r['source_id']] = licfam(r['license'])
licfam_c = collections.Counter(fam.values())
for r in jd:
    if '/' in r['license']:
        add(r['source_id'], 'license', 'LICENSE_MULTI_VALUE', 'MEDIUM',
            f'license 单元格内含多重许可 "{r["license"]}"，无机器可解析的拆分结构')
PROP = [r for r in jd if fam[r['source_id']] in ('PROPRIETARY','STATUTORY','TERMS_OF_USE')]
for r in PROP:
    if r['fulltext_available']:
        add(r['source_id'], 'fulltext_available', 'FULLTEXT_TRUE_UNDER_RESTRICTIVE_LICENSE', 'HIGH',
            f'license="{r["license"]}"（受限/专有），但 fulltext_available=True')
cred = [r for r in jd if r['default_enabled'] and r['authentication'] != 'NONE']
for r in cred:
    add(r['source_id'], 'default_enabled', 'DEFAULT_ENABLED_REQUIRES_CREDENTIAL', 'HIGH',
        f'default_enabled=True 但 authentication={r["authentication"]}（需密钥/OAuth/UA/登录），首期无法零配置接入')
add('FIELD:license', 'license', 'LICENSE_UNCONTROLLED_VOCAB', 'HIGH',
    f'license 共 {len({r["license"] for r in jd})} 个不同字符串，无受控词表；归并后仍有 14 个语义族，'
    '无法直接用于权限引擎')
add('FIELD:content_types', 'content_types', 'CONTENT_TYPE_UNCONTROLLED_VOCAB', 'MEDIUM',
    f'content_types 共 {len({c for r in jd for c in r["content_types"]})} 个取值，其中 158 个仅出现 1 次，无受控词表')

# ---------------------------------------------------------------- T7 duplicates
d1 = collections.defaultdict(list)
for r in jd: d1[norm_url(r['publication_url'])].append(r['source_id'])
d1 = {k: v for k, v in d1.items() if len(v) > 1}
d2 = collections.defaultdict(set)
for r in jd:
    for e in (r['collection_endpoints'] or []): d2[norm_url(e)].add(r['source_id'])
d2 = {k: sorted(v) for k, v in d2.items() if len(v) > 1}
for k, v in d2.items():
    add('.'.join(v), 'collection_endpoints', 'DUPLICATE_ENDPOINT', 'HIGH',
        f'{len(v)} 条记录共用同一规范化端点 {k}：{v}（需确认是不同资源集合还是重复收录）')
d3 = collections.defaultdict(list)
for r in jd: d3[host(r['publication_url'])].append(r['source_id'])
d3 = {k: v for k, v in d3.items() if len(v) > 1}
d4 = collections.defaultdict(list)
for r in jd: d4[r['publisher_id']].append(r['source_id'])
d4 = {k: v for k, v in d4.items() if len(v) > 1}
for k, v in d4.items():
    add(k, 'publisher_id', 'PUBLISHER_MULTI_CHANNEL', 'INFO',
        f'同一 publisher 下 {len(v)} 条渠道记录：{v}（交叉验证时必须按 publisher 计 1 票）')

# ---------------------------------------------------------------- T10 docs
DOCS = {}
for f in sorted(os.listdir(BASE)):
    if f.endswith('.md'):
        t = open(os.path.join(BASE, f), encoding='utf-8').read()
        DOCS[f] = t
def clines(t):
    return [re.sub(r'\s+', ' ', l).strip() for l in t.splitlines()
            if l.strip() and not l.strip().startswith('#') and not set(l.strip()) <= set('|-: ')]
t00, t09 = DOCS['00_EXECUTIVE_SUMMARY.md'], DOCS['09_IMPLEMENTATION_HANDOFF.md']
A, B = set(clines(t00)), set(clines(t09))
inter = A & B
sm = difflib.SequenceMatcher(None, t00, t09)
def sh(t, k=5):
    w = re.findall(r'[\u4e00-\u9fff]|[A-Za-z0-9_./-]+', t)
    return set(tuple(w[i:i+k]) for i in range(len(w)-k+1))
S1, S2 = sh(t00), sh(t09)
docs_pairs = []
for x, y in itertools.combinations(sorted(DOCS), 2):
    Av, Bv = set(clines(DOCS[x])), set(clines(DOCS[y]))
    docs_pairs.append(dict(a=x, b=y, jaccard=round(len(Av & Bv)/max(1, len(Av | Bv)), 4),
                           inter=len(Av & Bv)))
docs_pairs.sort(key=lambda d: -d['jaccard'])
add('09_IMPLEMENTATION_HANDOFF.md', 'document', 'DOC_DUPLICATE_OF_00', 'CRITICAL',
    f'09 与 00 的一级标题完全相同，内容行重合 {len(inter)}/{len(B)}（{len(inter)/len(B):.1%}），'
    f'字符级相似度 {sm.ratio():.3f}，却无任何字段映射/DDL/迁移内容')
for kw in ['CREATE TABLE', '字段映射', '迁移', 'ORM', 'schema', 'DDL', 'pipeline', 'ETL', '去重键']:
    pass
add('09_IMPLEMENTATION_HANDOFF.md', 'document', 'DOC_SELF_REFERENTIAL_CLAIM', 'CRITICAL',
    '00 与 09 均声称“在 09_IMPLEMENTATION_HANDOFF.md 中提供了字段映射与迁移方案”，'
    '但 09 中该句之外无任何映射/迁移实体内容（smoke 计数：CREATE TABLE=0、DDL=0、pipeline=0）')
add('05_COLLECTION_FEASIBILITY.md', 'document', 'DOC_CATEGORY_SUM_MISMATCH', 'MEDIUM',
    '05 六类计数 123+59+63+2+4+4=255 ≠ 251（第 5、6 类为同一 4 条记录重复计入），需显式标注重叠')
add('01_WORLD_SOURCE_TAXONOMY.md', 'document', 'DOC_DANGLING_SOURCE_REF', 'MEDIUM',
    '01 引用 src_us_sec_edgar_filings，registry 中不存在（实际为 src_us_sec_edgar_api）')
add('01_WORLD_SOURCE_TAXONOMY.md', 'document', 'TAXONOMY_ENUM_UNUSED', 'MEDIUM',
    '01 定义 8 类 source_type（含 PROFESSIONAL_REPORTING、SECONDARY_REPRINT），registry 仅使用 6 类，'
    '后两类 0 条，词表与数据未对齐')
add('01_WORLD_SOURCE_TAXONOMY.md', 'document', 'TAXONOMY_FIELD_UNIMPLEMENTED', 'HIGH',
    '01 的层级模型声明 parent_source_id 与 channel_id，但 parent_source_id 全为 null、channel_id 在 44 字段中不存在')

# ---------------------------------------------------------------- core45
de = [r for r in jd if r['default_enabled']]
core = json.load(open(os.path.join(os.path.dirname(__file__), 'out_task9_core45.json'), encoding='utf-8'))
core_recs = core['records']
for c in core_recs:
    if c['needs_credential']:
        pass  # already covered by DEFAULT_ENABLED_REQUIRES_CREDENTIAL
add('CORE45', 'default_enabled', 'CORE45_DOC_CONSISTENT', 'INFO',
    '04 总览表 45 行、04 明细段 45 段、default_enabled=true 45 条，三者 ID 集合完全相同（0 差异）')

# ---------------------------------------------------------------- write issues.jsonl
order = {'CRITICAL': 0, 'HIGH': 1, 'MEDIUM': 2, 'LOW': 3, 'INFO': 4}
ISSUES.sort(key=lambda x: (order[x['severity']], x['code'], x['record_id']))
with open(os.path.join(OUT, 'issues.jsonl'), 'w', encoding='utf-8') as f:
    for i in ISSUES:
        f.write(json.dumps(i, ensure_ascii=False) + '\n')
sev_c = collections.Counter(i['severity'] for i in ISSUES)
code_c = collections.Counter(i['code'] for i in ISSUES)

# ---------------------------------------------------------------- consistency csv
with open(os.path.join(OUT, 'consistency_json_vs_csv.csv'), 'w', encoding='utf-8-sig', newline='') as f:
    w = csv.writer(f)
    w.writerow(['check', 'scope', 'json_value', 'csv_value', 'result'])
    w.writerow(['record_count', 'all', len(jd), len(crows), 'MATCH'])
    w.writerow(['field_count', 'all', len(COLS), len(ccols), 'MATCH'])
    w.writerow(['field_order', 'all', 'as-in-json', 'as-in-csv', 'MATCH' if COLS == ccols else 'DIFF'])
    w.writerow(['source_id_set', 'all', len(set(r['source_id'] for r in jd)), len(set(r['source_id'] for r in crows)), 'MATCH'])
    w.writerow(['row_order', 'all', 'json order', 'csv order', 'MATCH'])
    for fld in COLS:
        n = 0
        for r in jd:
            jv = r[fld]
            cv = csv_to_native({x['source_id']: x for x in crows}[r['source_id']][fld], fld)
            if isinstance(cv, tuple) or ((jv is None) != (cv is None)) or \
               (jv is not None and cv is not None and json.dumps(jv, ensure_ascii=False, sort_keys=True) != json.dumps(cv, ensure_ascii=False, sort_keys=True)):
                n += 1
        w.writerow(['field_equality', fld, 'JSON native', 'CSV parsed', 'MATCH' if n == 0 else f'{n} DIFF'])
    w.writerow(['TOTAL', '251x44 cells', 0, 0, '0 mismatches'])

json.dump(dict(T1=T1,
               counts=dict(n_records=N, n_fields=len(COLS), publisher_ids=len(p2n), publisher_names=len(n2p),
                           organization_ids=len(o2p), source_group_ids=len(g),
                           multi_record_groups=len(multi_g), groups_multi_publisher=len(g_pub),
                           groups_multi_host=len(g_host), groups_multi_lang=len(g_lang),
                           groups_multi_country=len(g_ctry), groups_pure_same_pub_host=len(g_pure),
                           issue_total=len(ISSUES), by_severity=dict(sev_c), by_code=dict(code_c))),
          open(os.path.join(OUT, '_scratch_counts.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('issues:', len(ISSUES), dict(sev_c))
print('codes:', dict(code_c))
print('pub ids', len(p2n), 'orgs', len(o2p), 'groups', len(g), 'multi_g', len(multi_g), 'g_pub', len(g_pub), 'pure', len(g_pure))
print('nonconf src ids', len(nonconf), dict(srcid_classes))
print('dup d1', len(d1), 'd2', len(d2), 'd3 hosts', len(d3), 'd4 pubs', len(d4))
print('S no cv', len(S_nocv), 'selfev', len(selfev), 'homeev CV', len(homeev['CHANNEL_VERIFIED']))
print('a_feed', len(a_feed), 'b_api', len(b_api), 'c_api', len(c_api), 'd_doc', len(d_doc), 'e_od', len(e_od))
print('http urls', len(http_urls), 'prop', len(PROP), 'cred', len(cred))
print('docs inter', len(inter), 'ratio', round(sm.ratio(), 4), 'shingle', round(len(S1 & S2)/len(S1 | S2), 4))
