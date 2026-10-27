"""Run a frozen, paired Phase 9E.1 benchmark on locally supplied invoices/receipts.

Example:
  PYTHONPATH=backend python3 -m experiments.ocr_phase9e1.run_benchmark \
    --data-root /secure/local/docs --annotations /secure/local/annotations.csv \
    --split final --output /secure/local/phase9e1-results

The command never downloads documents, never uploads documents, and refuses to
write data/results inside the project tree or results inside the data root.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from experiments.ocr_phase9e1.local_dataset import _inside, summarize_validation, validate_local_dataset
from experiments.ocr_phase9e1.runner import run_local_benchmark


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True, help="Local directory containing authorized invoice/receipt files")
    parser.add_argument("--annotations", type=Path, required=True, help="Local UTF-8 CSV; see the supplied annotation template")
    parser.add_argument("--split", choices=("development", "final"), default="final", help="Evaluate exactly one split; final is the default")
    parser.add_argument("--output", type=Path, required=True, help="Private results directory outside both project and data root")
    parser.add_argument("--allow-fixtures", action="store_true", help="Permit fixture-origin rows for software smoke tests; output is explicitly not real-data evaluation")
    parser.add_argument("--overwrite", action="store_true", help="Replace prior Phase 9E.1 result files in --output")
    args = parser.parse_args(argv)

    project_root = Path(__file__).resolve().parents[3]
    data_root = args.data_root.expanduser().resolve(strict=False)
    annotation_path = args.annotations.expanduser().resolve(strict=False)
    output_dir = args.output.expanduser().resolve(strict=False)
    if _inside(data_root, project_root):
        parser.error("--data-root must be outside the source checkout so private documents cannot enter a checkpoint")
    if _inside(annotation_path, project_root):
        parser.error("--annotations must be outside the source checkout because it can contain sensitive labels")
    if _inside(output_dir, project_root):
        parser.error("--output must be outside the source checkout")
    if _inside(output_dir, data_root):
        parser.error("--output must be outside --data-root; keep result files separate from raw documents")
    output_json = output_dir / "phase9e1_benchmark.json"
    output_md = output_dir / "phase9e1_results_report.md"
    if not args.overwrite and (output_json.exists() or output_md.exists()):
        parser.error("result files already exist; choose a new --output directory or pass --overwrite")

    validation = validate_local_dataset(data_root, annotation_path, args.split)
    if not validation.valid:
        print(json.dumps(summarize_validation(validation), indent=2, ensure_ascii=False))
        return 2
    if any(document.origin == "fixture" for document in validation.documents) and not args.allow_fixtures:
        parser.error("fixture-origin rows are not real-world evaluation; pass --allow-fixtures only for software smoke tests")
    try:
        report, markdown = run_local_benchmark(validation, split=args.split)
        _atomic_write(output_json, json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        _atomic_write(output_md, markdown)
    except Exception as exc:
        # Only exception type is printed; no OCR/annotation text or file content.
        print(json.dumps({"status": "benchmark_error", "error_type": type(exc).__name__}, indent=2))
        return 2
    print(json.dumps({
        "status": report["status"],
        "real_document_evaluation_performed": report["real_document_evaluation_performed"],
        "document_count": report["document_count"],
        "documents_with_any_failed_arm": sum(
            1 for document in report["documents"] if any(arm["failed"] for arm in document["arms"].values())
        ),
        "results_json": str(output_json),
        "results_markdown": str(output_md),
        "raw_documents_copied": False,
        "raw_documents_uploaded": False,
    }, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
