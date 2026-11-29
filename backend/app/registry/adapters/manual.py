"""
adapters/manual.py —— 人工通道适配器（manual_only / email）

有些入口**不应该**被程序化采集：邮件列表、需要登录的人工核对页、只能线下索取的数据。
本适配器存在的意义是"把这件事说清楚"：它不发任何请求，直接返回 `ADAPTER_REQUIRED`，
让调度器跳过、让健康层不要把它记成失败（reason_code 区分"需要人工"与"站点坏了"）。
"""
from __future__ import annotations

from .base import Adapter, AdapterContext, AdapterResult, ErrorType


class ManualAdapter(Adapter):
    kind = "manual"
    adapter_name = "manual"
    degradation_path = None
    default_config = {}

    def probe(self, ctx: AdapterContext) -> AdapterResult:
        return self._skip(ctx)

    def collect(self, ctx: AdapterContext) -> AdapterResult:
        return self._skip(ctx)

    def _skip(self, ctx: AdapterContext) -> AdapterResult:
        res = AdapterResult(
            ok=False, items=[], error_type=ErrorType.ADAPTER.value,
            error_message="该入口为人工通道（manual_only/email），不做程序化采集",
            reason_code="MANUAL_ONLY",
            levels={"sample_obtained": False, "sample_parsed": False},
            raw={"manual": True})
        res.note = "人工通道：建议通过人工下载/邮件归档后走导入流程，不要自动化"
        return res


ADAPTER = ManualAdapter()
