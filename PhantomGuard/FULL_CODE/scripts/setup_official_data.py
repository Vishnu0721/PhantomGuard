"""Copy the official TalentAP R1 pack into FULL_CODE/data/raw/ (never edits source files).

The pack is intentionally NOT committed to git (TalentAP coding guidelines).
Each teammate must place it locally once.

Examples:
  py -3.11 scripts/setup_official_data.py
  py -3.11 scripts/setup_official_data.py --src "C:\\Users\\...\\R1_Phantom_StockOut_Detector"
  py -3.11 scripts/setup_official_data.py --src "D:\\packs\\R1_Phantom_StockOut_Detector\\data"
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "data" / "raw"

REQUIRED = [
    "daily_sales_inventory.parquet",
    "store_master.csv",
    "sku_master.csv",
    "promotion_calendar.csv",
    "holiday_calendar.csv",
    "dev_truth.csv",
    "dev_labels.csv",
]

CANDIDATE_SRC = [
    Path(r"C:\Users\bv793\Downloads\R1-dataset\R1_Phantom_StockOut_Detector"),
    Path(
        r"C:\Users\bv793\Downloads\phase-20261024124345-R1_Phantom_StockOut_Detector_v1_0\R1_Phantom_StockOut_Detector"
    ),
]


def _data_dir(root: Path) -> Path | None:
    """Accept either the pack root or its data/ folder."""
    if (root / "daily_sales_inventory.parquet").exists():
        return root
    if (root / "data" / "daily_sales_inventory.parquet").exists():
        return root / "data"
    # Incomplete packs sometimes omit parquet — still allow CSV-only detection for a clear error.
    if (root / "store_master.csv").exists():
        return root
    if (root / "data" / "store_master.csv").exists():
        return root / "data"
    return None


def _find_src(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit)
        if not p.exists():
            sys.exit(f"Source not found: {p}")
        found = _data_dir(p)
        if found is None:
            sys.exit(f"No TalentAP data files under: {p}")
        return found
    for cand in CANDIDATE_SRC:
        found = _data_dir(cand) if cand.exists() else None
        if found is not None and (found / "daily_sales_inventory.parquet").exists():
            return found
    for cand in CANDIDATE_SRC:
        found = _data_dir(cand) if cand.exists() else None
        if found is not None:
            return found
    sys.exit(
        "Could not find the official pack automatically.\n"
        "Download the TalentAP R1 dataset, then run:\n"
        '  py -3.11 scripts/setup_official_data.py --src "PATH\\TO\\R1_Phantom_StockOut_Detector"'
    )


def main() -> None:
    ap = argparse.ArgumentParser(description="Install official TalentAP data into data/raw/")
    ap.add_argument("--src", default=None, help="Pack root or pack/data folder")
    ap.add_argument("--force", action="store_true", help="Overwrite existing files in data/raw/")
    args = ap.parse_args()

    src = _find_src(args.src)
    DEST.mkdir(parents=True, exist_ok=True)

    missing = [name for name in REQUIRED if not (src / name).exists()]
    if missing:
        print("WARNING: source is missing required file(s):", ", ".join(missing))
        if "daily_sales_inventory.parquet" in missing:
            sys.exit(
                "The main panel parquet is missing. Use the full TalentAP pack "
                "(not a CSV-only subset), then re-run this script."
            )

    copied = 0
    for path in sorted(src.iterdir()):
        if not path.is_file():
            continue
        target = DEST / path.name
        if target.exists() and not args.force:
            print(f"skip (exists): {path.name}")
            continue
        shutil.copy2(path, target)
        print(f"copied {path.name}  ({path.stat().st_size:,} bytes)")
        copied += 1

    # Optional: pack README / evaluate.py live beside data/ in some zips
    pack_root = src.parent if src.name == "data" else src
    ev = pack_root / "evaluate.py"
    if ev.exists():
        dest_ev = ROOT / "evaluate.py"
        if (not dest_ev.exists()) or args.force:
            shutil.copy2(ev, dest_ev)
            print(f"copied evaluate.py -> {dest_ev}")

    print(f"\nDone. {copied} file(s) written to {DEST}")
    print("Next:")
    print("  py -3.11 scripts/validate_data.py --config configs/real.yaml")
    print("  py -3.11 scripts/run_pipeline.py --config configs/real.yaml")
    print("  py -3.11 -m streamlit run app/dashboard.py")


if __name__ == "__main__":
    main()
