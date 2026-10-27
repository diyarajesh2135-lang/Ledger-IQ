"""Validate a local invoice/receipt annotation CSV and its referenced files."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from experiments.ocr_phase9e1.local_dataset import summarize_validation, validate_local_dataset


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True, help="Local directory containing referenced images/PDFs")
    parser.add_argument("--annotations", type=Path, required=True, help="UTF-8 CSV in the Phase 9E.1 annotation schema")
    parser.add_argument("--split", choices=("development", "final"), help="Validate/select only this split; validates all rows regardless")
    args = parser.parse_args(argv)
    validation = validate_local_dataset(args.data_root, args.annotations, args.split)
    print(json.dumps(summarize_validation(validation), indent=2, ensure_ascii=False))
    return 0 if validation.valid else 2


if __name__ == "__main__":
    raise SystemExit(main())
