"""
registry_build.py — 把实测记录（records/*.jsonl）转成 v0.6 来源登记表。

输出：
  docs/v0.6/source_engineering/07_VALIDATED_EXPERIMENTAL_SOURCES.json
  docs/v0.6/source_engineering/08_VALIDATED_EXPERIMENTAL_SOURCES.csv

设计要点（Stage E）：
  * 六层身份全部由**可复算的规则**生成，人工输入只保留必要的机构/分组覆盖表；
  * 引入 publisher_role（primary/index/aggregator/mirror/syndication/republisher），
    让"独立性计数"可以显式排除索引与镜像，避免来源扩充污染弱信号；
  * 质量六维分和状态迁移都从探测证据推导，未通过则不升级状态；
  * 单次探测永远不会得到 status=active，也不会得到 probe.lts_stable=true。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .registry import (
    QUALITY_WEIGHTS,
    host_of,
    make_id,
    normalize_url,
    organization_id_for,
    publisher_id_for,
    quality_score,
    registrable_domain,
    source_group_id_for,
    source_id_for,
    channel_id_for,
)

# ---------------------------------------------------------------------------
# 人工覆盖表（可审计、可复算）
# ---------------------------------------------------------------------------

# 机构 → 规范域名（用于 organization_id 稳定性；不写则回落到端点域名）
ORGANIZATION_DOMAINS = {
    "OpenAI": "openai.com",
    "Anthropic": "anthropic.com",
    "Google DeepMind": "deepmind.google",
    "Google": "google.com",
    "Microsoft": "microsoft.com",
    "Microsoft Research": "microsoft.com",
    "Meta": "meta.com",
    "Hugging Face": "huggingface.co",
    "NVIDIA": "nvidia.com",
    "IEEE": "ieee.org",
    "IEEE Spectrum": "spectrum.ieee.org",
    "GitHub": "github.com",
    "Y Combinator": "ycombinator.com",
    "Hacker News": "news.ycombinator.com",
    "Stack Exchange": "stackexchange.com",
    "Stack Overflow": "stackoverflow.com",
    "机器之心": "jiqizhixin.com",
    "中国信息通信研究院": "caict.ac.cn",
    "Papers with Code": "paperswithcode.com",
    "Cornell University": "cornell.edu",
    "Cold Spring Harbor Laboratory": "cshl.edu",
    "Crossref": "crossref.org",
    "OurResearch": "ourresearch.org",
    "OpenAlex": "openalex.org",
    "Allen Institute for AI": "allenai.org",
    "Semantic Scholar": "semanticscholar.org",
    "US National Library of Medicine": "nlm.nih.gov",
    "NCBI": "ncbi.nlm.nih.gov",
    "EMBL-EBI": "ebi.ac.uk",
    "Europe PMC": "europepmc.org",
    "DOAJ": "doaj.org",
    "Schloss Dagstuhl": "dagstuhl.de",
    "dblp": "dblp.org",
    "OpenReview": "openreview.net",
    "CERN": "cern.ch",
    "Zenodo": "zenodo.org",
    "Figshare": "figshare.com",
    "Dryad": "datadryad.org",
    "CNRS": "cnrs.fr",
    "HAL": "archives-ouvertes.fr",
    "OpenAIRE": "openaire.eu",
    "Harvard University": "harvard.edu",
    "Harvard Dataverse": "dataverse.harvard.edu",
    "Springer Nature": "springernature.com",
    "Nature": "nature.com",
    "AAAS": "aaas.org",
    "Science": "science.org",
    "US National Academy of Sciences": "nas.edu",
    "PNAS": "pnas.org",
    "Elsevier": "elsevier.com",
    "Cell Press": "cell.com",
    "Massachusetts Medical Society": "mms.org",
    "NEJM": "nejm.org",
    "British Medical Association": "bma.org.uk",
    "The BMJ": "bmj.com",
    "中国科学院文献情报中心": "las.cas.cn",
    "Federal Reserve System": "federalreserve.gov",
    "Federal Reserve Board": "federalreserve.gov",
    "US Bureau of Labor Statistics": "bls.gov",
    "BLS": "bls.gov",
    "European Central Bank": "ecb.europa.eu",
    "European Commission": "ec.europa.eu",
    "Eurostat": "eurostat.ec.europa.eu",
    "World Bank Group": "worldbank.org",
    "World Bank": "worldbank.org",
    "International Monetary Fund": "imf.org",
    "IMF": "imf.org",
    "OECD": "oecd.org",
    "US Census Bureau": "census.gov",
    "UK Office for National Statistics": "ons.gov.uk",
    "ONS": "ons.gov.uk",
    "Federal Reserve Bank of St. Louis": "stlouisfed.org",
    "FRED": "fred.stlouisfed.org",
    "中国人民银行": "pbc.gov.cn",
    "国家统计局": "stats.gov.cn",
    "中华人民共和国财政部": "mof.gov.cn",
    "财政部": "mof.gov.cn",
    "中华人民共和国海关总署": "customs.gov.cn",
    "海关总署": "customs.gov.cn",
    "国家外汇管理局": "safe.gov.cn",
    "中华人民共和国商务部": "mofcom.gov.cn",
    "商务部": "mofcom.gov.cn",
    "国家发展和改革委员会": "ndrc.gov.cn",
    "国家发展改革委": "ndrc.gov.cn",
    "United Nations": "un.org",
    "UN News": "news.un.org",
    "World Trade Organization": "wto.org",
    "WTO": "wto.org",
    "国务院": "gov.cn",
    "中国政府网": "gov.cn",
    "工业和信息化部": "miit.gov.cn",
    "工信部": "miit.gov.cn",
    "科学技术部": "most.gov.cn",
    "科技部": "most.gov.cn",
    "国家卫生健康委员会": "nhc.gov.cn",
    "国家卫健委": "nhc.gov.cn",
    "生态环境部": "mee.gov.cn",
    "国家能源局": "nea.gov.cn",
    "中国证券监督管理委员会": "csrc.gov.cn",
    "中国证监会": "csrc.gov.cn",
    "US National Archives": "archives.gov",
    "Federal Register": "federalregister.gov",
    "The White House": "whitehouse.gov",
    "White House": "whitehouse.gov",
    "UK Government": "gov.uk",
    "GOV.UK": "gov.uk",
    "European Union": "europa.eu",
    "EUR-Lex": "eur-lex.europa.eu",
    "IPCC": "ipcc.ch",
    "UNFCCC": "unfccc.int",
    "香港特别行政区政府": "gov.hk",
    "政府新闻处": "info.gov.hk",
    "Government of India": "gov.in",
    "PIB": "pib.gov.in",
    "US Securities and Exchange Commission": "sec.gov",
    "SEC EDGAR": "sec.gov",
    "深圳证券信息有限公司": "cninfo.com.cn",
    "巨潮资讯网": "cninfo.com.cn",
    "上海证券交易所": "sse.com.cn",
    "上交所": "sse.com.cn",
    "深圳证券交易所": "szse.cn",
    "深交所": "szse.cn",
    "香港交易所": "hkex.com.hk",
    "HKEXnews": "hkexnews.hk",
    "UK Companies House": "company-information.service.gov.uk",
    "Companies House": "company-information.service.gov.uk",
    "US Office of Personnel Management": "opm.gov",
    "USAJOBS": "usajobs.gov",
    "人力资源和社会保障部": "mohrss.gov.cn",
    "人社部": "mohrss.gov.cn",
    "Remotive": "remotive.com",
    "Arbeitnow": "arbeitnow.com",
    "NIST": "nist.gov",
    "Fraunhofer-Gesellschaft": "fraunhofer.de",
    "Fraunhofer": "fraunhofer.de",
    "ASME": "asme.org",
    "ISO": "iso.org",
    "中国工程院": "cae.cn",
    "NASA": "nasa.gov",
    "US Energy Information Administration": "eia.gov",
    "EIA": "eia.gov",
    "International Energy Agency": "iea.org",
    "IEA": "iea.org",
    "IRENA": "irena.org",
    "US Environmental Protection Agency": "epa.gov",
    "EPA": "epa.gov",
    "Global Change Data Lab": "ourworldindata.org",
    "Our World in Data": "ourworldindata.org",
    "Carbon Brief": "carbonbrief.org",
    "Ember": "ember-energy.org",
    "NOAA": "noaa.gov",
    "NCEI": "ncei.noaa.gov",
    "ECMWF": "ecmwf.int",
    "Copernicus CDS": "copernicus.eu",
    "European Environment Agency": "eea.europa.eu",
    "EEA": "eea.europa.eu",
    "Pew Research Center": "pewresearch.org",
    "UNHCR": "unhcr.org",
    "UN DESA Population Division": "population.un.org",
    "World Health Organization": "who.int",
    "WHO": "who.int",
    "US Centers for Disease Control and Prevention": "cdc.gov",
    "CDC": "cdc.gov",
    "US Food and Drug Administration": "fda.gov",
    "FDA": "fda.gov",
    "openFDA": "open.fda.gov",
    "ClinicalTrials.gov": "clinicaltrials.gov",
    "NHS England": "england.nhs.uk",
    "European Medicines Agency": "ema.europa.eu",
    "EMA": "ema.europa.eu",
    "国家药品监督管理局": "nmpa.gov.cn",
    "NMPA": "nmpa.gov.cn",
    "中国疾病预防控制中心": "chinacdc.cn",
    "中国疾控中心": "chinacdc.cn",
    "LinkedIn": "linkedin.com",
    "CNKI": "cnki.net",
    "中国知网": "cnki.net",
    "万得信息": "wind.com.cn",
    "Wind": "wind.com.cn",
}

# 发布主体角色：决定是否可计入"独立信源"
PUBLISHER_ROLES = {
    # 一手发布者（可计入独立信源）
    "primary": [
        "openai_news_rss", "anthropic_news_html", "deepmind_blog_rss", "google_ai_blog_rss",
        "msr_blog_rss", "meta_ai_blog_rss", "hf_blog_rss", "nvidia_blog_rss",
        "arxiv_cs_ai_rss", "arxiv_cs_lg_rss", "arxiv_api_xml", "arxiv_pdf_sample",
        "biorxiv_api", "medrxiv_api",
        "nature_rss", "science_rss", "pnas_rss", "cell_current_rss", "nejm_current_rss",
        "lancet_current_rss", "bmj_recent_rss", "chinaxiv_html",
        "fed_press_all_rss", "fed_press_monetary_rss", "bls_latest_rss", "ecb_press_rss",
        "pbc_html", "stats_gov_cn_html", "stats_gov_cn_calendar", "mof_cn_html",
        "customs_cn_html", "safe_cn_html", "mofcom_html", "ndrc_html",
        "gov_cn_policy_html", "gov_cn_policyku_html", "miit_html", "most_html",
        "nhc_html", "mee_html", "nea_html", "csrc_html",
        "federalregister_api", "federalregister_rss", "whitehouse_feed",
        "govuk_announcements_atom", "govuk_search_api", "govuk_sitemap", "ec_presscorner_rss",
        "eurolex_ai_act_pdf", "ipcc_feed", "unfccc_news_html", "info_gov_hk_html",
        "pib_india_rss", "un_news_rss", "wto_news_rss",
        "sec_submissions_api", "sec_current_8k_atom", "sec_daily_index_html",
        "sec_fulltext_search_api", "cninfo_disclosure", "sse_announcement",
        "szse_announcement", "hkexnews_index", "companieshouse_api_nokey",
        "greenhouse_anthropic", "greenhouse_openai", "hn_hiring_algolia",
        "usajobs_api", "mohrss_html", "remotive_api", "arbeitnow_api",
        "nist_news_rss", "fraunhofer_rss", "asme_news_html", "iso_news_html",
        "cae_cn_html", "nasa_breaking_rss", "nasa_apod_api", "cern_news_rss",
        "eia_press_rss", "eia_api_v2_nokey", "iea_news_rss", "irena_news_html",
        "epa_news_html", "carbonbrief_rss", "ember_insights_html", "noaa_ncei_news",
        "copernicus_cds_api", "eea_newsroom",
        "us_census_api", "ons_api_json", "unhcr_api", "un_population_api",
        "worldbank_api_json", "imf_datamapper_api", "oecd_sdmx_api", "eurostat_api_json",
        "fred_releases_rss", "bls_release_calendar", "pew_research_feed", "ourworldindata_atom",
        "who_news_rss", "who_gho_api", "cdc_newsroom_rss", "cdc_data_api", "fda_press_rss",
        "openfda_api", "clinicaltrials_v2_api", "nhs_england_feed", "ema_news_html",
        "nmpa_html", "chinacdc_html",
        "imf_newsletter_email", "oecd_newsletter_email",
    ],
    # 元数据索引/聚合器：可作发现通道，但不得计入事件独立信源
    "index": [
        "crossref_api", "openalex_api", "semanticscholar_api", "pubmed_esearch",
        "europepmc_api", "doaj_api", "dblp_api", "openreview_api", "zenodo_api",
        "figshare_api", "dryad_api", "hal_api", "openaire_api", "dataverse_harvard_api",
        "paperswithcode_api", "hf_daily_papers_api", "github_repo_search_api",
        "hn_topstories_api", "stackexchange_so_api", "ieee_spectrum_rss",
    ],
    # 代码仓库/发行渠道（一手工程事实，但不等同论文）
    "republisher": [
        "github_releases_atom", "jiqizhixin_rss", "caict_html",
    ],
    "manual": ["linkedin_jobs_manual", "cnki_manual", "wind_manual"],
}

# 明确的独立性分组（同一材料流 / 同一机构多入口）
GROUP_ASSIGNMENTS = {
    "arxiv": ["arxiv_cs_ai_rss", "arxiv_cs_lg_rss", "arxiv_api_xml", "arxiv_pdf_sample"],
    "fed_press": ["fed_press_all_rss", "fed_press_monetary_rss"],
    "gov_cn_policy": ["gov_cn_policy_html", "gov_cn_policyku_html"],
    "govuk": ["govuk_announcements_atom", "govuk_search_api", "govuk_sitemap"],
    "sec_edgar": ["sec_submissions_api", "sec_current_8k_atom", "sec_daily_index_html",
                  "sec_fulltext_search_api"],
    "nasa": ["nasa_breaking_rss", "nasa_apod_api"],
    "bls": ["bls_latest_rss", "bls_release_calendar"],
    "stats_cn": ["stats_gov_cn_html", "stats_gov_cn_calendar"],
    "hf": ["hf_blog_rss", "hf_daily_papers_api", "github_releases_atom"],
}

GROUP_REASON_BY_KEY = {
    "arxiv": "same_org_multi_channel",
    "fed_press": "same_org_multi_channel",
    "gov_cn_policy": "same_org_multi_channel",
    "govuk": "same_org_multi_channel",
    "sec_edgar": "same_org_multi_channel",
    "nasa": "same_org_multi_channel",
    "bls": "same_org_multi_channel",
    "stats_cn": "same_org_multi_channel",
    "hf": "code_repo_and_project_site",
}

AUTHORITY_BY_CATEGORY = {
    "gov_policy": 0.95,
    "macro_econ": 0.9,
    "research": 0.9,
    "health": 0.9,
    "listed_filings": 0.95,
    "energy_env": 0.85,
    "social_pop": 0.85,
    "engineering": 0.85,
    "ai_compute": 0.8,
    "jobs_demand": 0.7,
    "other": 0.5,
}

AUTHORITY_BY_TLD = {"gov": 0.05, "mil": 0.05, "edu": 0.03, "int": 0.05}


def _id_map() -> dict[str, str]:
    role_of: dict[str, str] = {}
    for role, ids in PUBLISHER_ROLES.items():
        for cid in ids:
            role_of[cid] = role
    return role_of


OBSERVED_TO_KIND = {
    "rss": "rss", "atom": "atom", "rdf": "rss",
    "json": "json_api", "pdf": "pdf_doc", "csv": "open_data",
    "html": "html_list", "xml_other": "xml_api",
}


def _reconcile_kind(declared: str, observed: str, parse_kind: str | None) -> tuple[str, str | None]:
    """
    声明接入方式与实测格式对不上时，以**实测**为准，并返回说明。
    原则：登记表不得保留已被证伪的接入声明（否则下游会按错误方式接入）。
    """
    if declared == "manual_only":
        return declared, None
    if observed in ("", "not_probed", "unknown", "binary", "text", "empty", None):
        return declared, None
    if observed == "xml_other" and parse_kind == "sitemap":
        return "sitemap", None
    # 声明为结构化接口，实测却是网页 → 按网页登记
    if declared in ("json_api", "xml_api", "rss", "atom", "pdf_doc") and observed in ("html",):
        return "html_list", "declared=%s_observed=html" % declared
    if declared in ("json_api", "xml_api") and observed in ("rss", "atom", "rdf"):
        return observed.replace("rdf", "rss"), "declared=%s_observed=%s" % (declared, observed)
    if declared in ("rss", "atom") and observed in ("rss", "atom", "rdf"):
        return observed.replace("rdf", "rss"), None
    if declared in ("html_list", "html_detail", "js_render") and observed in ("json",):
        return "json_api", "declared=%s_observed=json" % declared
    if declared == "pdf_doc" and observed != "pdf":
        return OBSERVED_TO_KIND.get(observed, declared), "declared=pdf_doc_observed=%s" % observed
    if declared in ("json_api",) and observed == "json":
        return "json_api", None
    if declared != OBSERVED_TO_KIND.get(observed, declared):
        return OBSERVED_TO_KIND.get(observed, declared), "declared=%s_observed=%s" % (declared, observed)
    return declared, None


def _group_of(cid: str) -> tuple[str, str]:
    for key, ids in GROUP_ASSIGNMENTS.items():
        if cid in ids:
            return "grp:" + key, GROUP_REASON_BY_KEY.get(key, "same_org_multi_channel")
    return "self", "single"


def build(candidates_path: str | Path, records_path: str | Path) -> dict:
    cands = json.loads(Path(candidates_path).read_text(encoding="utf-8"))["sources"]
    recs: dict[str, dict] = {}
    for line in Path(records_path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        recs[r.get("candidate_id")] = r

    role_of = _id_map()
    now = datetime.now(timezone.utc).isoformat()
    sources: list[dict] = []
    excluded: list[dict] = []

    for c in cands:
        cid = c["candidate_id"]
        rec = recs.get(cid) or {}
        lv = rec.get("levels") or {}
        org_name = c.get("organization") or c.get("publisher") or cid
        pub_name = c.get("publisher") or org_name

        org_domain = ORGANIZATION_DOMAINS.get(org_name) or registrable_domain(host_of(c["endpoint"]))
        pub_domain = registrable_domain(host_of(c["endpoint"])) or org_domain

        organization_id = organization_id_for(org_name, "https://" + org_domain if org_domain else "")
        publisher_id = publisher_id_for(pub_name, "https://" + pub_domain if pub_domain else "")
        source_id = source_id_for(c["endpoint"])
        channel_id = channel_id_for(source_id, c.get("channel") or cid)
        group_key, group_reason = _group_of(cid)
        if group_key == "self":
            source_group_id = source_id
        else:
            source_group_id = source_group_id_for(group_key, org_name)

        role = role_of.get(cid, "primary")
        probe = rec.get("request") or {}
        detect = rec.get("detect") or {}
        robots = rec.get("robots") or {}
        detail = rec.get("detail") or {}
        date_block = detail.get("date") or {}
        parse = rec.get("parse") or {}

        http_status = probe.get("status")
        sample_obtained = bool(lv.get("sample_obtained"))
        sample_parsed = bool(lv.get("sample_parsed"))
        policy_blocked = bool(rec.get("policy_blocked"))

        # ---- 接入方式以实测为准（声明被证伪时的治理动作）----
        kind_final, kind_note = _reconcile_kind(
            c["endpoint_kind"], detect.get("format") or "", parse.get("kind"))

        # ---- 状态：只按证据升级 ----
        if policy_blocked:
            status = "suspended"
        elif http_status and 400 <= http_status < 500 and http_status not in (429,):
            status = "dead" if http_status in (404, 410) else "degraded"
        elif not sample_obtained:
            status = "probed"
        elif sample_parsed:
            status = "verified"
        else:
            status = "degraded"

        # ---- 质量六维 ----
        access = 0.0
        if lv.get("endpoint_reachable"):
            access = 0.85
            if rec.get("auth_probe", {}).get("requires_auth"):
                access = 0.35
            if detect.get("format") in ("rss", "atom", "json"):
                access = min(1.0, access + 0.15)
            if kind_final == "js_render":
                access = min(access, 0.45)
        metadata = 0.0
        if parse.get("kind") == "feed":
            cov = parse.get("date_field_coverage") or {}
            ccov = parse.get("content_field_coverage") or {}
            metadata = round(min(1.0, 0.5 * float(cov.get("with_any_date") or 0)
                                 + 0.35 * float(ccov.get("with_link") or 0)
                                 + 0.15 * float(ccov.get("with_author") or 0)), 3)
        elif parse.get("kind") == "json":
            cov = (parse.get("record_array") or {}).get("coverage") or {}
            metadata = round(min(1.0, 0.4 * float(cov.get("title") or 0)
                                 + 0.4 * float(cov.get("date") or 0)
                                 + 0.2 * float(cov.get("url") or 0)), 3)
        elif parse.get("kind") in ("html", "pdf"):
            dscore = 1.0 if date_block.get("date") else 0.0
            tscore = 1.0 if (detail.get("text_chars") or 0) >= 300 else 0.0
            metadata = round(0.5 * dscore + 0.5 * tscore, 3)
        freshness = 0.5
        if parse.get("kind") == "feed":
            freshness = 0.9 if (parse.get("entry_count") or 0) >= 10 else 0.6
        authority = AUTHORITY_BY_CATEGORY.get(c.get("domain_category"), 0.5)
        tld = (org_domain.split(".")[-1] if org_domain else "")
        authority = min(1.0, authority + AUTHORITY_BY_TLD.get(tld, 0.0))
        # 单次探测无法证明稳定性：上限 0.5，并在说明里标注
        stability = 0.5 if sample_parsed else (0.25 if sample_obtained else 0.0)
        legal = {"allowed": 0.9, "unavailable": 0.6, "unknown": 0.4,
                 "not-applicable": 0.5, "disallowed": 0.0}.get(robots.get("status") or "unknown", 0.4)
        dims = {"access": access, "metadata": metadata, "freshness": freshness,
                "authority": authority, "stability": stability, "legal": legal}
        score, tier = quality_score(dims)

        # ---- 排除清单（只能人工使用的来源） ----
        if kind_final == "manual_only" or status == "suspended":
            excluded.append({
                "candidate_id": cid,
                "organization": org_name,
                "endpoint": c["endpoint"],
                "reason": ("tos_prohibits" if kind_final == "manual_only"
                           else "robots_disallow" if policy_blocked else "no_public_endpoint"),
                "detail": c.get("access_note") or rec.get("failure", {}).get("reason") or "",
                "evidence_urls": c.get("evidence_urls") or [],
            })

        item = {
            "source_id": source_id,
            "organization_id": organization_id,
            "publisher_id": publisher_id,
            "channel_id": channel_id,
            "source_group_id": source_group_id,
            "independence_key": organization_id if role == "primary" else source_group_id,
            "publisher_role": role,
            "group_reason": group_reason,
            "display_name": c["display_name"],
            "organization_name": org_name,
            "publisher_name": pub_name,
            "country": c.get("country") or "GLOBAL",
            "languages": c.get("languages") or ["en"],
            "domain_category": c.get("domain_category") or "other",
            "endpoint": c["endpoint"],
            "endpoint_kind": kind_final,
            "observed_format": detect.get("format") or "not_probed",
            "access_mode": ("manual" if kind_final == "manual_only"
                            else "blocked" if policy_blocked
                            else "free_key" if rec.get("auth_probe", {}).get("requires_auth")
                            else "open" if lv.get("endpoint_reachable") else "unknown"),
            "auth_notes": c.get("access_note") or "",
            "rate_policy": {
                "min_interval_s": 2.0,
                "recommended_poll": ("on_release_calendar" if c["endpoint_kind"] == "calendar"
                                     else "24h" if kind_final in ("html_list", "html_detail")
                                     else "1h" if kind_final in ("rss", "atom", "json_api")
                                     else "24h"),
                "honors_robots": True,
                "etag_supported": bool(probe.get("etag")),
                "last_modified_supported": bool(probe.get("last_modified")),
            },
            "legal": {
                "robots_status": robots.get("status") or "unknown",
                "terms_url": (c.get("evidence_urls") or [None])[0],
                "license": ("gov_open_data" if c.get("domain_category") in ("gov_policy",)
                            else "all_rights_reserved_metadata_only"
                            if c.get("domain_category") in ("research", "ai_compute")
                            else "unknown"),
                "notes": c.get("access_note") or "",
            },
            "status": status,
            "status_changed_at": rec.get("tested_at") or now,
            "probe": {
                "tested_at": rec.get("tested_at") or now,
                "http_status": http_status,
                "official_entry_reachable": bool(lv.get("official_entry_reachable")),
                "endpoint_reachable": bool(lv.get("endpoint_reachable")),
                "sample_obtained": sample_obtained,
                "sample_parsed": sample_parsed,
                "lts_stable": None,
                "sample_count": (parse.get("entry_count") if parse.get("kind") == "feed"
                                 else (parse.get("record_array") or {}).get("count")
                                 if parse.get("kind") == "json"
                                 else parse.get("list_link_count") if parse.get("kind") == "html" else None),
                "text_chars": detail.get("text_chars"),
                "date_available": bool(date_block.get("date")),
                "elapsed_ms": probe.get("elapsed_ms"),
                "bytes": probe.get("bytes_received"),
                "failure_stage": (rec.get("failure") or {}).get("stage"),
                "failure_reason": (rec.get("failure") or {}).get("reason"),
            },
            "quality": dict(dims, score=score, tier=tier),
            "adapter": {
                "name": {"rss": "feed_default", "atom": "feed_default", "json_api": "json_generic",
                         "xml_api": "feed_default", "sitemap": "sitemap_default",
                         "html_list": "html_trafilatura", "html_detail": "html_trafilatura",
                         "pdf_doc": "pdf_pymupdf", "js_render": "playwright_render",
                         "calendar": "html_trafilatura", "open_data": "json_generic",
                         "email": "manual", "manual_only": "manual"}.get(kind_final, "html_trafilatura"),
                "config": {"user_agent": "InformationWorkbenchSourceResearch/0.6"},
                "degradation_path": ("feed_to_sitemap" if kind_final in ("rss", "atom")
                                     else "js_to_api" if kind_final == "js_render"
                                     else "none"),
            },
            "verification": {
                "method": ("manual_browse" if kind_final == "manual_only"
                           else "live_probe" if lv.get("endpoint_reachable")
                           else "unverified"),
                "verified_at": rec.get("tested_at") or now,
                "verified_by": "se_v06.cli benchmark run1 (single-shot)",
                "evidence_refs": ["research/v0.6/source_engineering/records/bench_run1.jsonl"],
                "needs_manual_review": (not sample_parsed) or bool(kind_note),
                "review_reason": ((rec.get("failure") or {}).get("reason") or
                                  ("样本未解析通过" if not sample_parsed else "") or (("接入方式声明被实测修正：%s" % kind_note) if kind_note else "")),
            },
            "evidence": c.get("evidence_urls") or [],
            "notes": ("publisher_role=%s；单次探测，未验证长期稳定" % role) + (("；接入方式按实测修正(%s)" % kind_note) if kind_note else ""),
        }
        if role != "primary":
            # 通过 notes 暴露角色，schema 不改（保持兼容）
            item["notes"] += "；角色为索引/转发，不参与事件独立信源计数"
        sources.append(item)

    out = {
        "registry_version": "v0.6.0-research",
        "generated_at": now,
        "generator": "se_v06.registry_build from records/bench_run1.jsonl",
        "notes": ("实验性登记表：全部状态由 2026-11-29 单次程序化探测推导，"
                  "lts_stable 一律为 null（单次探测不能证明长期稳定）。"
                  "organization_id/publisher_id/source_group_id 由可复算规则生成。"),
        "sources": sources,
        "excluded": excluded,
    }
    return out


def to_csv(registry: dict, path: str | Path) -> None:
    import csv

    cols = ["source_id", "organization_id", "publisher_id", "channel_id", "source_group_id",
            "independence_key", "publisher_role", "group_reason", "display_name", "organization_name",
            "publisher_name", "country", "languages", "domain_category", "endpoint",
            "endpoint_kind", "observed_format", "access_mode", "status",
            "probe_http_status", "probe_sample_obtained", "probe_sample_parsed",
            "probe_text_chars", "probe_date_available", "quality_score", "quality_tier",
            "needs_manual_review", "evidence_urls", "notes"]
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for s in registry["sources"]:
            p = s.get("probe") or {}
            q = s.get("quality") or {}
            w.writerow([
                s["source_id"], s["organization_id"], s["publisher_id"], s.get("channel_id", ""),
                s.get("source_group_id", ""), s.get("independence_key", ""),
                s.get("publisher_role", ""), s.get("group_reason", ""),
                s["display_name"], s["organization_name"], s["publisher_name"], s["country"],
                ";".join(s.get("languages") or []), s["domain_category"], s["endpoint"],
                s["endpoint_kind"], s.get("observed_format", ""), s.get("access_mode", ""),
                s["status"], p.get("http_status"), p.get("sample_obtained"), p.get("sample_parsed"),
                p.get("text_chars"), p.get("date_available"), q.get("score"), q.get("tier"),
                (s.get("verification") or {}).get("needs_manual_review"),
                ";".join(s.get("evidence") or []), s.get("notes", ""),
            ])


if __name__ == "__main__":
    base = Path(__file__).resolve().parents[3]
    reg = build(base / "sources" / "candidates_v06.json", base / "records" / "bench_run1.jsonl")
    out = base.parents[1] / "docs" / "v0.6" / "source_engineering"
    out.mkdir(parents=True, exist_ok=True)
    (out / "07_VALIDATED_EXPERIMENTAL_SOURCES.json").write_text(
        json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")
    to_csv(reg, out / "08_VALIDATED_EXPERIMENTAL_SOURCES.csv")
    print("sources=%d excluded=%d" % (len(reg["sources"]), len(reg["excluded"])))
