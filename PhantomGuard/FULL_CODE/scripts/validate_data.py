"""Load the configured dataset, write the validation report and build the processed panel."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import Paths, load_config  # noqa: E402
from src.data_loader import load_all  # noqa: E402
from src.data_validation import validate, write_report  # noqa: E402
from src.preprocessing import build_panel  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    args = ap.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg).ensure()
    tables = load_all(cfg)
    report = validate(tables, cfg)
    print("Validation report:", write_report(report, paths.reports))
    for c in report["checks"]:
        if c["severity"] != "ok":
            print(f"  [{c['severity']}] {c['check']}: {c['count']:,}")
    panel = build_panel(tables, cfg)
    out = paths.processed / "panel.parquet"
    panel.to_parquet(out, index=False)
    print("Panel:", out, panel.shape)


if __name__ == "__main__":
    main()
