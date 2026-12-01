"""
api/signals.py —— v0.5 弱信号与机会发现实验室 REST API（/api/v1/signals）
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..signals import falsifier, service as sig_service

router = APIRouter(prefix="/signals", tags=["signals"])


class ScanIn(BaseModel):
    domain: str | None = None
    recent_days: int = 7
    baseline_days: int = 28
    min_independent_sources: int = 2
    verify_counter: bool = True


class VerifyCounterIn(BaseModel):
    launch_task: bool = False


class HypothesisIn(BaseModel):
    use_ai: bool = True


class SignalPatchIn(BaseModel):
    following: bool | None = None
    starred: bool | None = None
    ignored: bool | None = None
    user_note: str | None = None
    state: str | None = None


class SignalResearchIn(BaseModel):
    mode: str = "STANDARD"
    counter: bool = False


@router.get("")
def get_signals(
    domain: str | None = None,
    state: str | None = None,
    q: str | None = None,
    mode: str = "LIVE",
    include_ignored: bool = False,
    limit: int = 50,
):
    return sig_service.list_signals(
        domain=domain,
        state=state,
        q=q,
        mode=mode,
        include_ignored=include_ignored,
        limit=min(100, max(1, int(limit))),
    )


@router.get("/{signal_id}")
def get_signal_detail(signal_id: str):
    d = sig_service.get_signal_detail(signal_id)
    if not d:
        raise HTTPException(status_code=404, detail="弱信号档案不存在")
    return d


@router.post("/scan")
def scan_signals(body: ScanIn | None = None):
    b = body or ScanIn()
    return sig_service.scan_and_persist(
        recent_days=max(1, min(30, b.recent_days)),
        baseline_days=max(7, min(120, b.baseline_days)),
        discovery_mode="LIVE",
        domain=b.domain or None,
        min_independent_sources=max(2, b.min_independent_sources),
        verify_counter=b.verify_counter,
    )


@router.post("/{signal_id}/verify-counter")
def verify_counter(signal_id: str, body: VerifyCounterIn | None = None):
    b = body or VerifyCounterIn()
    r = falsifier.verify_signal_counter_evidence(
        signal_id, launch_research_task=bool(b.launch_task)
    )
    if not r.get("ok"):
        raise HTTPException(status_code=404, detail=r.get("error") or "核验失败")
    return r


@router.post("/{signal_id}/hypothesis")
@router.post("/{signal_id}/opportunities")
def create_hypothesis(signal_id: str, body: HypothesisIn | None = None):
    b = body or HypothesisIn()
    r = sig_service.generate_hypothesis(signal_id, use_ai=bool(b.use_ai))
    if not r.get("ok"):
        raise HTTPException(status_code=409 if r.get("error") == "OPPORTUNITY_DISABLED" else 404, detail=r.get("error") or "生成失败")
    return r


@router.patch("/{signal_id}")
def patch_signal(signal_id: str, body: SignalPatchIn):
    r = sig_service.update_signal_user_state(
        signal_id,
        following=body.following,
        starred=body.starred,
        ignored=body.ignored,
        user_note=body.user_note,
        state=body.state,
    )
    if not r.get("ok"):
        raise HTTPException(status_code=404, detail=r.get("error") or "更新失败")
    return r


@router.post("/{signal_id}/research")
def launch_research(signal_id: str, body: SignalResearchIn | None = None):
    b = body or SignalResearchIn()
    r = sig_service.launch_signal_research(signal_id, mode=b.mode, counter=b.counter)
    if not r.get("ok"):
        raise HTTPException(status_code=404, detail=r.get("error") or "立项失败")
    return r


@router.post("/{signal_id}/export")
def export_signal(signal_id: str, out_dir: str | None = None):
    r = sig_service.export_signal(signal_id, out_dir=out_dir)
    if not r.get("ok"):
        raise HTTPException(status_code=404, detail=r.get("error") or "导出失败")
    return r
