"""Offline harness. Does not start a stack and does not read RA/Dec as shifts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .validate import validate_directory


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare a synthetic CFA flat with a dark-flat-calibrated master.")
    parser.add_argument("folder", help="Directory with lights/, flats/, darkflats/ and optional darks/")
    parser.add_argument("--out", required=True, help="Directory for the JSON report. Inputs are not modified.")
    parser.add_argument("--confirm-real", action="store_true", help="Record that the caller considers the folder on-sky data.")
    args = parser.parse_args(argv)
    report = validate_directory(args.folder, confirm_real=args.confirm_real)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "synthetic_flat_report.json").write_text(json.dumps(report, indent=2, default=str))
    print(json.dumps({"status": report["status"], "data_origin": report["data_origin"], "claim": report["claim"],
                      "real_data_passed": report["real_data_passed"]}, indent=2))
    return 0 if report["status"] in {"compared", "needs_real_data", "blocked"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
