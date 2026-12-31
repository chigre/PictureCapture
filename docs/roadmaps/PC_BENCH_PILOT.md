# PC-Bench pilot (local, opt-in)

This implements the initial evidence contract of
[the product strategy](PRODUCT_ENGINEERING_STRATEGY.md). No real scan or
annotation is bundled. Synthetic tests establish evaluator correctness only.
Existing detection benchmark and ordered marker matching remain the canonical
detector and geometry contracts; this evaluator adds strict input provenance,
split coverage and text metrics without running an OCR engine.

Use `python scripts/pc_bench.py MANIFEST.json PREDICTIONS.json --split test --tolerance 12`
from the locked environment. It reads inputs only and writes JSON to stdout.
Redirect to a new file if desired. No source paths or entry text in the report.
The revision/config/model digests are producer declarations, not signatures.
Do not use privately supplied scans in CI. For the initial real pilot, obtain
permission and independent annotation before reporting performance.

Manifest: schema `pc-bench-manifest-v1`, nonempty version, dataset_kind
`synthetic_contract` or `human_verified_scan`, dictionaries array. Each book
has id, split (train/development/test), license, provenance, language, layout,
pages. Each page has id, source_file, source_sha256, truth_file, truth_sha256.
Files are relative to the manifest directory, cannot escape via symlink,
and actual selected-split bytes must match declared hashes. Duplicate book
IDs, page IDs within books and source hashes across all books are rejected.
Same-content duplicates are not allowed, even within one split.
Near-duplicates/reprints still require manual provenance review.

Truth JSON: schema `pc-bench-page-truth-v1`, source_sha256,
annotation_status (`human_verified` for scans, `synthetic_contract` for
fixtures), coordinate_space `canonical_column_v`, entries array of
{column: nonnegative integer, v: nonnegative integer, text: Unicode string}.
An empty verified page is represented by an explicit empty array.
Annotators must review all missed/spurious entries and geometry independently;
a saved automatic PDIC is not human verification.

Predictions JSON: schema `pc-bench-predictions-v1`, manifest_sha256 of exact
manifest bytes, full revision, config_sha256 and model_sha256 (document hash of
an explicit no-model descriptor for non-model modes), pages array, one record
per selected book/page with dictionary_id, page_id, source_sha256,
coordinate_space as above, status ok/failed, entries as above. Explicit
failed records must have empty entries, count all reference words as missed
and are separately tallied. Missing, extra or duplicate records fail.
No outcome-based filtering; freeze manifest before model comparison.

Geometry alignment uses the established same-column, monotone,
maximum-cardinality/minimum-displacement matcher; text cannot influence
matches. Report micro P/R/F1 and counts per book and pooled. Exact word
rate is reported among matched pairs, all reference entries and all predictions.
Also report micro counts/metrics by declared language and layout, and conditional
matched-position median and nearest-rank P95 absolute canonical V error. A zero
matched count produces null positional summaries. CER is
Unicode code-point Levenshtein, without normalization, both matched-only and
end-to-end (all missed reference characters as deletions, extra predicted
characters as insertions). Undefined denominators are null; inherited
empty/empty detection conventions remain explicit through TP/FP/FN.
CER may exceed 1. Real data provenance/label declarations require human
audit; this program cannot independently prove a license or annotation.
Use anonymized identifiers and labels if reports will be shared. No aggregate
across evidence classes. Pilot does not yet cover reading
order, crop quality or human time. The optional producer below starts actual geometry-only detector evaluation.

## Paired candidate comparison

`python scripts/pc_bench.py MANIFEST.json CANDIDATE.json --baseline BASELINE.json --split test --tolerance 12`

Both complete runs are independently validated against the same manifest,
source and truth digests. Report includes both run identities, pooled and
stratified candidate-minus-baseline deltas, page-level deltas, newly failed
and recovered pages, and explicit regression signals (increased missed or
spurious entries, edit count, failed status, or decreased exact texts).
The additive `reference_transitions` counts are reported per page and
pooled; `reference_transitions_by_dictionary` also reports those counts and
the number of pages with regression signals, new misses, or worsened matched
positions in each dictionary. Transition categories: matched in both, missed in both, newly matched, newly missed, and
improved/worsened/unchanged absolute canonical V error among references
matched by both runs. The exact same ordered reference indices are compared
after independent geometry alignment of each run. A new miss masked by
equal or improved net FN counts, or a worsened displacement of a jointly
matched reference, produces a regression signal. No individual coordinates
or entry text are emitted. Duplicate or ambiguous reference positions use
the existing deterministic tie-break; these counts describe matcher
assignments, not persistent prediction identity or independently adjudicated
physical-line transitions.
Undefined rates remain null. A pooled improvement does not erase a
regressed page. Regression signals are descriptive, not a statistical test
or release threshold. Model and configuration differences remain visible;
they may confound revision effects. No candidate is automatically selected. Use `--page-details` for
a single run's per-page metrics. Page identifiers must be anonymized before
sharing either report. Inputs remain read-only, and no text or file path is
emitted.

## Local prediction producer: ordinary geometry pilot

Run with an explicitly authorized local manifest, using the locked checkout:

`python scripts/pc_bench_detect.py MANIFEST.json --revision FULL_SHA --split development --columns 2 --character-height 26 > NEW_PREDICTIONS.json`

Use a new output file outside the dataset. This invokes the production ordinary
drawing/Layout detector on exact SHA-256-verified scan bytes, projects each
Entry's source XY to canonical column/V, and writes a complete prediction
record to stdout. No project open, saved PDIC, truth read, persistent detector
cache, SECTION file or OCR model is used. The fixed pilot settings apply to
all books, page index zero and no page-pair overrides. It is not full Profile
replay. Configuration digest covers the actual settings; revision is declared
by the operator, not independently verified. Use a frozen development set to
select settings, then test without tuning. Geometry-only rows intentionally
have empty text and the optional prediction_scope value geometry_only. The
evaluator emits null for text metrics in every stratum, and rejects comparisons
with full text runs. Legacy predictions without the field keep the existing
full-text report unchanged. Report P/R/F1 and coordinate errors, **not** CER
or exact word accuracy for these predictions. Empty successful pages and explicit
inference failures are distinct. Provenance faults or invalid adapter output
abort the run. The generic producer accepts trusted local callbacks; it is
not a sandbox or a network security boundary. The built-in pilot does not upload scans. Page-specific configuration adapters remain future work.

## Optional local Tesseract text pilot

Add `--text --tesseract-executable /absolute/path/to/tesseract --tessdata-dir /absolute/path/to/tessdata --language eng` to the producer command. This selects
only the existing production Tesseract marker-text enrichment channel,
with no Lens, Paddle, replacement rules, project sidecars or truth access.
The ordinary detector supplies coordinates; the text pass may reorder but
must preserve the actual Entry objects, original coordinates and multiplicity. Empty recognized words count as text errors,
not omitted markers. A page-level exception produces a failed page.
The explicit executable and selected language files (and tsv config when
present) are hashed before and after prediction. Model digest is not a
complete native dependency inventory or an independently signed model;
language order remains part of the settings digest. Use trusted local
executables and immutable language data. The temporary process environment
overrides are restored on exit. This mode is opt-in; the default geometry
producer remains unchanged. Native OCR integration and real-scan accuracy
require separately verified evaluation.

The installed-wheel native smoke also exercises a generated two-word page with
known marker coordinates, actual production text enrichment, and the PC-Bench
producer/evaluator. This is a seeded-marker synthetic integration contract,
not an assessment of automatic localization or real-scan text accuracy.
The fixture's declared hashes identify smoke metadata, not a release model.
