"""
test_quality.py —— v0.2.1 核心正确性测试

覆盖任务书 §17「必须通过」中的关键项：
- 时间模型：跨日/跨月/跨年/UTC/未来日期/未知日期/历史补采
- 简报窗口：指定历史日期时不得混入之后发布的信息
- 价值分层：未分析（U）不得被当成重要信息；首页门槛与配额生效
- 分类：不再简单继承机构领域（规则能从内容判定）
- 语言识别：不默认 en；记录方法/置信度
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.quality import lang as lang_mod
from app.quality import time_model, value


# ---------------------------------------------------------------- 时间模型
def test_time_state_unknown_and_future():
    now = datetime(2026, 11, 27, 12, tzinfo=timezone.utc)
    st, why = time_model.compute_time_state(published_at=None, collected_at=now, now=now)
    assert st == "UNKNOWN_DATE" and "未提供" in why
    fut = now + timedelta(days=3)
    st, why = time_model.compute_time_state(published_at=fut, collected_at=now,
                                           ingested_at=now, now=now)
    assert st == "FUTURE_DATE"


def test_time_state_backfill_vs_new():
    now = datetime(2026, 11, 27, 12, tzinfo=timezone.utc)
    # 入库时发布时间已过去 5 天 → 历史补采
    st, _ = time_model.compute_time_state(published_at=now - timedelta(days=5),
                                         collected_at=now, ingested_at=now, now=now)
    assert st == "BACKFILL"
    # 1 小时前发布 → NEW
    st, _ = time_model.compute_time_state(published_at=now - timedelta(hours=1),
                                         collected_at=now, ingested_at=now, now=now)
    assert st == "NEW"


def test_time_state_updated():
    now = datetime(2026, 11, 27, 12, tzinfo=timezone.utc)
    st, _ = time_model.compute_time_state(published_at=now - timedelta(days=2),
                                         updated_at=now - timedelta(hours=2),
                                         collected_at=now, ingested_at=now - timedelta(days=2),
                                         now=now)
    assert st == "UPDATED"


def test_brief_window_uses_given_day_not_now():
    start, end, day = time_model.brief_window("2026-03-05", "Asia/Shanghai")
    assert day == "2026-03-05"
    # 上海 2026-03-05 00:00 = UTC 2026-03-04 16:00
    assert start == datetime(2026, 3, 4, 16, tzinfo=timezone.utc)
    assert end == datetime(2026, 3, 5, 16, tzinfo=timezone.utc)
    # 跨月
    s2, e2, d2 = time_model.brief_window("2026-01-31", "Asia/Shanghai")
    assert d2 == "2026-01-31" and (e2 - s2) == timedelta(hours=24)
    # 跨年
    s3, e3, d3 = time_model.brief_window("2025-12-31", "Asia/Shanghai")
    assert d3 == "2025-12-31" and e3.date().isoformat() == "2025-12-31"


def test_brief_window_other_timezone():
    s_utc, e_utc, _ = time_model.brief_window("2026-06-01", "UTC")
    assert s_utc == datetime(2026, 6, 1, 0, tzinfo=timezone.utc)
    s_tokyo, _, _ = time_model.brief_window("2026-06-01", "Asia/Tokyo")
    assert s_tokyo == datetime(2026, 5, 31, 15, tzinfo=timezone.utc)


# ---------------------------------------------------------------- 语言识别
def test_language_not_default_english():
    fr = lang_mod.detect("Le gouvernement a annoncé une nouvelle politique pour les entreprises "
                         "et les travailleurs dans le cadre du budget de l'année prochaine.")
    assert fr.lang == "fr" and fr.confidence >= 0.5 and fr.method in ("stopwords", "script")
    unknown = lang_mod.detect("xq")          # 太短无法判定
    assert unknown.lang is None and unknown.method == "unknown"


def test_language_scripts_and_method():
    zh = lang_mod.detect("国家统计局今日发布前三季度国民经济运行数据，工业增加值同比增长百分之五。")
    assert zh.lang == "zh" and zh.method == "script"
    ja = lang_mod.detect("環境省は本日、新たな気候変動対策について発表しました。")
    assert ja.lang == "ja"
    ru = lang_mod.detect("Центральный банк объявил о повышении ключевой ставки на заседании.")
    assert ru.lang == "ru"
    es = lang_mod.detect("El gobierno anunció nuevas medidas para las empresas y los trabajadores "
                         "en el marco del presupuesto del próximo año.")
    assert es.lang == "es"


# ---------------------------------------------------------------- 分类（不继承机构领域）
def test_domain_from_content_not_publisher():
    # MIT 发布的是医学研究 → 内容领域应是生命科学，而不是"教育"
    dom, sec, method, conf, tags = value.infer_domain(
        "Antibiotic resistance mechanism found in clinical isolates",
        "Researchers report a new protein mechanism in patient samples; the clinical trial "
        "showed efficacy against drug-resistant bacteria.",
        publisher_domain="教育与社会发展", channel_domain="教育与社会发展")
    assert dom == "生命科学与医疗健康" and method == "content"


def test_domain_inherited_flag_when_no_signal():
    dom, sec, method, conf, tags = value.infer_domain("Notice", "",
                                                      publisher_domain="教育与社会发展",
                                                      channel_domain="教育与社会发展")
    assert dom == "教育与社会发展" and method == "inherited" and conf <= 0.3


def test_content_kind_detection():
    kind, _ = value.detect_content_kind(
        "ECB raises interest rates by 25 basis points",
        "The Governing Council decided to raise the key interest rates; inflation remains high.")
    assert kind in ("MAJOR_EVENT", "POLICY", "ECON_DATA")
    kind, _ = value.detect_content_kind(
        "Occurrence download dataset released",
        "This dataset provides occurrence records; dataset metadata and DOI are available.",
        collector="api:datacite")
    assert kind == "DATASET"


# ---------------------------------------------------------------- 价值分层与首页门槛
def _cand(**kw):
    base = {
        "article_id": 1, "pub_id": "P1", "publisher": "Test", "primary_domain": "政治、政策与法律",
        "value_tier": "A", "global_importance": 70.0, "confidence": 0.7, "completeness": 60.0,
        "time_state": "NEW", "published_at": "2026-11-27T02:00:00+00:00", "relation_group": None,
        "duplicate_of": None, "title": "t", "title_zh": None,
    }
    base.update(kw)
    return base


def test_homepage_gate_rejects_unknown_and_backfill():
    cands = [_cand(article_id=1, value_tier="U"),
             _cand(article_id=2, time_state="BACKFILL"),
             _cand(article_id=3, value_tier="A")]
    g = value.homepage_gate(cands)
    ids = [c["article_id"] for c in g["selected"]]
    assert ids == [3]
    assert any(p["article_id"] == 1 for p in g["pending"])       # U → 待判断，不算重要
    assert any(x["article_id"] == 2 for x in g["rejected"])      # 补采不进首页


def test_homepage_gate_thresholds_and_quota():
    # 重要性不足
    g = value.homepage_gate([_cand(article_id=1, global_importance=50.0)])
    assert g["selected"] == [] and g["stats"]["empty_reason"]
    # 置信度不足
    g = value.homepage_gate([_cand(article_id=1, confidence=0.2)])
    assert g["selected"] == []
    # 同机构上限 2 条
    cands = [_cand(article_id=i, pub_id="Psame") for i in range(1, 5)]
    g = value.homepage_gate(cands)
    assert len(g["selected"]) == value.HOMEPAGE_PER_PUBLISHER
    # 同领域上限 3 条
    cands = [_cand(article_id=i, pub_id="P%d" % i, primary_domain="政治、政策与法律")
             for i in range(1, 8)]
    g = value.homepage_gate(cands)
    assert len(g["selected"]) == value.HOMEPAGE_PER_DOMAIN


def test_homepage_gate_merges_relation_group():
    cands = [_cand(article_id=1, pub_id="Pa", relation_group="G1"),
             _cand(article_id=2, pub_id="Pb", relation_group="G1")]
    g = value.homepage_gate(cands)
    assert len(g["selected"]) == 1
    assert any("同一事件" in x["reason"] for x in g["rejected"])


def test_paper_capped_at_b_not_homepage():
    a = value.assess(title="A preprint on protein folding", body="doi 10.1101/2024.01.01 "
                     "preprint abstract; peer-reviewed version available. " * 20,
                     published_at=datetime.now(timezone.utc) - timedelta(hours=2),
                     time_state="NEW", source_tier="L1", publisher_type="科研机构",
                     publisher_score=90, collector="api:arxiv")
    assert a.content_kind == "PAPER"
    assert a.value_tier in ("B", "C")   # 不天然进首页


def test_high_value_policy_can_be_s():
    a = value.assess(
        title="Government announces nationwide ban on new petrol car sales from 2030",
        body=("The government decided to approve a nationwide ban; the policy will take effect in "
              "2030 and applies to all manufacturers. 100% of new sales must be electric. "
              "The measure was signed into law today.") * 8,
        published_at=datetime.now(timezone.utc) - timedelta(hours=1), time_state="NEW",
        source_tier="L1", publisher_type="政府部门", publisher_score=95, collector="rss")
    assert a.content_kind in ("POLICY", "MAJOR_EVENT")
    assert a.value_tier in ("S", "A")
    assert a.confidence >= 0.5
