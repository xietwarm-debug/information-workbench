"""
rules.py —— 规则初筛（尽量在花 AI 费用之前把垃圾挡掉）

任务书 §12 要求：重复条目 / 导航页 / 空内容 / 广告营销 / 无实际信息的更新 / 明显不相关内容。
这些判断都必须是可解释的规则，命中原因要写入 article.processing_status 与日志。
"""
from __future__ import annotations

import re

NAV_TITLES = {"home", "homepage", "index", "news", "press", "press releases", "media",
              "首页", "新闻", "新闻中心", "资讯", "公告", "更多", "查看更多", "登录", "注册"}
AD_MARKERS = ["sponsored", "advertisement", "promo code", "buy now", "discount code",
              "广告", "推广", "优惠券", "限时特惠", "点击购买"]
EVENT_ONLY = re.compile(r"^(webinar|conference|event|workshop|summit|register now|"
                        r"线上研讨会|会议预告|报名)", re.I)
LOW_VALUE_TITLE = re.compile(r"^(weekly digest|newsletter|roundup|每日速递|每周精选|本周要闻)$", re.I)


def prefilter(title: str, content: str, summary: str, url: str) -> tuple[bool, str | None]:
    """返回 (是否保留, 丢弃原因)

    注意："正文过短" 不直接丢弃 —— 一手信息常只剩标题+链接（正文需另抓或需登录），
    任务书要求保留并明确标注正文缺失。因此短内容只在**标题也是垃圾**时才丢弃。
    """
    t = (title or "").strip()
    c = (content or "").strip()
    s = (summary or "").strip()
    if not t:
        return False, "无标题"
    if t.lower() in NAV_TITLES:
        return False, "导航/栏目页标题"
    if len(t) <= 2:
        return False, "标题过短"
    body_len = len(c) or len(s)
    low = (t + " " + c[:800]).lower()
    for m in AD_MARKERS:
        if m in low:
            return False, "广告/营销内容（%s）" % m
    if re.search(r"(404|not found|页面不存在|访问出错)", t, re.I) and body_len < 300:
        return False, "错误页"
    if body_len < 20 and len(t) < 8:
        return False, "标题与内容都过于稀疏"
    if EVENT_ONLY.match(t) and body_len < 400:
        return False, "活动预告类短内容"
    if LOW_VALUE_TITLE.match(t.strip()) and body_len < 600:
        return False, "聚合速递类低信息密度内容"
    return True, None
