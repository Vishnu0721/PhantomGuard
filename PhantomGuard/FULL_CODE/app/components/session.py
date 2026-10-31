"""Compat shim — prefer `components.access` for authorization."""

from __future__ import annotations

from components.access import (  # noqa: F401
    can_record_inspection as can_record,
)
from src.auth import ADMIN, STORE_MANAGER  # noqa: F401

# Legacy aliases (older code referred to inspector/reviewer).
INSPECTOR = STORE_MANAGER
REVIEWER = ADMIN  # dual-count / adjustment approvals are admin-owned after LP retirement
