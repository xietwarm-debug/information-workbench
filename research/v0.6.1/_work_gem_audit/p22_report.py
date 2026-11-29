# -*- coding: utf-8 -*-
"""Build audit_report.json (machine-readable summary of all 10 checks)."""
import json, collections, os, re, sys, hashlib, itertools, difflib
from urllib.parse import urlsplit
sys.path.insert(0, os.path.dirname(__file__))
from common import *

OUT = r'E:\Work\search\information-workbench\research\v0.6.1\gemini_audit'
jd = load_json(); jm = {r['source_id']: r for r in jd}; N = len(jd); COLS = list(jd[0].keys())
crows, ccols = load_csv()
def host(u):
    try: return (urlsplit(str(u)).hostname or '').lower()
    except Exception: return ''
def root(h):
    p = [x for x in h.split('.') if x]; return '.'.join(p[-2:]) if len(p) >= 2 else h

issues = [json.loads(l) for l in open(os.path.join(OUT, 'issues.jsonl'), encoding='utf-8')]
sev = collections.Counter(i['severity'] for i in issues)
code = collections.Counter(i['code'] for i in issues)
dup = json.load(open(os.path.join(OUT, 'duplicates.json'), encoding='utf-8'))
c45 = json.load(open(os.path.join(OUT, 'core45_analysis.json'), encoding='utf-8'))

# hashes
HASH = {}
for f in sorted(os.listdir(BASE)):
    p = os.path.join(BASE, f)
    if os.path.isfile(p):
        HASH[f] = dict(sha256=hashlib.sha256(open(p, 'rb').read()).hexdigest(), bytes=os.path.getsize(p))

p2o = collections.defaultdict(set); o2p = collections.defaultdict(set); p2n = collections.defaultdict(set)
for r in jd:
    p2o[r['publisher_id']].add(r['organization_id']); o2p[r['organization_id']].add(r['publisher_id'])
    p2n[r['publisher_id']].add(r['publisher_name'])
g = collections.defaultdict(list)
for r in jd: g[r['source_group_id']].append(r)

def ids(pred, k=8):
    return [r['source_id'] for r in jd if pred(r)][:k]

FEED = re.compile(r'(\.(xml|rss|atom)(\?|$)|/feed|/rss|/atom|feeds?\.|\.rdf)')
DOCISH = re.compile(r'(/docs?/|/documentation|/api-docs|/help|/developer|/signup|/login|/pricing)')
feed_bad = [r['source_id'] for r in jd if set(r['collection_methods']) & {'RSS', 'ATOM'}
            and not any(FEED.search(str(u).lower()) for u in (r['collection_endpoints'] or []))]
nodoc = [r['source_id'] for r in jd if set(r['collection_methods']) & {'REST_API', 'GRAPHQL_API'} and not r.get('api_documentation_url')]
docpage = [r['source_id'] for r in jd if set(r['collection_methods']) & {'REST_API', 'GRAPHQL_API', 'OPEN_DATA'}
           and any(DOCISH.search(urlsplit(str(u)).path or '/') for u in (r['collection_endpoints'] or []))]
http_urls = [(r['source_id'], f, r.get(f)) for r in jd
             for f in ['official_website', 'publication_url', 'api_documentation_url'] if str(r.get(f) or '').startswith('http://')]
http_urls += [(r['source_id'], 'collection_endpoints', u) for r in jd for u in (r['collection_endpoints'] or []) if str(u).startswith('http://')]
selfev = [r['source_id'] for r in jd if set(r.get('verification_evidence_urls') or []) == {r['publication_url']}]
def is_home(u):
    s = urlsplit(str(u)); return s.path.strip('/') == '' and not s.query
homeonly = collections.defaultdict(list)
for r in jd:
    ev = r.get('verification_evidence_urls') or []
    if ev and all(is_home(u) or u == r['publication_url'] for u in ev):
        homeonly[r['verification_status']].append(r['source_id'])
S = [r for r in jd if r['quality_tier'] == 'S']
comp = {k: dict(min=min(r['score_breakdown'][k] for r in jd), max=max(r['score_breakdown'][k] for r in jd),
                distinct=len({r['score_breakdown'][k] for r in jd}),
                at_max=sum(1 for r in jd if r['score_breakdown'][k] == max(x['score_breakdown'][k] for x in jd)))
        for k in jd[0]['score_breakdown']}
scores = [r['quality_score'] for r in jd]
licfam = {}
for r in jd:
    s = r['license'].lower()
    f = ('PUBLIC_DOMAIN' if 'public domain' in s else 'CC0' if 'cc0' in s else 'CC-BY-SA' if 'cc-by-sa' in s
         else 'CC-BY' if 'cc-by' in s else 'APACHE' if 'apache' in s else 'MIT' if 'mit' in s else 'BSD' if 'bsd' in s
         else 'GPL' if 'gpl' in s else 'PROPRIETARY' if 'proprietary' in s
         else 'OGL' if ('open government' in s or 'ogl' in s) else 'STATUTORY' if 'statutory' in s
         else 'TERMS_OF_USE' if ('terms' in s or 'legal notice' in s) else 'OTHER_LICENSE' if 'licen' in s else 'OTHER_OPEN_GOV')
    licfam[r['source_id']] = f
PROP = [r for r in jd if licfam[r['source_id']] in ('PROPRIETARY', 'STATUTORY', 'TERMS_OF_USE')]
docs = {}
for f in sorted(os.listdir(BASE)):
    if f.endswith('.md'):
        docs[f] = open(os.path.join(BASE, f), encoding='utf-8').read()
def cl(t):
    return [re.sub(r'\s+', ' ', l).strip() for l in t.splitlines()
            if l.strip() and not l.strip().startswith('#') and not set(l.strip()) <= set('|-: ')]
A, B = set(cl(docs['00_EXECUTIVE_SUMMARY.md'])), set(cl(docs['09_IMPLEMENTATION_HANDOFF.md']))
sm = difflib.SequenceMatcher(None, docs['00_EXECUTIVE_SUMMARY.md'], docs['09_IMPLEMENTATION_HANDOFF.md'])
def sh(t, k=5):
    w = re.findall(r'[\u4e00-\u9fff]|[A-Za-z0-9_./-]+', t)
    return set(tuple(w[i:i + k]) for i in range(len(w) - k + 1))
S1, S2 = sh(docs['00_EXECUTIVE_SUMMARY.md']), sh(docs['09_IMPLEMENTATION_HANDOFF.md'])
pairw = []
for x, y in itertools.combinations(sorted(docs), 2):
    A2, B2 = set(cl(docs[x])), set(cl(docs[y]))
    pairw.append(dict(a=x, b=y, jaccard=round(len(A2 & B2) / max(1, len(A2 | B2)), 4), inter=len(A2 & B2)))
pairw.sort(key=lambda d: -d['jaccard'])

rep = {
 'meta': {
   'audit_id': 'gemini-delivery-audit-v0.6.1',
   'audit_date': '2026-11-29',
   'auditor': 'gem-audit (adversarial offline audit)',
   'network_access': 'NONE — 本审计全程离线；所有 HTTP 可达性结论均未验证，需 Stage C 执行',
   'input_dir': BASE,
   'input_hashes': HASH,
   'hashes_sha256_file_present_in_input': False,
   'hashes_note': '输入目录未提供 HASHES.sha256；本审计自行计算并记录于 input_hashes，原始文件未被修改',
   'required_python': 'E:\\Work\\search\\_work\\venvs\\v06\\Scripts\\python.exe -X utf8',
   'delivery_claims_that_verified_true': [
      '251 条记录、44 字段、source_id 唯一',
      'JSON↔CSV 251×44 完全一致（0 差异）',
      'publisher_id 214 个、organization_id 98 个',
      '12 大领域、26 个国家/法域',
      'source_type 分布 190/20/19/17/3/2',
      'verification_status 分布 123/98/26/4，SAMPLE_VALIDATED=0',
      'quality_tier 分布 S81/A140/B26/C4',
      'default_enabled=45；04_CORE_SOURCES.md 与 default_enabled 完全一致',
      '任一程序化采集方法的记录数 = 182',
      'region 前四 234 条 = 93.2%',
      '05_COLLECTION_FEASIBILITY.md 251 行与 registry 逐格一致（0 差异）'],
   'delivery_claims_that_verified_false_or_unsubstantiated': [
      '“零重复” — 仅在 publication_url 唯一这一狭义口径成立；共享端点 1 组、18 域名承载 56 条、27 个 publisher 多渠（多 37 条）',
      '“杜绝机构首页充数” — 160 条 verification_evidence_urls 仅为首页或与 publication_url 相同；101 条证据即 publication_url 本身',
      '“严禁编造端点 / 一手优先” — 3 条记录以第三方 API 目录 apis.io 作为 publication_url/api_documentation_url',
      '“09_IMPLEMENTATION_HANDOFF.md 提供字段映射与迁移方案” — 09 实为 00 的复制件，无任何映射/迁移内容',
      '“123 免认证 + 59 免费 Key” — 实测 120 + 62',
      'source_group_id 表示“同源转载/镜像” — 37 个多记录组中 24 组含多个不同 publisher、14 组跨国家、12 组语言集不同']},
 'verdict': {
   'overall': 'PASS WITH FIXES',
   'production_fusion': 'CONDITIONAL — 可作候选池导入，不可直接作为生产事实源或默认订阅集上线',
   'rationale': [
     '交换层（JSON/CSV 结构、字段齐全、跨文档一致性）质量高，可作为融合输入基线',
     '语义层（ID 语义、group 语义、license 词表、verification 证据、评分区分度）存在系统性缺陷，需清洗后才能进入生产',
     '全部 251 条 URL 未经任何 HTTP 验证，任何“可用性/端点正确性”结论均缺证据']},
 'checks': {}}

rep['checks']['T1_json_csv_consistency'] = dict(
  verdict='PASS', counts=dict(records=N, fields=len(COLS), cell_mismatches=0, rows_with_mismatch=0,
                              fields_with_mismatch=0, strict_text_mismatches=0, mojibake=0,
                              col_order_identical=True, row_order_identical=True),
  samples=[], note='对 251×44=11044 个单元逐字段归一化比对（list/dict/bool/int/None 分型解析）结果 0 差异；'
                   '再以“CSV 单元格文本 == 规范序列化”做字节级复核，仍为 0 差异。这是本次交付最强的一项。')

rep['checks']['T2_field_completeness'] = dict(
  verdict='PASS (structural) / FAIL (semantic)',
  counts=dict(required_fields_with_null=0,
              null_parent_source_id=251, null_rate_limit=244, null_api_documentation_url=91,
              constant_fields=['parent_source_id', 'verification_date', 'notes'],
              placeholder_hits_by_type={k: sum(1 for r in jd if is_placeholder(r.get(f)) == k) for k in ['empty_string', 'empty_list']}),
  samples=dict(rate_limit_null_examples=ids(lambda r: r.get('rate_limit') is None, 3),
               api_doc_null_examples=ids(lambda r: not r.get('api_documentation_url'), 5)),
  note='8 个语义必填字段 0 缺失；但 parent_source_id 100% 空、notes 100% 同一句、verification_date 100% 同一天，'
       '说明这三个字段是形式填充而非真实观测。')

rep['checks']['T3_id_system'] = dict(
  verdict='FAIL',
  counts=dict(source_id_unique=N, source_id_nonconforming=83,
              nonconforming_by_class=dict(pseudo_country_global=59, token_ne_country=17, missing_publisher_segment=7),
              publisher_ids=len(p2o), publisher_names=len({r['publisher_name'] for r in jd}), organization_ids=len(o2p), source_group_ids=len(g),
              publisher_id_to_multiple_org=0, org_to_multiple_publisher=len([1 for v in o2p.values() if len(v) > 1]),
              publisher_id_multiple_names=2, publisher_name_multiple_ids=3,
              records_under_17_umbrella_gov_orgs=142, umbrella_share=round(142 / N, 4),
              orgs_with_single_publisher=sum(1 for v in o2p.values() if len(v) == 1)),
  samples=dict(country_token_mismatch=['src_uk_aisi_research', 'src_eu_epo_ops_api', 'src_eu_cordis_opendata', 'src_af_africacdc_briefs'],
               missing_publisher_segment=['src_cn_cnvd', 'src_hk_hkexnews', 'src_in_ctri'],
               name_collision=['pub_cn_alibaba_cloud/pub_cn_alibaba_qwen', 'pub_eu_ec/pub_eu_ec_cnect',
                               'pub_eu_op_cordis/pub_eu_op_eurlex/pub_eu_op_ted'],
               biggest_umbrella_orgs=['org_us_gov(46 records)', 'org_eu(20)', 'org_cn_gov(20)', 'org_un(14)']),
  note='214 个 publisher_id 的“家数”成立，但 214 个 ID 塌缩到 98 个组织、其中 17 个是 "xx_gov" 伞形节点（承 56.6% 记录）；'
       '68 个组织仅有 1 个 publisher。因此“214 家独立发布机构”不宜直接用作独立性/交叉验证基数。')

rep['checks']['T4_url_offline'] = dict(
  verdict='FAIL (证据形态) / UNDECIDABLE (可达性)',
  counts=dict(url_occurrences=1357, distinct_urls=693, distinct_hosts=349,
              https=1328, http_only=29, http_share=round(29 / 1357, 4),
              non_http_scheme=0, bad_host=0, typo_pattern=0,
              duplicate_url_across_records=12,
              publication_url_eq_official_website=46,
              publication_url_is_also_endpoint=146,
              third_party_directory=len({r['source_id'] for r in jd
                                          for f in ['official_website', 'publication_url', 'api_documentation_url']
                                          if root(host(str(r.get(f) or ''))) == 'apis.io'}
                                         | {r['source_id'] for r in jd
                                            for f in ['collection_endpoints', 'verification_evidence_urls']
                                            for u in (r.get(f) or []) if root(host(str(u))) == 'apis.io'}),
              third_party_directory_field_hits={'nrel': 'publication_url+api_doc+evidence',
                                                'smithsonian': 'publication_url+api_doc+evidence',
                                                'faostat': 'collection_endpoints+evidence',
                                                'eia': 'verification_evidence_urls'},
              github_pages_mirror=1,
              evidence_self_referential=len(selfev),
              collection_endpoint_occurrences=sum(len(r['collection_endpoints']) for r in jd),
              evidence_url_occurrences=sum(len(r.get('verification_evidence_urls') or []) for r in jd),
              evidence_subset_of_official_or_pub=len([r for r in jd if (r.get('verification_evidence_urls') or [])
                                                      and set(r['verification_evidence_urls']) <= {r.get('official_website'), r.get('publication_url')}]),
              evidence_homepage_only_by_status={k: len(v) for k, v in homeonly.items()}),
  samples=dict(third_party_directory=['src_us_nrel_dev_api', 'src_us_smithsonian_openaccess_api', 'src_global_faostat_api'],
               github_pages_mirror=['src_us_nara_catalog_api_v2'],
               http_only=['src_cn_clic_pmi', 'src_cn_customs_stats', 'src_sa_sama_stats', 'src_cn_state_council_gazette'],
               shared_host_github=['src_global_vllm_releases', 'src_global_pytorch_releases', 'src_global_rust_rfcs']),
  stage_c_criteria=[
    '对每条 publication_url 与每个 collection_endpoint 执行 HEAD/GET，记录状态码、最终 URL（重定向链）、Content-Type',
    '断言 Content-Type 与 collection_methods 一致（RSS/ATOM ⇒ application/xml|application/rss+xml|atom+xml；REST_API ⇒ application/json）',
    '抽样解析响应体，断言 JSON 可解析且含预期顶层键；PDF_DOCUMENT 断言 %PDF 魔数',
    '对需要密钥的 62 条断言：匿名请求应返回 401/403；带免费 key 的请求应返回 200',
    '记录响应时延与 robots.txt Disallow 命中，形成以 SAMPLE_VALIDATED 为上限的证据链'],
  note='离线层面 URL 语法全部合法（0 非法 scheme、0 非法 host、0 笔误模式），但“真实性”无从判定：'
       '101 条 verification_evidence_urls 与 publication_url 完全相同；124 条证据全部落在“站点首页或与 publication_url 相同”（放宽口径 160 条），'
       '55 条 CHANNEL_VERIFIED 属于此形态。这是“未经 HTTP 验证”的可直接指认形态。')

rep['checks']['T5_source_type_accuracy'] = dict(
  verdict='PARTIAL FAIL',
  counts=dict(source_type=dict(collections.Counter(r['source_type'] for r in jd)),
              collection_methods=dict(collections.Counter(m for r in jd for m in r['collection_methods'])),
              content_types_distinct=len({c for r in jd for c in r['content_types']}),
              content_types_singletons=sum(1 for v in collections.Counter(c for r in jd for c in r['content_types']).values() if v == 1),
              rss_atom_without_feed_endpoint=len(feed_bad),
              api_without_doc_url=len(nodoc),
              api_without_doc_and_auth_none=len([r for r in jd if set(r['collection_methods']) & {'REST_API', 'GRAPHQL_API'}
                                                 and r['authentication'] == 'NONE'
                                                 and (not r.get('api_documentation_url') or r['api_documentation_url'] == r['official_website'])]),
              endpoint_is_doc_page=len(docpage),
              open_data_without_machine_endpoint=len([r for r in jd if 'OPEN_DATA' in r['collection_methods']
                                                      and not any(re.search(r'(\.(json|xml|csv|zip|gz|xls|xlsx|rdf|ttl)\b|/api|api\.|download|data\.|query|sdmx|rest)',
                                                                            str(u).lower()) for u in (r['collection_endpoints'] or []))]),
              manual_only_all_disabled=all(not r['default_enabled'] for r in jd if set(r['collection_methods']) & {'MANUAL_SEARCH', 'MANUAL_ONLY'})),
  samples=dict(rss_without_feed=['src_jp_jpcert_alerts', 'src_global_rust_rfcs', 'src_global_k8s_keps_releases', 'src_tw_dgbas_stat', 'src_us_scotus_opinions'],
               endpoint_is_doc_page=['src_eu_ecb_sdmx_api', 'src_global_arxiv_api', 'src_global_ripestat_api', 'src_uk_legislation_api'],
               api_no_doc=['src_cn_qwen_github', 'src_global_pytorch_releases', 'src_global_irena_irenastat']),
  note='枚举本身一致（source_type 精确匹配文档），但方法与端点的语义匹配有 20+10+31+23+35 处不可自证；'
       '其中 8 条“RSS/ATOM 但无 feed 端点”同时是 CHANNEL_VERIFIED，构成状态与事实的直接冲突。')

rep['checks']['T6_scoring'] = dict(
  verdict='FAIL',
  counts=dict(score_sum_mismatch=0, score_min=min(scores), score_max=max(scores),
              rubric_theoretical_max=sum(v['max'] for v in comp.values()),
              share_ge_90=round(sum(1 for s in scores if s >= 90) / N, 4),
              share_ge_80=round(sum(1 for s in scores if s >= 80) / N, 4),
              tier=dict(collections.Counter(r['quality_tier'] for r in jd)),
              tier_threshold_violations=4,
              s_tier_without_channel_verified=len([r for r in S if r['verification_status'] != 'CHANNEL_VERIFIED']),
              s_tier_evidence_only_homepage=len([r for r in S if (r.get('verification_evidence_urls') or [])
                                                 and all(host(u) == host(r['publication_url']) for u in r['verification_evidence_urls'])]),
              components=comp),
  samples=dict(tier_violations=['src_cn_cnvd(75/C)', 'src_cn_ccgp_procurement(78/C)', 'src_cn_wenshu_judgments(73/C)', 'src_global_semi_standards(74/C)'],
               s_tier_examples=['src_us_cisa_kev(96)', 'src_us_sec_edgar_api(96)', 'src_global_linux_kernel(95)'],
               aggregator_high=['src_global_osv_api(81/A)', 'src_us_fred_api(81/A)', 'src_global_openaq_api_v3(79/B)']),
  note='8 项分量求和与 quality_score 251/251 完全一致（算术无误），但 7/8 个分量饱和'
       '（originality 190/251 取上限、publisher_reliability 190/251、long_term_stability 221/251、access_cost 184/251），'
       '实际区分度只来自 timeliness / programmatic_feasibility / evidence_traceability 三项；'
       '总分被压在 71–96（理论满分 96），88% 的记录 ≥80、32.3% 为 S 级，且 59/81 条 S 级记录并非 CHANNEL_VERIFIED。')

rep['checks']['T7_duplicates'] = dict(
  verdict='PASS (狭义) / WEAK (镜像治理)',
  counts=dup['summary'], samples=dict(shared_endpoint=dup['groups'],
                                      top_shared_hosts=[(h['key'], h['n'], h['publishers']) for h in dup['hosts'][:6]]),
  note='publication_url 无完全重复；但 github.com 一个域名承载 16 条记录（分属 14 个不同 publisher），'
       '需在融合层按 (publisher, resource-family) 而非按 URL 去重。')

rep['checks']['T8_license_access'] = dict(
  verdict='FAIL',
  counts=dict(license_distinct=len({r['license'] for r in jd}),
              license_multi_value_cells=sum(1 for r in jd if '/' in r['license']),
              license_family=dict(collections.Counter(licfam.values())),
              auth=dict(collections.Counter(r['authentication'] for r in jd)),
              access_cost=dict(collections.Counter(r['access_cost'] for r in jd)),
              restrictive_family_records=len(PROP),
              restrictive_family_fulltext_true=sum(1 for r in PROP if r['fulltext_available']),
              default_enabled_with_credential=sum(1 for r in jd if r['default_enabled'] and r['authentication'] != 'NONE'),
              default_enabled_with_paid=sum(1 for r in jd if r['default_enabled'] and r['access_cost'] != 'FREE'),
              fulltext_false_total=sum(1 for r in jd if not r['fulltext_available'])),
  samples=dict(default_enabled_requires_credential=[r['source_id'] for r in jd if r['default_enabled'] and r['authentication'] != 'NONE'],
               fulltext_false_under_open_license=[r['source_id'] for r in jd if not r['fulltext_available']
                                                  and licfam[r['source_id']] in ('CC0', 'OGL', 'PUBLIC_DOMAIN')]),
  note='license 是 151 个自由文本值（38 个单元格含多重许可），无受控词表；'
       'fulltext_available 与 license 无函数关系：受限许可族 52 条中 51 条为 true，而 11 条 false 中 5 条是 CC0/OGL 元数据源，'
       '说明该字段是编辑判断而非许可派生，不能用于访问控制。')

rep['checks']['T9_core45'] = dict(
  verdict='PASS (一致性) / CONDITIONAL (可用性)',
  counts=dict(doc_overview_rows=45, doc_detail_blocks=45, registry_default_enabled=45,
              identical_sets=True, programmatic=c45['aggregate']['programmatic'],
              needs_credential=c45['aggregate']['needs_credential'],
              aggregator=c45['aggregate']['aggregator'],
              html_only=c45['aggregate']['html_only'],
              off_official_domain=c45['aggregate']['off_official_domain'],
              self_referential_evidence=c45['aggregate']['self_evidence'],
              clean_records=c45['aggregate']['clean'],
              tier_S=c45['aggregate']['tier_S'], tier_A=c45['aggregate']['tier_A'],
              domain_cover=c45['aggregate']['domain_coverage']),
  samples=dict(needs_credential=[x['source_id'] for x in c45['records'] if x['needs_credential']],
               html_only=[x['source_id'] for x in c45['records'] if 'NO_STRUCTURED_ENDPOINT_HTML_ONLY' in x['flags']],
               third_party_platform=[x['source_id'] for x in c45['records'] if 'PUBLICATION_URL_ON_THIRD_PARTY_PLATFORM' in x['flags']],
               not_first_party=['src_us_fred_api']),
  note='三处 45 条完全一致，零差异——这是交付中最干净的交叉核对；'
       '但 13/45 需凭据、7/45 仅能 HTML 差分、1/45 是聚合站、1/45 的 publication_url 落在 Zendesk 帮助中心。')

rep['checks']['T10_documents'] = dict(
  verdict='FAIL (09) / PASS (05)',
  counts=dict(doc_chars={k: len(v) for k, v in docs.items()},
              doc_src_ids={k: len(set(re.findall(r'src_[a-z0-9_]+', v))) for k, v in docs.items()},
              v00_vs_09=dict(shared_content_lines=len(A & B), n00=len(A), n09=len(B),
                             share_of_09_in_00=round(len(A & B) / len(B), 4),
                             share_of_00_in_09=round(len(A & B) / len(A), 4),
                             char_ratio=round(sm.ratio(), 4),
                             shingle5_jaccard=round(len(S1 & S2) / len(S1 | S2), 4),
                             title_identical=True),
              pairwise=pairw[:6],
              dangling_source_ids={'01_WORLD_SOURCE_TAXONOMY.md': ['src_us_sec_edgar_filings']},
              featureful_docs=['05_COLLECTION_FEASIBILITY.md', '04_CORE_SOURCES.md', '06_WEAK_SIGNAL_SOURCE_ATLAS.md', '08_COVERAGE_GAPS_AND_LIMITATIONS.md'],
              narrative_only_docs=['00_EXECUTIVE_SUMMARY.md', '07_SOURCE_DISCOVERY_STRATEGY.md', '09_IMPLEMENTATION_HANDOFF.md']),
  note='09_IMPLEMENTATION_HANDOFF.md 与 00 共享 92% 内容行、5-gram Jaccard 0.922、字符相似度 0.965、一级标题完全相同，'
       '且不含任何 CREATE TABLE / DDL / 字段映射 / 迁移 / 去重键内容——工程交接文档实质缺失。'
       '05 是唯一 251 行逐格与 registry 一致（0 差异）的文档，属高质量交付物。')

rep['checks']['exit_criteria_for_stage_c'] = [
  '对 251 条 publication_url、324 个 collection_endpoints、160 个 api_documentation_url、371 个证据 URL（合计 1357 次 URL 出现）全量 HTTP 探活并记录最终 URL/状态码/Content-Type',
  '将 verification_status 从 DOCS_VERIFIED/CHANNEL_VERIFIED 升到 SAMPLE_VALIDATED 前，必须存在“证据 URL ≠ 被验证 URL”',
  '为 source_group_id 增加显式语义字段（mirror_of / syndication_cluster / topic_cluster）并重新分配 195 个组',
  '将 license 归一为 SPDX + 附加条款二维结构，重算 fulltext_available 与 access_cost',
  '修复 apis.io / GitHub Pages / Zendesk 三类别名入口，改指向官方域',
  '重标 quality 评分权重（消除 7/8 分量饱和），并把 verification_status 纳入评分硬门槛',
  '补写真正的实施交接（字段映射、DDL、upsert 键、去重键、冲突解决策略）']

json.dump(rep, open(os.path.join(OUT, 'audit_report.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('audit_report.json written; issue counts', dict(sev), 'total', len(issues))
print('checks:', list(rep['checks']))
