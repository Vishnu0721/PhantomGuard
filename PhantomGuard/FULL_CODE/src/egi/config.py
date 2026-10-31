"""EGI config helpers — ranking/submission mutation hard-blocked."""

from __future__ import annotations

from typing import Any


POLICY_VERSION_DEFAULT = "egi-1"


def egi_cfg(cfg: dict | None) -> dict[str, Any]:
    innov = (cfg or {}).get("innovations") or {}
    return dict(innov.get("egi") or {})


def egi_enabled(cfg: dict | None) -> bool:
    c = egi_cfg(cfg)
    if not bool(c.get("enabled", False)):
        return False
    if bool(c.get("affects_ranking", False)) or bool(c.get("affects_submission", False)):
        return False
    return True


def llm_enabled(cfg: dict | None) -> bool:
    """Phase 3+ only — always false unless explicitly opted in *and* EGI is on."""
    if not egi_enabled(cfg):
        return False
    return bool(egi_cfg(cfg).get("llm_enabled", False))
