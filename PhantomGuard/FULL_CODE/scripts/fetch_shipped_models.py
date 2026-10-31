"""Restore inference artifacts into FULL_CODE/models/shipped/ (not committed as binaries).

Preferred formats: LightGBM ``*.txt`` + JSON (no pickle).

Examples:
  # After a local train / official run:
  py -3.11 scripts/fetch_shipped_models.py --from-dir runs/official/models

  # From a models zip/URL (optional):
  py -3.11 scripts/fetch_shipped_models.py --url https://example.com/phantomguard_models.zip

  # Convert legacy pickles in-place under shipped/:
  py -3.11 scripts/fetch_shipped_models.py --from-dir models/shipped --convert-legacy
"""

from __future__ import annotations

import argparse
import logging
import pickle
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.model_artifacts import (  # noqa: E402
    save_demand_state,
    save_supervised_pre70,
)
from src.pipeline import SHIPPED_MODELS  # noqa: E402
from src.utils import write_json  # noqa: E402

log = logging.getLogger("fetch_shipped_models")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")


def _copy_safe_tree(src: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    # Demand
    demand_pkl = src / "demand_state.pkl"
    demand_json = src / "demand_state.json"
    if demand_json.exists() or (src / "demand_lgbm.txt").exists():
        for name in ("demand_state.json", "demand_lgbm.txt"):
            p = src / name
            if p.exists():
                shutil.copy2(p, dest / name)
    elif demand_pkl.exists():
        with open(demand_pkl, "rb") as fh:
            save_demand_state(pickle.load(fh), dest)
        log.info("Converted demand_state.pkl -> JSON + demand_lgbm.txt")
    # Pre-70 supervised (text)
    pre70 = src / "pre70"
    model_txt = pre70 / "PhantomGuard_Model.txt"
    schema = pre70 / "PhantomGuard_Feature_Schema.json"
    if not model_txt.exists():
        model_txt = src / "PhantomGuard_Model.txt"
        schema = schema if schema.exists() else src / "PhantomGuard_Feature_Schema.json"
    if model_txt.exists() and schema.exists():
        save_supervised_pre70(dest, model_txt=model_txt, schema_json=schema, meta={"source": str(src)})
    # Meta
    meta = src / "ship_meta.json"
    if meta.exists():
        shutil.copy2(meta, dest / "ship_meta.json")
    elif (dest / "ship_meta.json").exists() is False:
        write_json(
            {
                "artifact_format": "lightgbm_txt_json",
                "note": "Restored via fetch_shipped_models.py; binaries are local-only.",
            },
            dest / "ship_meta.json",
        )
    # Strip pickles from destination
    for legacy in ("demand_state.pkl", "supervised.pkl"):
        p = dest / legacy
        if p.exists():
            p.unlink()
            log.info("Removed %s from shipped/", legacy)


def _download_zip(url: str, dest: Path) -> None:
    with tempfile.TemporaryDirectory() as td:
        zpath = Path(td) / "models.zip"
        log.info("Downloading %s", url)
        urllib.request.urlretrieve(url, zpath)  # noqa: S310 — operator-provided URL
        with zipfile.ZipFile(zpath, "r") as zf:
            zf.extractall(td)
        # Find a folder that looks like models/
        root = Path(td)
        candidates = [root] + [p for p in root.rglob("*") if p.is_dir()]
        chosen = None
        for c in candidates:
            if (c / "demand_state.pkl").exists() or (c / "demand_state.json").exists() or (c / "pre70").is_dir():
                chosen = c
                break
        if chosen is None:
            raise FileNotFoundError("Downloaded zip did not contain recognizable model artifacts")
        _copy_safe_tree(chosen, dest)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--from-dir", type=Path, default=None, help="Local trained models directory")
    ap.add_argument("--url", default=None, help="Optional HTTPS zip of model artifacts")
    ap.add_argument(
        "--convert-legacy",
        action="store_true",
        help="Convert pickles already under models/shipped/ to JSON+txt",
    )
    args = ap.parse_args()
    dest = SHIPPED_MODELS
    dest.mkdir(parents=True, exist_ok=True)

    if args.url:
        _download_zip(str(args.url), dest)
    elif args.from_dir:
        src = args.from_dir
        if not src.is_absolute():
            src = (ROOT / src).resolve()
        if not src.is_dir():
            raise SystemExit(f"Not a directory: {src}")
        _copy_safe_tree(src, dest)
    elif args.convert_legacy:
        _copy_safe_tree(dest, dest)
    else:
        raise SystemExit("Provide --from-dir, --url, or --convert-legacy")

    print(f"Shipped artifacts ready under {dest}")
    for rel in (
        "demand_state.json",
        "demand_lgbm.txt",
        "pre70/PhantomGuard_Model.txt",
        "pre70/PhantomGuard_Feature_Schema.json",
        "ship_meta.json",
    ):
        p = dest / rel
        print(f"  {'OK' if p.exists() else 'missing':7} {rel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
