"""Server-side guard for the destructive submit_alpha MCP tool."""

from __future__ import annotations

import hmac
import os
from typing import Any, Dict


_TRUE_VALUES = {"1", "true", "yes", "on"}


def submission_enabled() -> bool:
    """Return whether the server operator has enabled Alpha submission."""
    return os.getenv("BRAIN_ENABLE_SUBMIT_ALPHA", "false").strip().lower() in _TRUE_VALUES


def required_confirmation(alpha_id: str) -> str:
    """Return the exact per-Alpha phrase that the user must provide."""
    return f"SUBMIT {alpha_id.strip()}"


def validate_submission_approval(alpha_id: str, user_confirmation: str) -> Dict[str, Any]:
    """Validate both the operator switch and the per-Alpha user confirmation."""
    normalized_alpha_id = alpha_id.strip()
    if not submission_enabled():
        return {
            "allowed": False,
            "code": "SUBMISSION_DISABLED",
            "message": "Alpha submission is disabled by the MCP server operator.",
        }

    if not user_confirmation or not user_confirmation.strip():
        return {
            "allowed": False,
            "code": "USER_CONFIRMATION_REQUIRED",
            "message": "Explicit user confirmation is required for this Alpha.",
            "required_confirmation": required_confirmation(normalized_alpha_id),
        }

    expected = required_confirmation(normalized_alpha_id)
    if not hmac.compare_digest(user_confirmation.strip(), expected):
        return {
            "allowed": False,
            "code": "USER_CONFIRMATION_MISMATCH",
            "message": "The confirmation does not match the requested Alpha ID.",
            "required_confirmation": expected,
        }

    return {
        "allowed": True,
        "code": "USER_CONFIRMED",
        "message": "Server switch and per-Alpha confirmation are both present.",
        "alpha_id": normalized_alpha_id,
    }
