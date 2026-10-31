"""Evidence-Grounded Investigation (EGI) — ops/advisory only.

Phases 0–5: evidence packs, rule hypotheses, discriminating checks, optional LLM
(citation-gated, default off), and offline metrics. Never rewrites Top-20 /
official_score_dev / LightGBM. Never invents GRN/ledger rows.
"""

from __future__ import annotations

from src.egi.config import egi_cfg, egi_enabled, llm_enabled
from src.egi.investigate import investigate_alert

__all__ = ["egi_cfg", "egi_enabled", "investigate_alert", "llm_enabled"]
