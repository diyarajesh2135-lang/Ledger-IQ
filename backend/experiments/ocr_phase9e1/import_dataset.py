"""Validate a local document set and write an optional private metadata manifest.

No invoice/receipt bytes or OCR output are copied. The manifest can include
local paths, document IDs and content hashes; keep it outside the checkpoint.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.ocr_phase9e1.local_dataset import (
    summarize_validation,
    validate_local_dataset,
    write_private_manifest,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--annotations", type=Path, required=True)
    parser.add_argument("--split", choices=("development", "final"))
    parser.add_argument("--manifest-out", type=Path, required=True, help="Private metadata file path outside the project tree")
    args = parser.parse_args(argv)
    validation = validate_local_dataset(args.data_root, args.annotations, args.split)
    summary = summarize_validation(validation)
    if not validation.valid:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 2
    try:
        path = write_private_manifest(validation, args.manifest_out)
    except (OSError, ValueError) as exc:
        print(json.dumps({"valid": False, "error_type": type(exc).__name__}, indent=2))
        return 2
    summary["private_manifest_path"] = str(path)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
