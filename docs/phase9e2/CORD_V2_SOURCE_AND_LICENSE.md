# CORD v2 source, access, and license record

## Selected source

**CORD v2** (receipt images with OCR and semantic-field annotations), published by NAVER CLOVA Information Extraction at the public Hugging Face dataset repository [`naver-clova-ix/cord-v2`](https://huggingface.co/datasets/naver-clova-ix/cord-v2). The source's repository metadata identifies it as public (`private: false`), ungated (`gated: false`), and licensed **Creative Commons Attribution 4.0 International (CC BY 4.0)**. Its files page exposes the image-and-text Parquet shards without registration or authentication.

The [original CORD repository](https://github.com/clovaai/cord) describes the dataset as Indonesian receipts collected from shops and restaurants. It provides image and word/box OCR annotations (`valid_line`) and multi-level semantic fields (`gt_parse`). The public release has 1,000 examples: 800 train, 100 validation/dev, and 100 test. This is real receipt data—not generated fixtures. The test and development splits provide enough samples for paired analysis while preserving a held-out test set.

## Pinned acquisition record

The conversion and benchmark use the immutable Hugging Face dataset revision below; no training shard was downloaded.

| Split used | Public shard | Rows | Source SHA-256 |
|---|---|---:|---|
| Final test | `data/test-00000-of-00001-9c204eb3f4e11791.parquet` | 100 | `51c65f1788faff392abe2a0b55b023eb23e9be551c509138eaa3a832514224e7` |
| Development/validation | `data/validation-00000-of-00001-cc3c5779fe22e8ca.parquet` | 100 | `0d0f6dac11fdcc549de2746aa9f53136a3bc22a2a1aff2b0b847f7622ad60c15` |

- Repository: `naver-clova-ix/cord-v2`
- Revision: `7f0115a4b758a71d6473b8d085751692da2fef98`
- Download URL pattern: `https://huggingface.co/datasets/naver-clova-ix/cord-v2/resolve/<revision>/<shard>?download=true`
- Only `validation` and `test` were acquired. The four training shards were not downloaded or used.
- The source Parquet `image` field stores encoded PNG bytes; `ground_truth` is JSON with `valid_line` word text/geometry and `gt_parse` semantic annotations. The original split marker in metadata is not used to relabel examples; split assignment follows the pinned shard name.

## Annotation scope and conversion

The conversion preserves all 200 rows and writes their PNG bytes unchanged to a local data directory. It maps `validation` to the Phase 9E.1 `development` split and `test` to `final`. Reference text is assembled from every non-empty annotated `valid_line` word token in deterministic reading order: group by CORD `row_id`, order rows by box geometry (top-to-bottom, then row ID), sort words left-to-right, and join words/rows using spaces/newlines. All 100 final and 100 development rows have complete word text and geometry.

Semantic financial labels are taken only from the corresponding CORD `gt_parse` fields. Since the official source describes the receipts as Indonesian, conversion accepts the inherited Phase 9E.1 decimal formats and additionally applies explicit, deterministic IDR formatting rules: strip a leading `Rp` marker; interpret periods as thousands separators only when they form complete three-digit groups; and interpret a comma as a decimal separator only when followed by one or two digits and not already recognized as a thousands-group value. Amounts are range-checked and rendered as plain decimal strings for the existing importer. Multi-valued, malformed, over-range, or otherwise ambiguous labels remain blank and are counted as unavailable; no amounts are guessed or summed.

CORD v2 does **not** provide invoice/receipt-number or date labels. Those CSV cells are intentionally blank in every converted row. Subtotal, tax, and total cells are also blank whenever the source label is absent or fails the documented exact conversion rules. All source rows remain in the final document denominator. The generated import summary records usable-label coverage and conversion counts without storing IDs, paths, text, or financial values.

## License and privacy handling

CC BY 4.0 permits sharing and adaptation subject to attribution, a link to the license, and indication of changes; it does not imply endorsement. The license does not necessarily clear separate privacy, publicity, or other third-party rights. The benchmark uses the public research release only, does not infer personal fields, does not upload documents, and does not redistribute raw images in the project or checkpoint.

The downloaded Parquet shards, converted receipt images, local annotations, private import manifest, and raw per-document benchmark JSON/Markdown are kept outside the source checkout and excluded from the Phase 9E.2 checkpoint ZIP. Only redacted aggregate technical/results reports are included in the checkpoint.

## References

1. NAVER CLOVA Information Extraction, [CORD repository and annotation documentation](https://github.com/clovaai/cord).
2. NAVER CLOVA Information Extraction, [CORD v2 dataset card and files](https://huggingface.co/datasets/naver-clova-ix/cord-v2) (CC BY 4.0 badge; public, ungated repository; revision recorded above).
3. Creative Commons, [Attribution 4.0 International deed](https://creativecommons.org/licenses/by/4.0/).
