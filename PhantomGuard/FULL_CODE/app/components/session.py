"""Compat shim — prefer `components.access` for authorization."""
from __future__ import annotations

from components.access import (  # noqa: F401
    can_record_inspection as can_record,
    get_current_user as current_user,
    role_label,
    sign_out,
)
from src.auth import ADMIN, LP_MANAGER, STORE_MANAGER  # noqa: F401

# Legacy aliases (Phase 0 collapsed inspector/reviewer into store_manager / lp_manager).
INSPECTOR = STORE_MANAGER
REVIEWER = LP_MANAGER
