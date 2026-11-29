from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request

_GENESIS_ROOT = Path(__file__).resolve().parents[1]
if str(_GENESIS_ROOT) not in sys.path:
    sys.path.insert(0, str(_GENESIS_ROOT))

from Genesis.api.security import require_genesis_control_token

router = APIRouter(tags=["Genesis"])


def _control_plane(request: Request):
    """Use the live Genesis agent so API operations share injected specialists and state."""
    agents = getattr(request.app.state, "agents", {})
    genesis = agents.get("genesis") if isinstance(agents, dict) else None
    control_plane = getattr(genesis, "control_plane", None)
    if control_plane is None:
        raise HTTPException(status_code=503, detail="Genesis agent is not initialized.")
    return control_plane


@router.get("/status")
async def get_status(request: Request) -> Dict[str, Any]:
    cp = _control_plane(request)
    snap = cp.get_dashboard_snapshot()
    return {
        "agent": "genesis",
        "status": "active",
        "architecture_version": snap.get("architecture_version"),
        "metrics": snap.get("metrics", {}),
        "overview": snap.get("overview"),
        "timestamp": time.time(),
    }


@router.get("/cases")
async def list_cases(request: Request) -> Dict[str, Any]:
    cp = _control_plane(request)
    return cp.get_dashboard_snapshot()


@router.post("/cases/open")
async def open_case(
    payload: Dict[str, Any],
    request: Request,
    _authorized: None = Depends(require_genesis_control_token),
) -> Dict[str, Any]:
    cp = _control_plane(request)
    return cp.open_case(
        title=str(payload.get("title") or ""),
        domain=str(payload.get("domain") or ""),
        trigger_type=str(payload.get("trigger_type") or "unmet_user_request"),
        problem_statement=str(payload.get("problem_statement") or ""),
        requested_by=str(payload.get("requested_by") or "operator"),
        parent_case_id=payload.get("parent_case_id"),
        preferred_decision=str(payload.get("preferred_decision") or "auto"),
        proposed_name=payload.get("proposed_name"),
        capabilities=payload.get("capabilities"),
        acceptance_test_files=payload.get("acceptance_test_files"),
        security_level=str(payload.get("security_level") or "standard"),
        worker_step=int(payload.get("worker_step", 0)),
        auto_advance_to_review=payload.get("auto_advance_to_review") is True,
    )


@router.post("/cases/{case_id}/advance")
async def advance_case(
    case_id: str,
    request: Request,
    payload: Optional[Dict[str, Any]] = None,
    _authorized: None = Depends(require_genesis_control_token),
) -> Dict[str, Any]:
    body = payload or {}
    cp = _control_plane(request)
    return cp.advance_case(
        case_id,
        target_stage=body.get("target_stage"),
        override_decision=body.get("override_decision"),
        worker_step=body.get("worker_step"),
        acceptance_test_files=body.get("acceptance_test_files"),
    )


@router.post("/cases/{case_id}/approve")
async def approve_case(
    case_id: str,
    request: Request,
    payload: Optional[Dict[str, Any]] = None,
    _authorized: None = Depends(require_genesis_control_token),
) -> Dict[str, Any]:
    body = payload or {}
    cp = _control_plane(request)
    return cp.approve_and_deploy_case(
        case_id,
        human_approver=str(body.get("human_approver") or "operator"),
        release_scope=str(body.get("release_scope") or "staged_repository"),
        human_confirm=body.get("human_confirm") is True,
        approved_artifact_hash=str(body.get("approved_artifact_hash") or ""),
    )


@router.post("/cases/{case_id}/rollback")
async def rollback_case(
    case_id: str,
    request: Request,
    payload: Optional[Dict[str, Any]] = None,
    _authorized: None = Depends(require_genesis_control_token),
) -> Dict[str, Any]:
    body = payload or {}
    cp = _control_plane(request)
    return cp.rollback_case(
        case_id,
        reason=str(body.get("reason") or "Operator requested Genesis retirement or version restoration"),
    )
