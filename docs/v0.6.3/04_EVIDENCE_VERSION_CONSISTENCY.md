# 正文版本与证据一致性

状态：确定性版本与消费者专项通过，真实链路补修及最终全量回归待汇总。

新增 `evidence_version.py` 为 EvidenceDiscovery、SignalEvidenceLink、SignalCounterEvidence 统一写入正文 SHA-256、核验状态及时间。唯一且不少于 8 字符的原文定位可保持原核验；短引文、缺失、重复歧义撤销核验及偏移。原本未核实的引文不会因出现于正文而自动成为已核实。0017 对无版本绑定的历史核验降级。

正文更新在同一 ORM 事务内保留 `article_content_versions` 旧正文、重定位引用并同步 FTS。正常全文回填已经生成的版本不会由 before_flush 重复插入。关联弱信号置为待核验，机会假设标为 EVIDENCE_STALE；事件主张待复审、进展不再作为实质进展；关联报告明确失效，信息缺口重新开放。缺口的历史 Text JSON 数组需要解析后按完整 article_id 匹配，不使用子串匹配。

`test_v063_evidence_versions.py` 覆盖唯一、重复、短引文、缺失、旧正文留存、FTS 更新以及下游结论失效。`evidence/evidence-consumers.log`：7 passed；`evidence/collection-evidence-5.log`：24 passed、4 warnings。后者涵盖两次正文补全版本号、原发布时间与来源不变。历史研究正例补齐唯一原文及已知机构前置条件，保留原来的有效/历史/独立计数断言。

导出层使用核验状态区分“逐字核实引语”和“待重新核验引语”。这不自动改写用户之前导出的独立 Markdown 文件；应重新导出取得当前状态，手写笔记保留。直接 SQL 写正文绕过 ORM 不属于支持的正文变更入口。

真实采集第二轮发现历史 ResearchGap.evidence_article_ids 是 Text JSON，而非 ORM list，补全时触发 TypeError；补修解析逻辑已加入，`personal-trial-2-console.log` 保留原失败。最终交付前应重跑同批采集与引用消费者验收，不能把该轮笼统记为完整成功。
