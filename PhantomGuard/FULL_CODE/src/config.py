"""Configuration loading. Paths in the YAML are resolved relative to the project root."""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = "configs/real.yaml"


def _read_dotenv() -> dict[str, str]:
    env_file = PROJECT_ROOT / ".env"
    values: dict[str, str] = {}
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                val = val.strip().strip('"').strip("'")
                values[key.strip()] = val
    return values


def env(key: str, default: str | None = None) -> str | None:
    # Prefer non-empty .env for PhantomGuard keys so edited .env beats stale shell exports.
    file_val = _read_dotenv().get(key)
    if key.startswith("PHANTOMGUARD_") and file_val:
        return file_val
    return os.environ.get(key) or file_val or default


def resolve(path: str | Path | None) -> Path | None:
    if path is None:
        return None
    p = Path(path)
    return p if p.is_absolute() else PROJECT_ROOT / p


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    cfg_path = resolve(path or env("PHANTOMGUARD_CONFIG", DEFAULT_CONFIG))
    if not cfg_path.exists():
        raise FileNotFoundError(f"Config file not found: {cfg_path}")
    with open(cfg_path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    if cfg.get("extends"):
        parent = load_config(cfg_path.parent / cfg.pop("extends"))
        parent.pop("_path", None)
        cfg = _deep_merge(parent, cfg)
    cfg = copy.deepcopy(cfg)
    cfg["_path"] = str(cfg_path)
    _validate(cfg)
    return cfg


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], val)
        else:
            out[key] = copy.deepcopy(val)
    return out


def _validate(cfg: dict) -> None:
    for section in ("dataset", "splits", "eligibility", "demand", "ranking", "evaluation", "revenue", "app"):
        if section not in cfg:
            raise ValueError(f"Config is missing the '{section}' section ({cfg['_path']})")
    files = cfg["dataset"].get("files", {})
    has_panel = bool((files.get("panel") or {}).get("path"))
    for required in ("sales", "inventory"):
        if not files.get(required, {}).get("path") and not has_panel:
            raise ValueError(f"Config must define dataset.files.{required}.path (or files.panel.path)")
    if int(cfg["ranking"]["top_k"]) <= 0:
        raise ValueError("ranking.top_k must be positive")


def data_path(cfg: dict, file_key: str) -> Path | None:
    spec = cfg["dataset"]["files"].get(file_key) or {}
    rel = spec.get("path")
    if not rel:
        return None
    return resolve(Path(cfg["dataset"]["base_dir"]) / rel)


def label_path(cfg: dict, key: str) -> Path | None:
    rel = cfg["dataset"].get("labels", {}).get(key)
    if not rel:
        return None
    return resolve(Path(cfg["dataset"]["base_dir"]) / rel)


class Paths:
    """Standard output locations."""

    @classmethod
    def from_config(cls, cfg: dict) -> "Paths":
        return cls(resolve(cfg.get("output_root", ".")))

    def __init__(self, root: Path = PROJECT_ROOT):
        self.root = root
        self.processed = root / "data" / "processed"
        self.app = root / "data" / "app"
        self.models = root / "models"
        self.reports = root / "reports"
        self.outputs = root / "outputs"
        self.predictions = self.outputs / "predictions"

    def ensure(self) -> "Paths":
        for p in (self.processed, self.app, self.models, self.reports, self.outputs, self.predictions):
            p.mkdir(parents=True, exist_ok=True)
        return self

    @property
    def scored_panel(self) -> Path:
        return self.processed / "scored_panel.parquet"

    @property
    def metadata(self) -> Path:
        return self.models / "metadata.json"
