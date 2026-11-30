# 高价值先行信号与真实商业需求信息源图谱

**适用模块**：Information Workbench 弱信号发现引擎、机会假设生成器与跨源证伪流水线  
**核心原则**：严禁将媒体报道热度、社交媒体讨论度或企业公关稿直接等同于真实市场需求；所有商业机会假设必须锚定**真金白银的采购/资本开支、监管许可、产能交付、招聘结构变化或开发者真实技术痛点**，并预先配置独立交叉验证源与反向证伪路径。

## 1. 企业需求与资本开支信号（采购、招标、招聘、实体登记）

| 信号机制 | 本轮代表渠道 (`source_id`) | 观察到的具体变化 | 领先/滞后属性 | 已知系统性偏差 | 独立交叉验证源 | 反向证伪路径（推翻假设条件） |
|---|---|---|---|---|---|---|
| **公共与基础设施采购招标 (OCDS)** | 英国 `src_r2_uk_find_a_tender_ocds`、加拿大 `src_r2_ca_canadabuys_ocds`、新加坡 `src_r2_sg_gebiz` | 政府与国企在算力、软件、基建、医疗设备、安防等领域的真实预算金额、标书技术规格与中标供应商 | **强领先指标**（领先营收确认 2–6 个季度） | 仅覆盖公共部门与大型准公共项目；部分标书存在定向技术参数倾向 | 欧美企业 SEC/SEBI/DART 财报订单积压、行业协会资本开支调查、第一轮 EU TED | 招标公告长期流标（cancelled）、中标金额显著低于预算上限、或次年财政预算削减同类目 |
| **新企业注册与创业潮** | 美国人口普查局 `src_r2_us_census_bfs`（周度/月度 EIN 申请）、全球法人识别码 `src_r2_global_gleif_lei` | 按 NAICS 行业和州拆分的周度「高雇佣倾向新设企业（HBA）」激增或骤降、跨境法人实体注册扩张 | **强领先指标**（领先就业与 B2B 软件需求 1–3 个季度） | 包含空壳公司或个体户（需过滤 HBA 子集）；金融/跨境合规驱动 LEI 注册具有政策脉冲 | 美国 BLS 岗位空缺、Indeed Hiring Lab、各州商业地产空置率 | 新设企业数上升但 4 季度存活率/实际雇佣人数（BLS/Indeed）同步下滑，说明仅为空壳/副业注册 |
| **真实岗位与技能需求** | `src_r2_global_indeed_hiring_lab`（GitHub 开放 CSV） | 分国家、分职业细类的实时招聘指数，精准捕捉 AI 工程、机器人维护、建筑建材、护理等岗位拐点 | **同步偏领先指标**（领先官方失业率 1–2 个月） | 线上招聘平台覆盖偏向白领与正规部门，低估非正规就业与内部转岗；存在「幽灵岗位」噪音 | 美国 BLS JOLTS、欧盟 Eurostat 职位空缺、南非 Stats SA QLFS、马来西亚 OpenDOSM | 招聘指数高企但实际薪资增速停滞且行业产出（METI IIP/海关出口）走弱，证伪真实扩张 |
| **贸易救济与进出口异动** | 美国 `src_r2_us_usitc_dataweb`、越南 `src_r2_vn_vnsw_customs`、联合国 `src_r2_global_unctadstat`、OECD `src_r2_global_oecd_tiva` | HS 8–10 位细分品类的量价背离、原产地转移（如中国→越南/墨西哥转口）、反倾销调查立案 | **同步偏领先指标**（领先上市公司季报 1–2 个月） | 转口贸易与保税区库存会扭曲单月表观增速；海关 HS 编码调整引发断点 | 目的港吞吐量（新加坡 `src_r2_sg_mpa_port`）、出口国制造业产出（日本 `src_r2_jp_meti_iip`、越南 `src_r2_vn_nso_stats`） | 出口金额增长但目的港实际集装箱吞吐量与进口国消费零售未同步增长，说明仅为渠道压货或价格通胀 |

## 2. 技术变革与开发者真实痛点信号（底层软件栈、芯片、标准与评测）

| 信号机制 | 本轮代表渠道 (`source_id`) | 观察到的具体变化 | 领先/滞后属性 | 已知系统性偏差 | 独立交叉验证源 | 反向证伪路径 |
|---|---|---|---|---|---|---|
| **GPU/AI 推理底层栈与量化生态** | `src_r2_global_llamacpp_releases`、`src_r2_global_ollama_releases`、`src_r2_global_sglang_releases`、`src_r2_global_deepspeed_releases`、`src_r2_global_ray_releases`、`src_r2_global_hf_transformers` | 新硬件架构支持（FP4/FP8、AMD ROCm、国产/边缘 NPU）、推理吞吐优化、长上下文/MoE 架构落地时间点 | **强领先指标**（领先商业 SaaS 降价与企业大规模部署 3–9 个月） | 开源社区偏好前沿极客场景，未必立即转化为传统企业采购 | `src_r2_us_nvidia_cuda_blog`、`src_r2_us_amd_rocm_releases`、`src_r2_global_mlcommons_mlperf`、三大云厂商更新日志 | 新架构仅在 GitHub 获高 Star，但 6 个月后云厂商实例清单与 MLPerf 提交记录中仍无主流商业采用 |
| **半导体制造设备与晶圆产能** | `src_r2_tw_tsmc_ir`、`src_r2_nl_asml_ir`、`src_r2_global_riscv_specs`、`src_r2_global_ocp_specs` | EUV/High-NA 光刻机新增订单（Net Bookings）、晶圆代工月度营收、先进封装 CoWoS 产能爬坡、数据中心液冷/供电开放规范 | **强领先指标**（领先终端算力供给 4–8 个季度） | 头部寡头季报受单一超级大客户（如 Apple/NVIDIA）资本开支节奏扰动 | 电力电网负荷（CAISO OASIS、日本 OCCTO）、云厂商资本开支指引、日本 METI 半导体设备产出 | 光刻机订单高企但晶圆厂月度营收与数据中心电力需求连续 2 季度低于指引，提示产能过剩或延迟交付 |
| **独立 AI 能力边界与安全评测** | `src_r2_global_epoch_ai_data`、`src_r2_global_metr_evals`、`src_r2_us_stanford_helm`、`src_r2_global_mlcommons_mlperf` | 训练算力投入趋势、自主 Agent 长程任务完成时长拐点、单位推理成本效率曲线 | **同步指标（去伪存真锚）** | 公开基准存在刷榜（Benchmark Contamination）风险 | 开发者框架实际部署（LangGraph/CrewAI/SGLang Issues）、云 API 降价节奏 | 厂商宣称能力跃升，但 METR/HELM 独立盲测与开源社区真实评测均无显著提升，直接证伪炒作 |
| **机器人与无人机真机落地与适航监管** | `src_r2_global_ros2_releases`、`src_r2_us_nvidia_isaac_lab`、`src_r2_global_px4_releases`、`src_r2_global_autoware_releases`、`src_r2_global_ifr_robotics`、`src_r2_us_faa_uas_data`、`src_r2_eu_easa_drones`、`src_r2_global_astm_f45_standards` | 工业机器人分行业真实安装量、无人机 BVLOS 商业运营许可发放量、自主移动机器人安全标准演进 | **领先+验证组合**（软件/许可领先，IFR 安装量验证） | 开源仿真与演示视频显著领先于工业现场良率与 ROI 达标 | 制造业采购招标、日本/德国/中国工业机器人产量与海关进出口 | 人形/移动机器人融资与视频刷屏，但 IFR 年度真实安装量、FAA/EASA 商业豁免数及工厂采购标书均未放量 |

## 3. 能源、资源、民生与宏观结构拐点信号

| 信号机制 | 本轮代表渠道 (`source_id`) | 观察到的具体变化 | 领先/滞后属性 | 已知系统性偏差 | 独立交叉验证源 | 反向证伪路径 |
|---|---|---|---|---|---|---|
| **电网实时负荷、弃电与节点电价** | `src_r2_us_caiso_oasis`、`src_r2_jp_occto_power`、`src_r2_in_cea_npp`、`src_r2_global_jodi_oil_gas` | 数据中心集群拉动的区域用电峰值、光伏/储能午间负电价与晚高峰爬坡压力、石油/天然气库存周期 | **高频同步指标**（分钟/小时/日级） | 极端天气与水电季节性会掩盖工业/算力结构性需求变化 | IEA 月报、各国工业产出、半导体/数据中心扩产公告 | 算力投资叙事火热但核心枢纽（加州/日本/印度）工业与商业用电负荷无实质抬升 |
| **全球粮食供需与极端气候冲击** | `src_r2_us_usda_fas_psd`、`src_r2_global_wfp_hungermap_api`、`src_r2_global_gfw_api`、`src_r2_us_noaa_gml_co2` | 主要作物库存消费比、热带森林砍伐预警（棕榈油/大豆/牛肉供应链合规）、区域粮食不安全实时恶化 | **强领先指标**（领先食品 CPI 与通胀压力 1–3 个季度） | 卫星预警存在云层遮挡与地表分类误报；抽样调查受战乱区可达性限制 | 第一轮 FAOSTAT、FEWS NET、巴西/印尼/越南海关农产品出口 | 局部减产预警发布后，USDA PSD 全球期末库存消费比仍处高位且期货现货未出现逼仓 |
| **房地产周期与人口结构长波** | `src_r2_us_fhfa_hpi`、`src_r2_uk_hmlr_hpi_ppd`、`src_r2_global_un_wpp`、`src_r2_us_fbi_cde_api` | 基于全量真实成交登记的房价分化（剔除挂牌价水分）、老龄化与劳动年龄人口拐点、治安风险变迁 | **结构性基准/滞后确认指标** | 房产登记存在 1–2 个月过户滞后；犯罪统计存在报案率偏差 | 央行利率与房贷数据（Fed/BoE/BNM/BI）、建筑建材产量与招聘指数 | 地产中介宣称「回暖」，但英国 HM Land Registry 全量成交价（PPD）与美国 FHFA 重复交易指数仍环比下跌 |

## 4. 机会假设防误判清单（供工作台引擎内置）

1. **单一渠道不立项**：任何商业机会假设必须至少命中 **2 个不同 `organization_id` 且不同 `source_group_id`** 的独立信号源。
2. **区分「宣称」与「承诺」**：企业博客/新闻稿（`PRIMARY_STATEMENT`）只能作为线索，必须用采购标书、海关量价、招聘指数、财务订单或监管许可（`PRIMARY_RECORD`）进行二次确认。
3. **默认配置反向监控**：在生成机会假设时，同步绑定至少 1 个上述「反向证伪路径」指标，一旦出现量价背离或流标/去库信号即自动降权。
