"""
time_model.py —— 时间模型（任务书 §06）

严格区分 7 个时间：
  published_at       原始发布时间（未知就是 None）
  updated_at         最近更新时间
  first_seen_at      首次发现（feed/API 里第一次出现的时间）
  collected_at       采集时间
  ingested_at        首次入库时间（= articles.discovered_at）
  analyzed_at        AI 分析时间（在 article_analysis）
  scheduled_publish  预定发布日期（预印本/期刊"将于 X 日出版"）

时间状态（6 类）：
  NEW           当前窗口内实际发布
  UPDATED       历史内容发生实质更新
  BACKFILL      历史补采（首次入库时发布时间已明显早于采集时间）
  UNKNOWN_DATE  发布时间未知
  FUTURE_DATE   发布时间在未来
  DATE_CONFLICT 多来源时间不一致
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

TIME_STATES = {
    "NEW": "当前时间窗口内实际发布",
    "UPDATED": "历史内容发生实质更新",
    "BACKFILL": "历史补采（入库时已过期）",
    "UNKNOWN_DATE": "发布时间未知",
    "FUTURE_DATE": "发布时间在未来",
    "DATE_CONFLICT": "多来源时间不一致",
}

# 判定阈值
BACKFILL_AFTER_HOURS = 72      # 首次入库时，发布时间早于采集时间 72 小时以上 → 历史补采
FUTURE_TOLERANCE_HOURS = 6     # 允许的时钟误差
UPDATED_WINDOW_HOURS = 24      # 24 小时内有实质更新 → UPDATED


def aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def compute_time_state(*, published_at: datetime | None, updated_at: datetime | None = None,
                       collected_at: datetime | None = None,
                       ingested_at: datetime | None = None,
                       scheduled_publish: datetime | None = None,
                       conflicting_dates: bool = False,
                       now: datetime | None = None) -> tuple[str, str]:
    """返回 (time_state, reason)"""
    now = now or datetime.now(timezone.utc)
    pub = aware(published_at)
    upd = aware(updated_at)
    col = aware(collected_at) or now
    ing = aware(ingested_at) or col
    sch = aware(scheduled_publish)

    if conflicting_dates:
        return "DATE_CONFLICT", "同一篇文章在不同来源给出的发布时间相差过大"
    if pub is None:
        if sch is not None:
            return "UNKNOWN_DATE", "只有预定发布日期（%s），线上公开时间未知" % sch.date()
        return "UNKNOWN_DATE", "来源未提供发布时间"
    if pub > now + timedelta(hours=FUTURE_TOLERANCE_HOURS):
        return "FUTURE_DATE", "发布时间在未来（%s），可能是预定出版日期" % pub.date()
    # 历史补采：首次入库时就已经是历史内容
    if pub < ing - timedelta(hours=BACKFILL_AFTER_HOURS):
        return "BACKFILL", "入库时发布时间已过去 %d 小时" % int((ing - pub).total_seconds() // 3600)
    # 实质更新
    if upd is not None and upd > (col - timedelta(hours=UPDATED_WINDOW_HOURS)) and upd > pub + \
            timedelta(hours=1):
        return "UPDATED", "最近 %d 小时内有更新（updated_at=%s）" % (
            UPDATED_WINDOW_HOURS, upd.date())
    return "NEW", "窗口内实际发布（published=%s）" % pub.date()


def in_window(*, published_at: datetime | None, time_state: str,
              window_start: datetime, window_end: datetime) -> bool:
    """是否落在指定时间窗口内（只认发布时间；发布时间未知的走单独区域）"""
    pub = aware(published_at)
    if pub is None:
        return False
    return window_start <= pub <= window_end


def brief_window(day: str | None, tz_name: str = "Asia/Shanghai",
                 hours: int = 24) -> tuple[datetime, datetime, str]:
    """
    按"自然日 + 本地时区"计算简报窗口（修复 v0.2.0 用 now 覆盖 day 的问题）：
    - 不传 day：取"本地今天"的 [00:00, 次日 00:00)
    - 传 day：取该日 [00:00, 次日 00:00)
    返回 (start_utc, end_utc, day_str)
    """
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(tz_name)
    if day:
        d = datetime.strptime(day, "%Y-%m-%d")
    else:
        d = datetime.now(tz).replace(tzinfo=None)
    local_start = d.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=tz)
    local_end = local_start + timedelta(hours=hours if hours != 24 else 24)
    return (local_start.astimezone(timezone.utc), local_end.astimezone(timezone.utc),
            local_start.strftime("%Y-%m-%d"))


def to_local_str(dt: datetime | None, tz_name: str = "Asia/Shanghai") -> str | None:
    from zoneinfo import ZoneInfo
    d = aware(dt)
    if d is None:
        return None
    return d.astimezone(ZoneInfo(tz_name)).strftime("%Y-%m-%d %H:%M")
