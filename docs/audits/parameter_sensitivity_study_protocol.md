# Frozen parameter sensitivity runner (phase 40)

Use independently reviewed reference files from the page detection study.
The first batch supports six numeric fields; the bounds are experimental
guardrails, **not empirically established optimal ranges**.

| Field | Allowed experimental bounds |
| --- | --- |
| paddle_rec_score_threshold | 0–1 |
| paddle_min_candidate_score | 0–12 |
| paddle_boldness_ratio | 0.5–3 |
| paddle_alignment_min_similarity | 0–1 |
| paddle_alignment_y_tolerance_ratio | 0.35–1.5 (conservative study bound) |
| separator_y_max_shift_ratio | 0–1.5 |

Choose values and fixed matching tolerances before evaluation. Alignment
and geometry have branch-specific clamps; an entry setting reaching the
detector does not prove a changed algorithm result. One factor per variant.
Keep all other settings, rules, Profile, mode, image bytes and page indices
fixed for each page. Local-only OCR; no production configuration writes.

Plan JSON structure (illustrative, replace hashes and paths; both splits
must contain independent projects):

```json
{
  "format": "picture-capture-sensitivity-plan-v1",
  "mode": "paddleocr",
  "revision": "EXACT_CHECKOUT_SHA",
  "tolerance_u": 10,
  "tolerance_v": 6,
  "timeout_seconds": 300,
  "configurations": [
    {"name": "baseline", "overrides": {}},
    {"name": "score3", "overrides": {"paddle_min_candidate_score": 3}},
    {"name": "score7", "overrides": {"paddle_min_candidate_score": 7}}
  ],
  "pages": [
    {
      "page_index": 0,
      "image": {"path": "scan-a.png", "sha256": "REPLACE"},
      "settings": {"path": "settings-a.json", "sha256": "REPLACE"},
      "reference": {"path": "reference-a.json", "sha256": "REPLACE"}
    },
    {
      "page_index": 0,
      "image": {"path": "scan-b.png", "sha256": "REPLACE"},
      "settings": {"path": "settings-b.json", "sha256": "REPLACE"},
      "reference": {"path": "reference-b.json", "sha256": "REPLACE"}
    }
  ]
}
```

Optional rules/profile use the same path+sha256 object, with explicit rules
if a Profile is supplied. Paths are relative to plan or absolute. Reference
files declare the split. SHA-256 of exact input bytes is required. Check
alternate editions/scans manually; exact image digest only catches duplicates
of identical bytes. Revision and reviewer are operator declarations.

```sh
python scripts/run_parameter_sensitivity_study.py run plan.json --split development --output-dir dev-run
python scripts/run_parameter_sensitivity_study.py freeze plan.json dev-run/report.json --selected score3 --reviewer reviewer-1 --output freeze.json
python scripts/run_parameter_sensitivity_study.py run plan.json --split validation --freeze freeze.json --development-report dev-run/report.json --output-dir val-run
```

The selected configuration in the example is illustrative, not a result.
Choose based only on development evidence and a predeclared metric; the
tool never ranks or selects automatically. Freeze binds exact plan and
development-report bytes. Validation runs baseline plus one chosen variant,
not the whole grid. This is a workflow guard, not a cryptographic signature
or enforcement against deliberate repeated validation.

Each attempt launches a child Python process, copies inputs with digest
verification, and uses a temporary OCR cache. Timeout or engine/parse/error
is a failed attempt, not an empty prediction. No retries, no silently dropped
pages, no completed evaluation if any planned attempt fails. The output
directory must not exist; run-plan and per-attempt files survive interrupted
runs, and a missing report means incomplete. No automatic resume. Successful
predictions include original input file hashes, loaded baseline values,
post-migration detector-entry values, overrides and an entry-settings hash.
A variant equal to the loaded baseline is listed as unchanged; internal
adaptive behavior/clamps remain separate. All runs are sequential and use
fresh process/cache; wall time inside detector excludes process startup,
input read, and copying. Machine-local model caches may persist.

Result uses the existing independent full-page evaluation: same exact
reference bytes/page coverage, pooled detection counts, coordinate errors,
spelling and runtime. Native real-page experiments, robust sample selection,
uncertainty and best practical ranges remain unvalidated. The synthetic
tests only verify orchestration and data contracts.

## Runtime evidence (phase 41)

Capture includes scoped runtime_evidence and instrumented_detector_wall_ms.
Filter input with retained normal rows, reported rounded visual thresholds,
actual pairing arguments, source-derived pairing/fusion limits, and actual
Layout adapter max_move diagnostics are distinct evidence types. Empty
filter pools cannot distinguish absent input from threshold rejection.
The existing-marker alignment path is not called by this standalone study.
OCR valley search, adaptive CJK rescue and white-gap guard have separate
limits; separator_y_max_shift_ratio is not a universal maximum.

Completed reports compare each variant with its page baseline using observed
value sets per site, site coverage changes, and final marker coordinate/word
multisets. Identical sets or output on one page do not prove a parameter dead.
Not-observed is explicit. Tracing adds runtime overhead and does not establish
causal effects or an optimal range. Missing evidence fails the new batch run.

Additional phase 41 call-through witnesses distinguish:
- Final multiline-repair pool size, retained ordinary line_count (or empty
  return), removed count, all-filtered versus no input. Unknown/multiple
  repair calls or missing count stay unresolved; no candidate row-count
  reconstruction after CJK projection rescue.
- Actual local fuzzy-score callbacks and eligible scored edges. The derived
  floor is separately recorded as reached only when a fuzzy score was
  computed; exact anchors alone do not establish gate execution.
- Actual visual-rescue threshold resolution after semantic/enabled guards,
  separate from rounded diagnostic threshold fields. Record skipped numeric
  gate, numeric gate pass/fail, exact returned confidence/boldness thresholds.
All are scoped offline spies, not exhaustive instrumentation. Counts may
include pre-pair and final-pair calls; do not interpret them as unique words.
Three additional tests exercise actual filter/pair/rescue owners on injected
OCR observations without native inference.
