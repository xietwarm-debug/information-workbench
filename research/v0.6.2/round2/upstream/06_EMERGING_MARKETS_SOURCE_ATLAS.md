# 新兴市场一手信息源地图 (Round 2)

**覆盖范围**：东南亚（东盟）、南亚（印度）、拉美、中东、非洲  
**增量跃升**：新兴市场五大区域总渠道数由第一轮的 **13 条** 扩充至两轮累计 **45 条**（本轮净增 **32 条**，其中东南亚由 2 条增至 **18 条**）。  
**采集治理原则**：优先锁定当地原语言官方发布渠道（越南语、印尼语、马来语、泰语、西班牙语、阿拉伯语、土耳其语）及央行/统计局开放数据 API，减少对英文二手财经媒体的转述依赖。

## 1. 越南与东南亚（东盟）—— 制造业转移、贸易、建材与跨境商业核心带（本轮新增 16 条）

本轮将越南与东盟作为最高优先级突破口，重点覆盖**国家统计、海关单一窗口、贸易政策与关税原产地、国家法规库、央行外汇/信贷、政府招标与港口集装箱吞吐量**。

### 1.1 越南专项深挖（5 条本土一手渠道）

- **2026 域名迁移实证**：越南国家统计局已由历史域名 `gso.gov.vn` 迁移至新官方门户 `nso.gov.vn`（Cục Thống kê），本轮已直接锚定新域名统计数据发布栏目 `https://www.nso.gov.vn/so-lieu-thong-ke/`。
- **全链路闭环**：宏观产出/FDI/CPI（`src_r2_vn_nso_stats`）+ 进出口通关与单证（`src_r2_vn_vnsw_customs`）+ 关税/原产地/贸易救济（`src_r2_vn_moit_vntr`）+ 国家法律法规全文库（`src_r2_vn_vbpl_laws`）+ 汇率/政策利率/信贷增速（`src_r2_vn_sbv_stats`），可独立交叉追踪「中国+1」产能落地、建材与工业园扩张、以及对美欧出口转口合规风险。

### 1.2 东南亚全量新增清单

| 国家 | source_id | 渠道名称 | 采集方式 | 认证 | 核验状态 | 核心独特信号 |
| --- | --- | --- | --- | --- | --- | --- |
| VN | `src_r2_vn_nso_stats` | 越南国家统计局 (NSO/原 GSO) 统计数据与统计年鉴 | HTML_MONITOR, PDF_DOCUMENT | NONE | CHANNEL_VERIFIED | 追踪“中国+1”背景下越南制造业工业增加值、电子装配与建材产出及外资实际到位节奏。 |
| VN | `src_r2_vn_vnsw_customs` | 越南国家单一窗口与海关进出口月度统计 | HTML_MONITOR | NONE | OFFICIAL_PAGE_VERIFIED | 半月/月度高频披露越南手机、电脑零件、纺织品、钢铁与建材进出口量价，是东南亚制造链最灵敏的贸易晴雨表。 |
| VN | `src_r2_vn_moit_vntr` | 越南工贸部国家贸易资料库 (VNTR) | HTML_MONITOR | NONE | CHANNEL_VERIFIED | 第一时间捕获越南原产地证书改革、矿产出口限制与东盟自贸协定谈判进展。 |
| VN | `src_r2_vn_vbpl_laws` | 越南司法部国家法律法规数据库 (VBPL) | MANUAL_SEARCH, HTML_MONITOR | NONE | OFFICIAL_PAGE_VERIFIED | 核查越南外资准入、土地法、劳动法与税法正式法令原文的法定源头。 |
| VN | `src_r2_vn_sbv_stats` | 越南国家银行 (SBV) 金融统计与利率发布 | HTML_MONITOR | NONE | OFFICIAL_PAGE_VERIFIED | 监测越南信贷配额松紧、越南盾贬值压力及本地地产/银行业流动性风险。 |
| MY | `src_r2_my_opendosm_api` | 马来西亚统计局 OpenDOSM 免认证开放 API | REST_API, OPEN_DATA | NONE | DOCS_VERIFIED | 马来西亚为全球半导体封测（OSAT）与东南亚数据中心枢纽，OpenDOSM 提供极低延迟的月度电子出口与... |
| MY | `src_r2_my_bnm_openapi` | 马来西亚国家银行 (BNM) OpenAPI 与开放数据 | REST_API, OPEN_DATA | NONE | DOCS_VERIFIED | 监测东南亚伊斯兰金融中心流动性、林吉特汇率及跨境资本动向。 |
| ID | `src_r2_id_bps_webapi` | 印尼中央统计局 (BPS) 官方 WebAPI | REST_API | API_KEY_FREE | DOCS_VERIFIED | 追踪全球最大镍与棕榈油供应国工业下游化政策、2.8 亿人口消费通胀及各省增长分化。 |
| ID | `src_r2_id_bi_seki` | 印尼央行 (Bank Indonesia) SEKI 经济金融统计 | OPEN_DATA, HTML_MONITOR | NONE | CHANNEL_VERIFIED | 印尼央行零售销售调查与外债统计是东南亚最大消费市场与资源货币的同步/先行指标。 |
| TH | `src_r2_th_bot_api` | 泰国央行 (BOT) 开发者开放 API 门户 | REST_API | API_KEY_FREE | DOCS_VERIFIED | 监测东盟汽车制造枢纽（泰国新能源车建厂潮）及旅游业复苏下的国际收支与泰铢流动性。 |
| TH | `src_r2_th_nso_stats` | 泰国国家统计局 (NSO) 核心统计指标 | HTML_MONITOR, PDF_DOCUMENT | NONE | CHANNEL_VERIFIED | 反映泰国老龄化加速、家庭债务与劳动力结构变化。 |
| PH | `src_r2_ph_psa_openstat` | 菲律宾统计局 OpenSTAT PxWeb API | REST_API, OPEN_DATA | NONE | OFFICIAL_PAGE_VERIFIED | 监测东南亚英语 BPO 服务业中心在 AI 冲击下的就业韧性与消费通胀波动。 |
| SG | `src_r2_sg_singstat_api` | 新加坡统计局 SingStat Table Builder 开放 API | REST_API | NONE | DOCS_VERIFIED | 新加坡非石油国内出口（NODX）与月度发电量是亚太半导体与转口贸易链的高频风向标。 |
| SG | `src_r2_sg_gebiz_procurement` | 新加坡政府电子采购系统 (GeBIZ) 招标与开放数据集 | OPEN_DATA, HTML_MONITOR | NONE | CHANNEL_VERIFIED | 直接暴露新加坡智慧国（Smart Nation）、政务 AI、网络安全与绿色基建的真实政府采购需求与中标... |
| SG | `src_r2_sg_mpa_port_stats` | 新加坡海事港务局 (MPA) 港口与燃油加注统计 | HTML_MONITOR, OPEN_DATA | NONE | CHANNEL_VERIFIED | 物理层高频验证亚欧航线运量、红海绕行效应及全球航运脱碳（生物燃料/LNG/甲醇加注占比）真实进度。 |
| ID | `src_r2_global_aseanstats` | 东盟统计门户 ASEANstats 贸易与 FDI 数据 | OPEN_DATA, HTML_MONITOR | NONE | CHANNEL_VERIFIED | 横向对比东盟十国内部产业链分工、对华/对美贸易流向及 FDI 承接份额变化。 |

## 2. 南亚（印度）—— 联邦开放数据、资本市场与电力工业负荷（本轮新增 3 条）

印度在第一轮仅覆盖 RBI 与 MoSPI；本轮补齐国家开放数据总门户 API（`data.gov.in`）、证券监管与 IPO/并购披露（`SEBI`）以及高频电力发用电数据（`CEA NPP` + `NITI Aayog ICED`），以电力实发量交叉验证制造业增速。

| 国家 | source_id | 渠道名称 | 采集方式 | 认证 | 核验状态 | 核心独特信号 |
| --- | --- | --- | --- | --- | --- | --- |
| IN | `src_r2_in_ogd_api` | 印度国家开放政府数据平台 (data.gov.in) API | REST_API, OPEN_DATA | API_KEY_FREE | CHANNEL_VERIFIED | 印度每日农贸市场（Mandi）粮蔬价直接领先印度食品 CPI 与央行利率决策。 |
| IN | `src_r2_in_sebi_rss` | 印度证监会 (SEBI) 通函与执法裁决 RSS | RSS, PDF_DOCUMENT | NONE | CHANNEL_VERIFIED | 第一时间捕获印度外资准入（FPI）、衍生品监管收紧、IPO 规则调整及资本市场违规处罚。 |
| IN | `src_r2_in_npp_iced_power` | 印度国家电力门户 (NPP) 与 NITI 能源仪表盘 | HTML_MONITOR, OPEN_DATA | NONE | CHANNEL_VERIFIED | 实时监测印度电厂电煤库存危机、极端热浪峰值负荷及光伏装机跃升速度。 |

## 3. 拉丁美洲（墨西哥、智利、阿根廷及拉美经委会）—— 近岸外包、关键矿产与通胀（本轮新增 6 条）

聚焦北美近岸外包核心（墨西哥 INEGI/DENUE 企业名录与 Banxico SIE API）、全球铜锂战略资源心脏（智利央行 BDE + 国家铜业委员会 Cochilco）、通胀压力测试样本（阿根廷 INDEC）及拉美区域统一口径（UN CEPALSTAT）。

| 国家 | source_id | 渠道名称 | 采集方式 | 认证 | 核验状态 | 核心独特信号 |
| --- | --- | --- | --- | --- | --- | --- |
| MX | `src_r2_mx_inegi_api` | 墨西哥国家统计局 (INEGI) 指标库与 DENUE 企业名录 API | REST_API | API_KEY_FREE | DOCS_VERIFIED | DENUE 空间企业名录叠加月度制造业产出，精准量化北美近岸外包（Nearshoring）在墨西哥北部工... |
| MX | `src_r2_mx_banxico_sie_api` | 墨西哥央行 (Banxico) SIE REST API | REST_API | API_KEY_FREE | DOCS_VERIFIED | 墨西哥比索利率差与月度侨汇数据直接映射美墨边境消费景气与北美流动性外溢。 |
| CL | `src_r2_cl_bcch_bde_api` | 智利央行 (BCCh) 统计数据库 BDE API | REST_API | LOGIN_REQUIRED | DOCS_VERIFIED | 全球头号铜与核心锂供应国的月度 IMACEC 指数与大宗出口数据直接影响全球电气化成本。 |
| CL | `src_r2_cl_cochilco_lithium` | 智利国家铜业委员会 (Cochilco) 铜锂市场报告 | HTML_MONITOR, PDF_DOCUMENT | NONE | CHANNEL_VERIFIED | 锂盐与铜精矿产能投放、盐湖提锂政策及价格周期预测的全球核心上游一手机构。 |
| AR | `src_r2_ar_indec_stats` | 阿根廷国家统计局 (INDEC) 外贸与通胀技术报告 | HTML_MONITOR, PDF_DOCUMENT | NONE | CHANNEL_VERIFIED | 追踪南美重要粮食、页岩气（Vaca Muerta）与锂三角经济体的去通胀改革与出口恢复实况。 |
| CL | `src_r2_latam_cepalstat_api` | 联合国拉美经委会 CEPALSTAT OpenAPI | REST_API | NONE | DOCS_VERIFIED | 一站式横向对比拉美全区域宏观债务、贫困率与产业结构演变。 |

## 4. 中东（土耳其、阿联酋、以色列）—— 能源资本、贸易枢纽与高通胀博弈（本轮新增 4 条）

- **2026 接口迁移实证**：土耳其央行统计平台已由旧版 EVDS2 升级至 **EVDS3**（`https://evds3.tcmb.gov.tr/tumSeriler`），本轮直接登记新版接口与序列目录。
- 同步补齐阿联酋联邦统计（`UAE.Stat`）、阿联酋央行统计公告（`CBUAE`）以及以色列中央统计局（`CBS`，高科技出口与研发支出核心观测点）。

| 国家 | source_id | 渠道名称 | 采集方式 | 认证 | 核验状态 | 核心独特信号 |
| --- | --- | --- | --- | --- | --- | --- |
| TR | `src_r2_tr_cbrt_evds3` | 土耳其央行 (CBRT) EVDS3 电子数据分发系统 | REST_API, OPEN_DATA | API_KEY_FREE | CHANNEL_VERIFIED | 欧亚制造桥梁与高通胀新兴市场的短期外债与资本流动高频监测源。 |
| AE | `src_r2_ae_fcsc_uaestat` | 阿联酋联邦竞争力与统计中心 UAE.Stat 开放数据 | OPEN_DATA, REST_API | NONE | CHANNEL_VERIFIED | 监测中东金融、AI 算力投资与转口贸易枢纽阿联酋的人口净流入与非油经济扩张。 |
| AE | `src_r2_ae_cbuae_opendata` | 阿联酋央行 (CBUAE) 开放数据门户 | OPEN_DATA, HTML_MONITOR | NONE | CHANNEL_VERIFIED | 反映中东离岸财富聚集、银行信贷扩张与迪拉姆联系汇率下流动性充裕度。 |
| IL | `src_r2_il_cbs_api` | 以色列中央统计局 (CBS) 开放 API | REST_API | NONE | DOCS_VERIFIED | 监测中东硬科技与网络安全研发重镇的高科技就业、服务出口及地缘冲突对宏观经济的真实影响。 |

## 5. 非洲（南非、尼日利亚及非洲开发银行）—— 关键矿产、人口红利与区域统一口径（本轮新增 3 条）

补齐非洲工业化核心南非统计局（`Stats SA`，已精确锚定发布栏目 `?page_id=1859`、Excel/ASCII 时间序列 `?page_id=1847` 与发布日历 `?page_id=1874`）、非洲最大人口与消费市场尼日利亚央行（`CBN`）以及覆盖全非 54 国的非洲开发银行开放数据高速公路（`AfDB AIH`）。

| 国家 | source_id | 渠道名称 | 采集方式 | 认证 | 核验状态 | 核心独特信号 |
| --- | --- | --- | --- | --- | --- | --- |
| ZA | `src_r2_za_statssa` | 南非统计局 (Stats SA) 劳动力与矿业产出统计 | HTML_MONITOR, OPEN_DATA, PDF_DOCUMENT | NONE | CHANNEL_VERIFIED | 监测非洲工业化程度最高经济体的矿业产出、电力危机恢复与高失业社会压力。 |
| NG | `src_r2_ng_cbn_stats` | 尼日利亚央行 (CBN) 金融数据与油价/汇率统计 | HTML_MONITOR, OPEN_DATA | NONE | CHANNEL_VERIFIED | 监测西非最大经济体汇率市场化改革、外汇流动性紧缺与石油财政传导。 |
| CI | `src_r2_af_afdb_aih` | 非洲开发银行 (AfDB) 非洲信息高速公路开放数据 | OPEN_DATA, HTML_MONITOR | NONE | CHANNEL_VERIFIED | 一站式追踪非洲电力、公路、港口基建缺口及非洲开发银行大型项目融资流向。 |

## 6. 新兴市场采集特殊注意事项

1. **原语言与编码处理**：越南语（UTF-8 声调字符）、泰语、阿拉伯语（RTL）、印尼语/马来语 PDF 与 HTML 表格需在解析层保留原语言原文并附加机器翻译层，禁止丢弃原始字段名。
2. **动态门户与免费 Key 申请**：马来西亚 BNM、印尼 BPS、泰国 BOT、墨西哥 Banxico、土耳其 CBRT EVDS3、印度 `data.gov.in` 均提供正规免费 API Key；建议工程代理集中建立凭据保险箱统一轮换。
3. **口径修订与交叉验证**：新兴市场单月贸易/GDP 初值修订幅度较大，建议自动绑定区域多边库（`ASEANstats`、`CEPALSTAT`、`AfDB AIH`、`UNCTADstat`）及港口/电力硬指标（新加坡 MPA、印度 NPP）做异常值告警。
