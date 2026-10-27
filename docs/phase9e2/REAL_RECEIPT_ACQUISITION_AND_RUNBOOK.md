# CORD v2 receipt acquisition and Phase 9E.2 runbook

## Permission, attribution, and privacy

The selected source is the public, ungated [`naver-clova-ix/cord-v2`](https://huggingface.co/datasets/naver-clova-ix/cord-v2) dataset. Its dataset card declares CC BY 4.0; the original [CORD repository](https://github.com/clovaai/cord) documents Indonesian receipt images, box/text annotations, semantic labels, the 800/100/100 splits, and the dataset license. Read [`CORD_V2_SOURCE_AND_LICENSE.md`](CORD_V2_SOURCE_AND_LICENSE.md) before reuse. Attribute NAVER CLOVA/CORD, link CC BY 4.0, record the source revision, and identify conversion/split-mapping changes. Check that your own use is authorized and does not violate separate privacy/publicity rights.

Keep the Parquet files, converted images, annotation CSV, private import manifest, and raw per-document benchmark JSON/Markdown outside the project/checkpoint. The converter has no network calls; the OCR pipeline runs locally. The checkpoint includes only the redacted aggregate reports required for this phase; never include receipt images, annotations, OCR/reference text, predicted field values, local IDs/paths, or the private manifest. The model's English weights should be cached before an offline or residency-restricted run.

## Acquire the selected split shards

Only the 100-row validation and 100-row test Parquet shards are needed. The training shards are deliberately not downloaded or used. Pin the immutable revision and verify both hashes before conversion:

```bash
REV=7f0115a4b758a71d6473b8d085751692da2fef98
SRC=/secure/local/cord-v2/source
mkdir -p "$SRC"
curl --fail --location --retry 3 \
  "https://huggingface.co/datasets/naver-clova-ix/cord-v2/resolve/$REV/data/validation-00000-of-00001-cc3c5779fe22e8ca.parquet?download=true" \
  -o "$SRC/validation-00000-of-00001-cc3c5779fe22e8ca.parquet"
curl --fail --location --retry 3 \
  "https://huggingface.co/datasets/naver-clova-ix/cord-v2/resolve/$REV/data/test-00000-of-00001-9c204eb3f4e11791.parquet?download=true" \
  -o "$SRC/test-00000-of-00001-9c204eb3f4e11791.parquet"
sha256sum "$SRC"/*.parquet
```

Expected SHA-256 values are listed in the source/license record and checked by the converter. The images are public PNG bytes inside Parquet; conversion does not resize or recompress them.

## Install the optional converter and import

From the project root:

```bash
python3 -m pip install -r backend/experiments/ocr_phase9e2/requirements.txt
PYTHONPATH=backend python3 -m experiments.ocr_phase9e2.convert_cord_v2 \
  --source-dir "$SRC" \
  --output-dir /secure/local/cord-v2/imported
```

The converter refuses non-pinned files, mismatched hashes/splits, duplicate IDs, non-PNG bytes, malformed text annotations, an output directory that already exists, or any source/output under the project. It exports all 200 rows to `images/`, writes a template-compatible `annotations.csv`, and creates a summary containing only split counts, label coverage, dimensions, and source hashes—not IDs, OCR text, field values, or local paths.

CORD provides `valid_line` word-level text and quadrilateral annotations for the documents. `invoice_number` and `date` are not labeled and remain blank. The converter maps only the annotated subtotal, tax, and total fields; it normalizes documented, unambiguous Indonesian Rupiah formatting and leaves unsupported values blank rather than guessing.

Validate both splits with the inherited Phase 9E.1 validator, which checks required headers, duplicate document IDs/files, missing files, safe relative paths, document provenance, and field formats:

```bash
PYTHONPATH=backend python3 -m experiments.ocr_phase9e1.validate_dataset \
  --data-root /secure/local/cord-v2/imported \
  --annotations /secure/local/cord-v2/imported/annotations.csv \
  --split development
PYTHONPATH=backend python3 -m experiments.ocr_phase9e1.validate_dataset \
  --data-root /secure/local/cord-v2/imported \
  --annotations /secure/local/cord-v2/imported/annotations.csv \
  --split final
```

Then run the inherited importer on the final split. This performs the same validation and writes a private per-file integrity manifest; it may contain local paths and IDs, so keep it outside both the project and data directory:

```bash
PYTHONPATH=backend python3 -m experiments.ocr_phase9e1.import_dataset \
  --data-root /secure/local/cord-v2/imported \
  --annotations /secure/local/cord-v2/imported/annotations.csv \
  --split final \
  --manifest-out /secure/private/cord-v2-final-import-manifest.json
```

## Run the frozen benchmark

Run only the held-out final shard, once, after the protocol/config/code hashes are fixed:

```bash
PYTHONPATH=backend python3 -m experiments.ocr_phase9e1.run_benchmark \
  --data-root /secure/local/cord-v2/imported \
  --annotations /secure/local/cord-v2/imported/annotations.csv \
  --split final \
  --output /secure/private/phase9e2-cord-v2-final
```

The output directory must be outside both the checkout and the data root. Do not pass `--allow-fixtures`; no thresholds or weights are exposed for override. Keep generated benchmark JSON/Markdown outside the checkpoint. The JSON contains anonymized per-document metrics and failure codes only; it omits raw OCR/reference text, monetary values, original IDs, and paths.

For software checks or explicitly labeled development analysis, select `--split development`; do not use final outcomes to tune the pipeline. The primary contrast is unchanged production preprocessing/extraction versus Phase 9D adaptive preprocessing with the same production extractor. The Phase 9D experimental ranker remains a clearly secondary arm. See [`PHASE9E2_PROTOCOL.md`](PHASE9E2_PROTOCOL.md) for measures and interpretation limits.
