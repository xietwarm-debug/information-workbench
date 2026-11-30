"""Assemble reviewable audit reports from preserved independent evidence."""
import json,collections
from pathlib import Path
R=Path(__file__).resolve().parents[4];D=R/'docs/audit/v0.6.2';E=D/'evidence'
SHA='f3d34c646bf8a27228acab6445b8a117c672a6ea'
def read(p):return json.loads(Path(p).read_text(encoding='utf8'))
def save(name,data): (D/name).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
old=read(R.parent/'information-workbench-audit/docs/audit/v0.6.1/10_DEFECT_REGISTER.json')
# Status applies to the defect contract, not just a single favorable unit test.
results={
'CLAIM-01':('PARTIAL','27项数值与备份哈希一致；两提交仅manifest变化，不能以SHA差异否定。新环境完整测试549通过、3失败、6错误，不能接受原557通过作为本轮结果。','manifest_independent.json;release-snapshot.json;backend-tests.log'),
'R2-01':('PARTIAL','19个GitHub记录均已登记Atom；独立实取TensorRT Atom10条、实例化OCDS模板后2条及next游标。未逐一实取19个端点，也未验证SDMX及连续分页，不宣称候选池全部可用。','round2-independent.json'),
'R2-02':('VERIFIED','全套后端中round2测试通过；107行均严格52字段，发现方式映射保留原始值；原非法枚举不再作为规范值导入。','backend-tests.log;round2-independent.json'),
'AUD-COL-01':('VERIFIED','自造RSS content:encoded正文被保留；真实生产_prepare_body得到FULLTEXT且详情0次，短摘要正反例同时覆盖。','identity_collection_advanced.json'),
'AUD-COL-02':('VERIFIED','原3条空正文、每轮预算1反例重跑，请求序列1,1,1,0,0；完整材料不重复抓取。正文更新的证据同步另列RA-05，不能因本项通过推断全链证据正确。','identity_collection_advanced.json'),
'AUD-COL-03':('VERIFIED','18字符摘要仍发1次详情请求并获得1753字符正文；RSS自带正文保持0详情请求。UI误分级另列RA-10。','identity_collection_advanced.json'),
'DEP-01':('PARTIAL','空库可导入390来源且0启用，但标准后续迁移缺少Git未包含的identity_rekey.json；旧库同样失败。重复及回滚测试失败，标准部署不可复现。','deploy_commands.json;deploy_empty_2.log;deploy_upgrade_2.log;backend-tests.log'),
'DEP-02':('VERIFIED','本环境安装真实pypdf；完整测试中的无库/有库桩/真实库PDF矩阵通过。新失败是readability环境假设，另列RA-11。','backend-tests.log;pip-freeze.txt'),
'ID-01':('PARTIAL','运行快照的身份关系已变更，但干净导入到最终身份快照仍依赖缺失迁移数据。旧融合文件与当前库70处差异本身不再机械定罪，阻断点是重建路径失败。','identity_signal_results.json;deploy_empty_2.log;release-snapshot.json'),
'ID-02':('VERIFIED','生产/研究成对身份解析一致：同机构栏目/语言合并，平台租户/部门分开；两端相同的待复核语义问题不再误报为两端漂移。','identity_signal_results.json;research-tests.log'),
'ID-03':('PARTIAL','已真实调用统一resolver和pub_key，旧文档称仍直接按pub_id不准确。但detector通过legacy_pub_id一对多JOIN错归来源，事件独立计数2而熵0；6个身份未知legacy源仍被计6个独立来源。','identity_collection_advanced.json;identity_signal_results.json'),
'SIG-01':('VERIFIED','原历史2025材料在默认真实时钟下不产候选；近期正例产1，BACKFILL/未知日期/搜索/营销负例不产。显式as_of是受控测试时钟，不冒充生产实时时间。','identity_signal_results.json;backend-tests.log'),
'SIG-02':('VERIFIED','not abandoned降级UNVERIFIED，直接独立实验abandoned正例仍为FALSIFIES；保留逐字引文定位。','identity_signal_results.json'),
'SIG-03':('PARTIAL','99%、500万元、50% guaranteed原反例整句拒绝；添加According to our invented report或Source: hallucination即保留无依据预测。确定性清洗不足以证明真实模型安全。','identity_collection_advanced.json;identity_signal_results.json'),
'SIG-04':('VERIFIED','独立评议引用同一DOI得到不同材料键；同论文多索引、HTML/PDF、数据集镜像正例仍合并。','identity_signal_results.json'),
'AUD-SEC-01':('VERIFIED','跨源与HTTPS降HTTP清除Authorization和自定义凭据，同源保持认证；真实HttpClient+MockTransport，未向外网发送凭据。','security_raw.json'),
'AUD-SEC-02':('VERIFIED','200/404/gzip错误响应在1024字节限制下均截断存储；完整后端安全测试覆盖deadline。未将有界传输解读为恶意PDF资源隔离完成。','security_raw.json;backend-tests.log'),
'AUD-SEC-03':('VERIFIED','全局禁用同时覆盖适配器及直接render，0导航。此VERIFIED只针对禁用绕过已关闭；启用后真实浏览器安全NOT_TESTED，必须继续禁用。','security_raw.json'),
'AUD-ADM-01':('PARTIAL','无probe普通启用被拒、合格正例被允许；同请求启用并修改role/legal后仍enabled，随后被claim_due认领和execute_source执行。不是直接改库攻击。','security_raw.json'),
'AUD-SCH-01':('PARTIAL','原生采集redirect每次扣费正反例通过；probe预算2实际4请求；legacy转发daily=0仍发请求。不能以原生客户端通过替代所有执行路径。','security_raw.json'),
'AUD-SCH-02':('PARTIAL','暂停前执行及原生重定向中途暂停被挡，legacy转发首请求后暂停仍继续第二跳。','security_raw.json'),
'UI-01':('VERIFIED','当前库主域主机名污染0，菜单受控领域正常；新发现未分类1000条截断、总数语义及正文标签问题另列RA-09/10。','release-snapshot.json;ui-api-audit.json;ui-unknown.txt')}
rows=[]
for d in old['defects']:
 status,reason,ev=results[d['id']];rows.append({'id':d['id'],'severity':d['severity'],'title':d['title'],'status':status,'original_trigger':d['trigger'],'independent_result':reason,'evidence':['evidence/'+x for x in ev.split(';')]})
counts=dict(collections.Counter(x['status'] for x in rows))
save('01_ORIGINAL_DEFECT_RETEST.json',{'baseline_sha':old['baseline_sha'],'audit_sha':SHA,'date':'2026-11-30','counts':counts,'defects':rows,'interpretation':'VERIFIED仅在所列边界内；PARTIAL不是验收通过。原反例重构与生产服务执行记录均保留，受控网络与真实外网明确区分。'})
findings=[
('RA-01','P1','支持的PATCH可使不合格来源通过调度','backend/app/api/registry.py','security_raw.json','先对旧row做admit，再把同请求publisher_role=index、legal.robots_status=disallowed写入；audit_mutate仍被认领和执行。','在同一事务对拟写入最终状态验证并绑定端点/身份/证据版本；调度认领和执行核验有效准入。不可为旧测试保留真实绕过。','AUD-ADM-01'),
('RA-02','P1','legacy转发绕过预算与中途暂停','backend/app/scheduler/registry_runner.py','security_raw.json','真实execute_source→collector_runner→RSS Fetcher：daily limit=0、per-source=1仍请求2次，首请求暂停后仍发第二跳。','给legacy路径传递同一预算/取消检查并在每次请求、重定向、重试和详情前执行；不要仅在转发前检查一次。','AUD-SCH-01/AUD-SCH-02'),
('RA-03','P2','probe预算漏算内部重定向','backend/app/registry/probe_service.py','security_raw.json','requests_budget=2，robots+两次重定向+final共4次，记录used=2。','探测也使用每尝试扣减的共享预算，分别记录robots、redirect、retry和detail；不把已知限制视为关闭。','AUD-SCH-01'),
('RA-04','P1','干净部署缺少身份迁移数据文件','scripts/migrate_v062.py','deploy_empty_2.log','GOLDEN_IDENTITY指向data/migrations/v0.6.2/identity_rekey.json，固定HEAD未交付；空库和旧库标准步骤均ABORT。','把不可变迁移输入纳入版本控制或从已提交数据确定生成并验证哈希；不得从开发机暗中复制后宣称干净部署通过。','DEP-01/ID-01'),
('RA-05','P1','正文变化后仍保留失效已核实证据','backend/app/registry/fulltext_backfill.py','identity_collection_advanced.json','短于8字符引文完全跳过；多处重复取首处仍verified；SignalEvidenceLink不重定位/不失效；missing正文例其已核实标记仍真。','将正文版本与所有证据消费者绑定；唯一匹配更新offset，缺失/歧义/短引文无法定位均降级；同步signal/event/反证引用及派生结论。保留旧正文供审计。','正文专项'),
('RA-06','P1','未知身份仍作为独立证据进入信号','backend/app/events/source_identity.py','identity_collection_advanced.json','6条无registry身份的legacy文章：uncertain=6、independent_source_count=6；与已有2个明确机构合并后detect_candidates产生独立源8的候选。','未知身份应保留材料但不增加已核实独立源数；统一事件、熵、弱信号、反证口径，给出已知/未知数量，不全局拒绝正常信号。','ID-03'),
('RA-07','P2','统一身份熵的接线仍可错误归属','backend/app/signals/detector.py','identity_collection_advanced.json','代码确有pub_key/resolver；但按legacy_pub_id JOIN再按article_id丢重，忽略逐文source_metadata/material_links。两机构计数2、熵0并误抑制。','以文章明确来源关系解析身份，复用同一解析结果计算计数与熵；同一legacy publisher下多个实际机构必须正确区分。','ID-03'),
('RA-08','P1','伪造出处短语可放行未核实预测','backend/app/signals/opportunity.py','identity_collection_advanced.json','According to our invented report, annual revenue will reach $500 million及Source: hallucination, ROI will be 99%保留。','校验结构化引用ID与可核实证据，文本前缀不能充当证据绑定；保留确有来源的历史数值正例。','SIG-03'),
('RA-09','P2','前端筛选与服务端分页口径不一致','frontend/src/pages/Latest.tsx','ui-api-audit.json','API全量132条未分类，前1000条0；浏览器显示未分类132菜单却0结果。AI领域API total921第一页200条，仅111条主域匹配。列表缺角色字段，索引过滤不能得到可靠输入。','服务端统一主域/未分类/材料角色过滤后分页和计数；前端不扫描5页或再丢弃服务端返回项。','前端专项'),
('RA-10','P2','正文标签仍以长度冒充全文质量','frontend/src/lib/materialView.ts','task1-saved.txt','arXiv摘要被详情标完整原文；content_grade未接入卡片/详情契约，>=600且非failed即FULL。','API透传真实content_grade/content_source，前端直接映射SUMMARY/PARTIAL/FULLTEXT；摘要允许阅读但不得标完整原文。','正文/前端专项'),
('RA-11','P2','HTML回退测试仍假定readability未安装','backend/tests/test_v06_probe_health.py','backend-tests.log','实际安装readability后回退在readability成功，测试硬要求继续bs4而失败；这不是线上提取失败证据。','测试显式打桩回退失败，再另测真实readability成功；保持完整后端测试矩阵可复现。','DEP-02扩展')]
save('02_NEW_DEFECTS.json',{'audit_sha':SHA,'note':'包含新路径反例及原缺陷残留；related字段标明重叠，不与原22项直接相加统计独立缺陷。','findings':[dict(zip(['id','severity','title','file','evidence','reproduction','minimum_fix','related'],x)) for x in findings],'internal_new_retest':[
 {'id':'NEW-01','status':'VERIFIED','scope':'默认fulltext迁移离线诊断，socket陷阱0连接；标准setup仍有显式依赖安装/可选probe，离线模式需缓存依赖并SkipProbe。完整安装仍被RA-04阻断。','evidence':'offline-diagnostic.json'},
 {'id':'NEW-02','status':'VERIFIED','scope':'独立副本2758条grade置NULL后离线运行，恢复1493 FULLTEXT/789 SUMMARY/473 METADATA/3 PARTIAL，重复不变。','evidence':'offline-diagnostic.json'},
 {'id':'NEW-03','status':'VERIFIED','scope':'只读复制运行库/发布库均为0015；本审计不修改生产库。','evidence':'manifest_independent.json'},
 {'id':'NEW-04','status':'VERIFIED','scope':'107行严格52字段，相关后端测试通过。','evidence':'round2-independent.json'},
 {'id':'NEW-05','status':'VERIFIED','scope':'真实服务health.version=0.6.2。','evidence':'ui-api-audit.json'}]})
table='\n'.join('| '+x['id']+' | '+x['status']+' |' for x in rows)
(D/'00_REAUDIT_VERDICT.md').write_text(f'''# v0.6.2 独立复审裁决

日期：2026-11-30（Asia/Shanghai）。固定代码：`{SHA}`，复核远端仍相同。审计分支：`audit/v0.6.2-codex`。

**A：FAIL，当前版本不批准作为具有可靠采集、证据与信号能力的受控本机个人试用版本。B：FAIL，不批准数百来源长期无人值守。**

A的阻断不是视觉体验、JS未开启或规模未证明，而是支持的PATCH可绕过准入、legacy预算/暂停失守、未知身份计入独立证据、正文更新后保留已核实失效引文，以及干净部署失败。隔离副本的阅读和笔记诊断可以继续，但它不是发布试用批准。修复必要边界后可先复裁A，不要求为了A完成JS渲染或数百来源证明。

原22项：{counts}。逐项详见 [复验登记](01_ORIGINAL_DEFECT_RETEST.json)。新增路径及残留见 [问题登记](02_NEW_DEFECTS.json)，其中与原项有重叠，不把两张表简单相加。

| 原缺陷 | 本轮裁决 |
|---|---|
{table}

积极结果：跨源认证头、有限响应体、JS禁用、RSS正文透传、历史补全公平性、短摘要补全、历史LIVE、否定句证伪、独立评议去重、研究/生产身份规则一致性均有复验依据；正常正例仍然可用，没有全关采集或全拒信号造绿。

完整后端 **549 passed / 3 failed / 6 errors**；研究工具 **64 passed**；前端构建成功。后端失败包含缺失身份迁移文件以及readability环境假设，不能沿用Harness的557通过。发布备份SHA256与27指标均一致；`1f4ee45→f3d34c6`仅manifest变更，不判SHA缺陷。

实际浏览器完成3条近期资料研究及笔记保存，另完成10个启用源+3个候选有限外网采样。一次正式调度入口取回3条，全部已有记录，不能声称完成3个新采集全链路任务。详细边界见 [个人试用验收](04_PERSONAL_TRIAL_ACCEPTANCE.md)。真实模型注入、启用JS后的浏览器安全、长期稳定性、生产规模容量均未证明。

本轮仅生成审计文件和隔离实验；未修改业务代码、未写生产数据库、未合并main。最小修复要求见 [Harness交接](05_HARNESS_FINAL_FIX_HANDOFF.md)。
''',encoding='utf8')
(D/'03_RUNTIME_AND_DEPLOYMENT_EVIDENCE.md').write_text('''# 运行与部署证据

## 固定环境与快照

- 代码：f3d34c646bf8a27228acab6445b8a117c672a6ea。原基线e7a4ead205daf439e319abe4fb0b69216fd6cd18；上一轮报告位于同级information-workbench-audit/docs/audit/v0.6.1。
- 所有写操作在本审计克隆的`.audit-runtime`或临时测试目录。运行库/发布库通过SQLite只读连接备份，浏览器服务仅绑定127.0.0.1:8099，IW_SCHEDULER=false、AI=false、JS=false。
- Python及完整依赖：[release-snapshot.json](evidence/release-snapshot.json)、[pip-freeze.txt](evidence/pip-freeze.txt)。Node25.2.1、npm11.6.2。没有将凭据或.env纳入证据。
- 发布快照SHA256：33403bc099876ef288f1a83daf932ccac971b6280b99f21d866a1737b7d3f368。27项指标独立复算全部一致；原始快照与浏览器笔记副本分开，不拿修改后的副本冒充发布快照。
- `scripts/snapshot_verify.py`重算27指标并绑定本轮测试日志。首轮独立复算见manifest_independent.json；最终统一记录见release-snapshot.json。两项定义未在旧manifest明列，但可从make_release_manifest/service代码追踪，未因此否定所有指标。

## 完整检查

| 检查 | 实测 | 证据 |
|---|---|---|
| 后端完整pytest | 549通过、3失败、6错误，138.57秒 | backend-tests.log |
| 研究工具pytest | 64通过 | research-tests.log |
| npm ci / frontend build | 成功 | npm-install.log / frontend-build.log |
| 空库导入 | 390来源，0启用 | deploy_empty_0/1.log |
| 空库标准迁移 | 缺失identity_rekey.json，退出1 | deploy_empty_2.log |
| 旧库升级 | 同一缺失文件阻断 | deploy_upgrade_2.log |
| 标准重复迁移、identity回滚重施 | 未通过，完整测试显示失败 | backend-tests.log |
| 单独离线分级及重复 | 2758条NULL全部回填，重复分布不变，socket连接尝试0 | offline-diagnostic.json |
| 当前运行/发布库schema | 0015 | manifest_independent.json |

离线诊断故意跳过缺失的identity_rekey，只验证schema/domain/fulltext；不能替代完整标准安装。setup的pip/npm属于预期依赖安装网络；默认适配器--test是明确联网步骤，离线环境应有已缓存依赖并SkipProbe。当前缺失迁移输入必须首先解决，不能靠开发机隐藏数据通过。

## 安全、准入、调度

`security_retest.py`使用真实生产服务和MockTransport。认证头同源保留、跨源/降级移除；200/404/gzip错误响应存储均不超过1024B；JS两层禁用0导航。原生预算1允许1次、预算3允许3次请求；原生暂停后不发下一跳。

反例：普通PATCH同请求启用并改变角色/robots状态，audit_mutate被实际claim_due认领且执行器进入适配器。legacy真实run_one路径在daily=0仍请求两次且暂停后继续跳转。probe声明2却发生4次，见security_raw.json。

升级表物理enabled默认1仍存在。直接SQL插入启用属于越过支持接口的管理风险，本身不作为新本机试用阻断；支持PATCH反例与其严格区分。空库导入明确0启用。批量脚本调用admit，原反例的直接候选启用被拒；但最终调度仍缺完整准入校验，因此不能据此宣称全部入口闭环。

DNS/HTTPS及认证/资源约束的确定性回归包含在完整后端测试中；没有开展外网攻击或真实凭据泄漏测试。真实JS浏览器安全与恶意PDF进程资源耗尽仍NOT_TESTED。

## 身份、正文与信号

identity_signal_results.json保留旧失败反例与正例；identity_collection_advanced.json覆盖版本化、FTS、重复引文、短引文、失效信号链接、熵接线、未知身份和伪造出处。唯一引文正确重定位，FTS更新，旧正文/时间/身份快照保留；短引文和SignalEvidenceLink未降级构成阻断。

当前8个同名跨org主体没有启用来源（release-snapshot.json）。70处旧融合与运行库org差异是历史修复差异，不能直接当成信号污染实证；待复核关系的语义没有全部人工闭环。真正已复现的风险是未知legacy身份仍计独立，以及detector一对多JOIN错归；因此不得宣称身份全链安全。

LIVE默认真实时钟屏蔽历史，正常近期候选仍产生。as_of用于受控测试，历史/实时生产模式不得混报。字符串注入只证明确定性管线行为；health显示审计服务模型未配置，真实LLM测试NOT_TESTED，模型调用/费用0。

## 真实网络与规模边界

live-network.json逐源记录UTC、URL、状态、条目日期、请求计数与耗时。10个启用来源均取得200，3个候选中Hugging Face失败，另2个200；这些是适配器采样，不等于准入或全链验收。日期明显陈旧的条目只作采集结果，不称近期情报。

round2-independent.json：107行、严格52字段、19个GitHub Atom记录；TensorRT取10条。OCDS原样模板请求400不判端点错误，替换真实时间参数后200并取2条、含next游标；未继续翻页。脚本曾执行两轮，累计GitHub2次、OCDS3次，均为受控低量。

live-tick.json为真实调度入口、准入通过、并发1/认领1、单源预算3、max_items3，MS Research取3条、约1.422秒，文章总数2758不变。注入daily对象只用于claim，执行器另取默认daily，故输出注入对象used=0不能当真实请求0；真实http_attempts=1。此证据不支持全局预算已经彻底证明。

50/100/200不做真实源压测。本轮没有重跑容量测试；此前受控结果仍MEASURED_BUT_INCONCLUSIVE，不批准生产容量或无人值守。多日稳定性NOT_TESTED。
''',encoding='utf8')
(D/'04_PERSONAL_TRIAL_ACCEPTANCE.md').write_text('''# 本机研究任务验收

**裁决：FAIL，完整本机试用准入未通过。** 已完成的阅读/笔记操作与未完成的新采集链路分别记录。

所有笔记仅写入审计副本ui.db；本机浏览器操作对应task*-source.txt、task*-saved.txt和task3-reloaded.txt/png，API回读3条笔记见ui-api-audit.json。以下信息均按2026-11-30核对，明确区分提交、公告、预期、咨询和已生效规则。

| 研究任务 | 原始来源及结果 | 操作记录 / 耗时边界 |
|---|---|---|
| 近期技术变化 | SealedLoop：arxiv.org/abs/2611.33794，11月25日提交；工作台11月27日公告，读到的是摘要却标完整原文。笔记保留未独立复现限制 | 选择材料、打开原文、输入笔记、保存至少4步；记录片段21.441秒，不含最初筛选 |
| 经济变化 | ECB 11月27日October2026 CES；明确是消费者预期而非已实现经济数据，保留调查口径 | 同上至少4步；原文导航到保存片段13.968秒，不含选条目 |
| 原始证据追溯保存 | GOV.UK DfT 11月27日RTFO开放咨询；三类燃料是提案，原页34页PDF未读全文，不宣称政策已经落地 | 选择、打开原文、输入、保存、重载5步；保存与重载成功，完整墙钟未保留，NOT_MEASURED |

这些是代理执行记录，不能当作人工用户效率测量。阅读使用库内近期材料，原网站确认日期；没有把旧材料称为本轮新增。正式调度测试另取MS Research3条，未新增文章，因此“来源准入→定时采集→新材料入库→阅读→核验→笔记”尚未在同一批材料上全部证明。本轮不会把独立的成功片段拼成3个全链通过。

失败环节：干净安装迁移输入缺失；准入与legacy调度残留；未知身份及失效引用；未分类查询漏132条，主域筛选计数不一致，摘要标签错误。阅读和笔记能力可用，不能抵消前述核心缺陷。

修复后建议A复裁范围：只开放原10来源中逐条最新probe及身份/robots证据均有效、且已验证预算/暂停路径的来源；逐条列名单后启用，不自动放开全部10个或107个候选。JS保持false；未验证的AI/机会生成保持关闭；仅127.0.0.1，不对公网暴露。不以这些限制掩盖当前未修复缺陷。

观察指标：实际HTTP尝试与source/daily扣费差；暂停后新请求数（应0）；准入版本失配拒绝；未知独立源数；失效/歧义引文仍verified数量（应0）；正文等级/补全队列年龄；新增/重复/抓取失败；LIVE材料年龄；SQLite锁/调度超时/内存与磁盘增长。B仍需受控规模重测及持续观察，A无需等待JS开启。
''',encoding='utf8')
(D/'05_HARNESS_FINAL_FIX_HANDOFF.md').write_text('''# Harness最小修复交接

固定基线f3d34c646bf8a27228acab6445b8a117c672a6ea。本审计不实现业务修复、不合并main。以02_NEW_DEFECTS.json逐项触发条件及scripts下反例为验收合同。

本机试用的必要修复：

1. RA-04：交付身份迁移输入；真正干净目录初始化、0013旧库升级、重复迁移零变化、identity回滚重施及备份恢复均可复现。保持离线grade、默认关闭新源及注册中心可重建。
2. RA-01：合并PATCH后的最终状态在一个事务内准入；端点/角色/legal变化使回执失效；认领及执行必须检查准入。保留正常合格源和批量正例，不用全关闭造绿。
3. RA-02/03：原生、probe、legacy采用一致的逐次尝试预算和取消检查。测redirect/retry/robots/detail、暂停后的第二跳，确保服务端实际命中数等于扣费数。
4. RA-05：正文版本更新使所有消费者引用原子更新或降级。唯一、重复、短引文、缺失各测正反例；全文索引和信号/反证不能保留过期verified结论。
5. RA-06/07：未知身份只展示不增加已核实独立源；显式文章来源优先，统一计数/熵/事件/反证。8跨org与70待复核关系保留人工治理，不草率硬合并；先证明启用范围内身份正确。
6. RA-08：可核实出处必须绑定真实证据ID/版本，禁止伪造According to前缀放行；若本机试用暂不提供机会生成，产品和调度中应明确禁用该能力并重新裁定实际边界。

P2中的前端筛选/标签按Antigravity交接处理，不把视觉重设计或全部体验细节加入发布阻断。readability测试改为确定性矩阵，不能删测试、放宽原安全断言或卸依赖伪造全绿。

完成后统一重跑完整backend/research/frontend并生成固定SHA、备份哈希和27指标的新快照；提交与manifest仅文档差异可解释，不要求自引用SHA。新鲜全链研究任务必须使用同一批受控新采集材料。真实模型和JS安全不能由字符串测试替代；没有条件就NOT_TESTED并禁用。数百来源长期运行另行审查，不与A捆绑。
''',encoding='utf8')
(D/'06_ANTIGRAVITY_FINAL_HANDOFF.md').write_text('''# Antigravity数据正确性交接

本轮不重新设计视觉风格。原UI-01的主机名污染已修，以下是实际固定HEAD残留。

1. Latest未分类最多扫描5×200：本机API132条，UI0条（ui-unknown.txt/png）。增加服务端明确未分类过滤，使用统一搜索/质量/地区/时间条件，返回全量分页总数。
2. 普通领域API匹配primary或secondary，前端又只保留primary，示例AI领域total921而第一页200仅111主域符合。先确定产品语义，在服务端过滤后分页；前端不二次丢行。默认材料视图也必须用对应总数。
3. ArticleCard未返回publisher_role/is_primary_material/content_grade等所需字段，索引排除无法可靠工作。后端提供每篇实际来源角色及证据可读性，前端直接消费。
4. 阅读器contentStateOf按>=600字符推断完整原文，实测arXiv摘要误标。透传并映射content_grade/content_source；明确全文、摘要、部分正文、结构化数据、元数据/缺失，不能只看长度。
5. 笔记3次保存、数据库回读、一次重载通过。保留现有行为，不无故重写。保留原始证据链接、提交/公告日期差异和咨询未生效说明，避免UI把推断包装成已核实。

验收：未分类132全部可分页获取；领域过滤与总数一致；索引/聚合材料真实排除且显示全部可恢复；长摘要仍显示摘要；完整原文正例仍为全文；笔记保存刷新保持。后台的准入、身份、引用失效问题由Harness修，前端不得用文案遮盖。

证据和复现：scripts/ui_api_audit.py、evidence/ui-api-audit.json、ui-unknown.txt/png、task1-saved.txt、task3-reloaded.txt/png。浏览器来自隔离副本，不改生产数据。
''',encoding='utf8')
print(counts)
