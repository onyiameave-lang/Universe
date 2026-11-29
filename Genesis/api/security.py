"""Authentication helpers for state-changing Genesis control-plane routes."""
from __future__ import annotations

import hmac
import os

from fastapi import Header, HTTPException


def require_genesis_control_token(
    token: str | None = Header(default=None, alias="X-Genesis-Control-Token"),
) -> None:
    """Require a configured, high-entropy operator token for Genesis mutations.

    A missing server-side token fails closed so deployments cannot accidentally
    expose case creation, rollback, or release approval without configuration.
    """
    expected = os.getenv("GENESIS_CONTROL_TOKEN", "").strip()
    if len(expected) < 32:
        raise HTTPException(
            status_code=503,
            detail="Genesis controls are disabled: configure a 32+ character GENESIS_CONTROL_TOKEN.",
        )
    supplied = (token or "").strip()
    if not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Invalid Genesis control credentials.")
