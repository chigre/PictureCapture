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

## Phase 42: expanded typed field study

The shared allowlist now contains 35 fields (previous six plus 29).
Additional groups: ordinary_auto_layout and seven child switches;
layout_scale_enabled and seven field switches; follow_column_deformation
and three numeric tracking controls; analysis_denoise_enabled and
analysis_denoise_strength (off/weak/auto/strong); six CJK booleans and
integer context width 30–200%. Tracking bounds mirror the current
dimension resolver (radius 0.1–50%, block 0.1–25%, step 0.1–50%).
Boolean variants require JSON true/false, not 0/1; modes require exact
strings. OCR/CJK sweeps are disallowed in left_edge-only plans.
These are experiment guardrails, not recommended values.

Evidence hooks use actual owner return values: automatic applied field
mapping, scale factor and selected returned fields (only on reduced runs),
tracking analysis-pixel dimensions, path anchor counts, denoise mode and
adaptive removal profile, and available CJK context width. Relevant CJK
candidate inputs remain labelled contextual, not proven predicate execution.
A selected automatic row-padding field not applied is recorded, not assumed
to be measured. The scale detector cache may bypass the hook; environment
overrides and small pages may leave factor at 1. Denoise cache reuse may
bypass actual compute. No observation is not proof of inactivity.
Existing plans still work; older prediction evidence with only six fields
cannot satisfy the expanded batch contract and must be regenerated.
Seven additional synthetic test instances check typed values and actual
owner calls. No native scan results or changed production defaults.

## Phase 43: complete-run evidence matrix

Every successful report now includes parameter_evidence_matrix with one row
per allowlisted field, baseline coverage by evidence tier, explicit
not_varied fields, per-configuration page/project counts and TP/FP/FN
deltas, and per-page comparisons. Separate contextual/selected inputs,
derived values, and actual scoped return/reached-gate observations.
Automatic and scale field switches do not count as changed returned
geometry merely because a selected flag changes. CJK context width
distinguishes requested/effective percentage from actual sampled pixels;
denoise mode labels do not by themselves change numeric removal limits.
Actual ordered column path digests and automatic applied field mappings
add output witnesses. Value-set changes, visit frequency and coverage are
separate; unchanged entry values with changed marker/word output are
reported as reproducibility warnings. Never certify saturation, dead
parameters or causality from one page. A matrix error prevents publication
of a complete evaluation. Old runtime_comparisons remain compatible but
are not the more granular matrix. Eight new synthetic tests; no real scan
results. No additional parameter fields or production defaults this phase.

## Phase 44: paired project-level effect and reproducibility reports

A complete batch now includes paired_project_effects, separate for each
configuration, split and stratum. Calculate variant-minus-baseline pooled
precision, recall and F1 using identical page coverage. Report per-project
counts and deltas so large books cannot masquerade as independent pages.
An exploratory paired cluster bootstrap resamples projects, retaining all
their pages and both configurations, with fixed seed 67144 and 2,000 draws.
Intervals are suppressed below five independent projects, for undefined
point estimates, or if more than 5% of bootstrap denominators are undefined.
The five-project floor is not a power or adequacy claim. No p-values,
multiplicity correction, automatic ranking or optimal-range inference.
The same project in multiple strata contributes separately to each
descriptive stratum; these reports are not independent tests.

Also record identical_input_comparisons whenever the full detector-entry
settings SHA-256 equals its page baseline. Coordinate/word differences in
such comparisons are a reproducibility warning rather than an estimated
parameter effect. This is not a dedicated repeat-run experiment; native
model/runtime stochasticity remains unquantified. Boolean vs numeric echoes
are no longer accepted as evidence of the requested detector input.

## Phase 45: base geometry, layout mask and ink-gap fields

The allowlist grows from 35 to 56. Seven nominal geometry/scale fields,
bottom_y/crop_to_bottom_y/body_indent, fixed/detect columns, separator mode,
analysis threshold mode, darkness_threshold, shared separator refinement,
local ROI width/margin and four ink-gap settings are enabled. Nominal pixel
bounds are conservative study guardrails (not UI percentages or optimal
ranges); image geometry, Profile and auto-layout may override them.
Column count is 1–12, pixel bounds up to 100000, darkness RGB sum 0–765;
white-gap bounds use the model clamps. Legacy white-high/low and additional
valley/ink-top parameters are not yet added.

Evidence records returned canonical geometry, actual auto/scale values,
actual layout foreground mask shape/count/digest and fixed gray threshold
as a derived formula, actual local separator ROI bounds, shared refiner
shift and white-gap guard outcomes. A reached original-ink test is distinct
from the later three-row gap search: already-safe rows do not witness the
gap threshold. Context arguments remain context, not observed effects.
Body-indent and unvisited branches may have no evidence; returned geometry
does not establish that a specific nominal input caused it. The VB RGB-sum
anchor and existing-marker top-edge path are not instrumented by this batch.
Older 35-field prediction files require regeneration. Ten synthetic cases,
no native experiments or production default changes.

## Phase 46: independent repeatability diagnostic

Use the same frozen sensitivity plan, but a distinct development-only runner:

```sh
python scripts/run_parameter_repeatability_study.py plan.json --repeats 3 --output-dir repeat-baseline
python scripts/run_parameter_repeatability_study.py plan.json --repeats 3 --config baseline --config score3 --output-dir repeat-variants
```

Two to ten repeats; baseline only by default, or explicitly declared
configurations including baseline. Every round contains the same jobs in
a reproducible shuffled order (seed 67146). Each uses the existing child
process / frozen input / temporary OCR cache runner. No validation repeats
or reuse as a selection freeze. This diagnostic does not automatically
select parameters or modify the sensitivity report.

For each exact page/configuration, verify input hashes and full detector
entry hash/values across repeats. Compare all pairs, not only repeat 1:
coordinate and coordinate+word multisets, evidence row values/counts,
runtime outcome counts, TP/FP/FN differences against the fixed independent
reference; separately report timing min/median/max/range. Repeated runs
are not independent projects or new sample size. No CI/p-values or
variance subtraction from parameter effects. Different input hashes,
failed attempts or incomplete groups block the completed summary; all
attempt artifacts remain available. Model cache/hardware load and model
binary/environment identity are not controlled. Eleven synthetic tests
only; no actual native repeatability measurement.

## Phase 47: VB, recognition-band and valley parameters

74 fields (56 + 18). Adds six VB controls (white thresholds, upward ratio,
right divisor, whitespace adjustment, support brightness), nine OCR controls
(recognition width/margin, left tolerance, height/gap ratios, four header
controls), and three shared refinement controls (search ratio, band radius,
safety pixels). Bounds are experimental guardrails, not recommended values.
Ordinary plans now explicitly allow shared paddle_* separator controls
instead of rejecting by prefix. OCR-only and previously restricted CJK
fields remain excluded from ordinary-only plans.

VB evidence distinguishes full-white return from actual fallback score
callback and optional extra-white probes; sorted threshold inputs are
derived, not automatically reached, and result/offset are observed. Support
brightness returns may include bounds rejection. Recognition-band width
ratio is observed only on non-explicit-width sampling; explicit separator
bands bypass it. Header cutoff output and derived threshold are distinct;
disabled/too-small paths do not witness ink threshold. Left-limit diagnostics
are observed; height/gap inputs remain context because legacy rounded
features do not expose exact gate decisions. Normal valley actual radius
and band radius are separate from adaptive CJK safety-pixel diagnostics.
Existing-PDic top-edge refinement remains outside standalone page capture.
Ten synthetic tests; no real page results or production parameter changes.

## Phase 49: explicit runtime outcome evidence contract

Both isolated batch runners reject absent or malformed outcome mappings before
scoring. Outcome names must be nonblank strings and counts nonnegative JSON
integers (booleans and floats are not counts). Explicit empty mappings and
zero counts remain valid; repeatability compares actual mappings without
substituting an empty mapping for missing data. Older incomplete synthetic
predictions must be regenerated. This validates evidence structure, not
whether the tracer observes every applicable gate. Fourteen synthetic test
instances cover invalid outcomes, zero counts and isolated outcome drift;
no new study fields, production settings or native results.


## Phase 50: existing-PDIC top-edge owner contract (synthetic witnesses)

The independent page-detection runner does not exercise the explicit PDIC
refinement action. Its existing-entry geometry owner calls the top-edge
routine with transformed marker coordinates, effective character height,
page bounds, and the fixed-half-gutter band (including in the normal
ink-top path). It subsequently maps back to source coordinates and retains
the original entry text. The leaf receives six shared settings, but their
semantics differ from the automatic separator path:

| Setting | Actual existing-marker semantics |
| --- | --- |
| separator_y_max_shift_ratio | Clamp 0–1.5, round times row height; zero is a no-op |
| paddle_separator_search_ratio | Clamp .05–.80, minimum radius 2px; scan extends by max(radius, hard shift) plus asymmetric row-height padding |
| paddle_separator_safety_px | Minimum gap max(1, integer pixels); actual white/valley candidate may be farther away |
| paddle_separator_column_margin | Nonnegative integer, capped per side at one tenth of the supplied band; only full-column ROI |
| paddle_separator_roi_width_ratio | Clamp 10–100%; anchor width has 12px floor and row-height cap, then clips at the right bound; full-column ROI unchanged |
| paddle_separator_band_radius | In this leaf, any positive value enables a single-row gap bridge, not a variable smoothing radius |

The existing regression file adds five synthetic tests on the real leaf:
margin saturation, independent anchor/full-width ROIs, search-window
saturation under the hard shift, zero vs positive bridge semantics, and
hard shift/page lower-bound protection. These tests do not exercise
whole-project persistence, GUI, LayoutRows, or native scanned books, nor
establish best ranges or dead parameters. No production logic, defaults,
or existing standalone allowlist changes. Separate existing-marker study
coverage must bind original marker and geometry inputs, not treat the
detector's newly generated marker list as the original PDIC.


## Phase 52: reciprocal existing-marker refinement guard

A synthetic three-rectangle example produced a two-cycle (20→16→20)
because moving the anchor observation window changed Otsu from 150 to 105
and the detected ink top from 36 to 40. Preserve the original single-pass
algorithm and evaluate its proposal once at the proposed coordinate using
the same fixed geometry/settings. Reject an immediate reciprocal move
with a non-verified reason and zero actual shift; nested diagnostics
retain both proposals. An unchanged first pass incurs no second scan.
No changes to ink safety gates, ranking, per-invocation move limits,
persisted fields or default values. This guarantees no immediate
two-cycle at the leaf with identical fixed inputs, not convergence across
geometry changes or longer cycles. Same-direction bounded progress is
still allowed. The second scan adds work to moved markers; native project
latency and GUI acceptance remain outstanding.

Seven added synthetic test instances cover both ends of the known cycle,
normal movement/no-op, bounded progress, and no-op scan count. An isolated
leaf probe on 1,500 seeded synthetic cases compared previous/new output
and diagnostics: 1,499 exact matches and one reciprocal move rejected;
all new outputs respected bounds, and all verified white outcomes passed
their actual three-row tolerance. 44 cases still advanced toward the
same detected top on a second invocation. Local test settings were an
explicit substitute for AppSettings; full repository CI and native image
results remain separate.


## Phase 53: exact three-row candidate scoring optimization

Replace per-candidate NumPy slicing and reductions with three Python integer
counts. The existing candidate bounds imply 1 <= i <= len(full_ink)-2;
the full ROI and scan interval share their row count, so all three indices
exist. Retain the sum for ranking and the independent per-row tolerance
checks for the white gate (not a tolerance on the total). This also applies
to the reciprocal check; no changes to candidate selection, thresholds,
bounds, rejection reason or default settings.

Four new synthetic test instances cover the per-row versus total distinction
and clipped scan intervals. Sixteen isolated pytest instances passed using
the same explicit substitute settings as earlier probes, not AppSettings.
All 1,500 original seeded cases and 600 additional cases (including narrow
ROIs, clipped bounds, noncontiguous views and 1200x800 images) matched the
previous leaf exactly, including complete diagnostics. In seven alternating
sweeps of the original 1,500 cases, median elapsed time was 206.52 ms before
and 170.10 ms after (17.6% reduction; noisy, synthetic leaf timing only).
Native project throughput and full application regression remain separate.


## Phase 54: fixed-geometry existing-marker trajectory core

The new offline core `scripts/study_existing_marker_trajectory.py` operates
on a caller-supplied canonical uint8 grayscale page, an ordered list of
existing markers and an effective settings object. Each marker includes
a stable ID, lane ID, unchanged word, initial x/y, line height, column
and page bounds, and an inclusive independently reviewed acceptable Y
interval. No OCR, generated-marker matching, or project writes. This is
a component of the future frozen-input study, not a PDIC reader or
end-to-end project workflow. Reference independence and image/geometry
hashes still need to be established by a manifest/runner.

Each hypothetical page step calls the actual ink-top leaf at the current
Y with fixed remaining inputs. Preserve the original word and x, validate
the returned Y and single-step displacement, record full diagnostics,
coordinate collisions and strict same-lane order inversions relative to
the original ordering. Equal-Y pairs are not classified as inversions.
Stop at a fixed point, repeated page state, proposed collision (do not
accept the colliding page), or the predeclared step cap (1–20).
Report net and cumulative displacement separately and distance to the
reviewed interval before/after. Inversions are descriptive, not claimed
to be rejected by the actual save guard. A fixed point is not necessarily
accurate. Repeated movement can exceed the original one-step budget;
that is measured rather than hidden.

Twelve isolated synthetic pytest cases passed (0.12s) with the real
phase 53 ink-top and grayscale histogram blobs and explicit substitute
settings. Two exercise real image/marker trajectories; others exercise
synthetic rejection, collision, cycle and malformed inputs (injected
leaf outcomes in selected tests). The original image, settings and
marker rows are unchanged in the real-leaf test, including Unicode word
identity. No native book, real PDIC binding, source/canonical mapping,
simplified companion validation, GUI or save transaction tested here.


## Phase 55: frozen source bytes and existing-PDIC identity binding

The single-page development-only CLI is
`python scripts/run_existing_marker_study.py plan.json --output report.json`.
The plan format is `picture-capture-existing-marker-plan-v1`, with revision
declaration, transform, max_steps, four path/SHA-256 specifications (image,
pdic, reference, effective_settings), and baseline plus one-factor variants.
The effective settings JSON must contain exactly the six leaf settings,
using the existing typed study bounds. Duplicate effective configurations
and variants identical to baseline are rejected. The reference format is
`picture-capture-existing-marker-reference-v1`: source image and PDIC
digests, source size, transform, project/page/reviewer, development split,
declared independent manual review and complete_page_reviewed=true.
Every row contains zero-based pdic_index, exact source_xy and word, ID,
lane, line height, canonical column/page bounds and inclusive acceptable_y.

Read and hash the actual captured bytes once; use the production
parse_pdic_bytes decoder/parser and LayoutTransform point and image
functions. Bind each reviewed row in original PDIC order; derive canonical
coordinates from stored source positions rather than trusting supplied
canonical positions. Run each variant on the same read-only grayscale
array and original marker list, with explicit effective settings; inverse
map final positions into source pixels. Output is an exclusively created
JSON report, never a rewritten PDIC. A failed run does not produce a
completed report. Nineteen synthetic regression instances cover four
transforms, two encodings, identity preservation and invalid inputs;
full CI execution remains required.

This is a fixed-geometry development diagnostic, not the production
analysis preparation, Profile/LayoutRows resolver, companion-sidecar
guard or a project save transaction. Reviewer independence is declared
and not authenticated; no validation split or parameter selection. No
real scanned-book data or production parameter changes.


## Phase 56: paired multi-page development comparison

`python scripts/run_existing_marker_batch.py batch.json --output report.json`
uses a `picture-capture-existing-marker-batch-v1` manifest with declared
revision, step cap, common named configurations and at least two pages.
Each page declares project/page identity and a path/SHA-256 of its frozen
single-page plan. Use the captured plan bytes directly (no reopening after
hash validation). Child plans must match revision, cap and configurations;
effective baseline settings may differ by page but remain visible.
Each source image byte digest and declared project/page pair must be unique.
This is exact-byte deduplication, not visual duplicate detection.

The attempt ledger retains every declared page. An input, runtime or identity
failure prevents aggregate comparison; no failed page becomes an empty
prediction. Retain all successful page reports. Report both first accepted
step and final accepted trajectory interval error (a colliding proposal is
not accepted), in-range counts, paired final improvements/worsenings against
baseline, cumulative displacement, termination counts and inversion flags.
Distinguish marker-weighted and page-equal descriptive means. The latter
does not account for within-project clustering. No statistical inference,
automatic selection, or validation split yet. Nine synthetic regression
instances added; execution requires CI. No production changes or native data.


## Phase 57: project-disjoint split design and manual selection freeze

Use `scripts/run_existing_marker_split.py DESIGN development|freeze|validation`
with `--output` for each action; freeze requires `--report`, `--selected`
and `--reviewer`; validation requires `--report` and `--freeze`.
The design format `picture-capture-existing-marker-design-v1` binds both
batch manifests by path and SHA-256. Both must declare identical revision,
step cap and configurations. Read frozen child plans for project and image
digest leakage checks before running either split; no validation images or
reference labels are evaluated during development. Project identity is
declared; exact image-byte checks do not detect transformed/reencoded copies.

Require complete development ledger for the exact design, matching ordered
page identity, plan/input hashes, configurations and recomputed aggregate.
The freeze binds exact design bytes, development report bytes, validation
manifest and an explicit nonbaseline selection/reviewer. Validation executes
only baseline and the selected variant, with actual validation reference
split checked in each page. Standalone single/batch CLIs remain development
only. Common configuration equality is type-sensitive via serialized JSON.
Ten synthetic test instances added; not executed locally. This is a
content-integrity workflow, not authenticated reviewer approval, proof of
prospective registration, protection against deliberate editing of all
artifacts, or verified source checkout. No native results or production
setting changes.


## Phase 58: independent annotation templates and project-equal metrics

`python scripts/prepare_existing_marker_reference.py IMAGE PDIC --project ID
--page ID --split development --transform identity --output reference.json`
reads original bytes using the existing PDIC parser and reversible transform.
The template binds image/PDIC hashes and every ordered row, including Unicode
words. All reviewer-supplied lane, geometry and acceptable-Y labels are null,
reviewer blank, provenance null and completeness false; the original canonical
point is a review hint, not a label. Review the actual page and fill all fields
independently before accepting the template as a study reference. Empty,
duplicate-coordinate and out-of-source PDICs are refused. Output is exclusive
creation; no input changes. No automatic review or geometry estimation.

Batch reports now also give project-equal mean interval errors and in-range
fractions at initial, first and final accepted states. Within each project,
pages are equally weighted, then projects equally weighted. Individual project
summaries retain page and marker denominators; marker-weighted and page-equal
metrics remain. This descriptive summary is not cluster-adjusted inference.
Because the freeze recomputes aggregates, regenerate old development reports
under the declared new revision before freezing rather than mixing versions.
Eight synthetic test instances added; not executed locally. Native data,
production normalization and real save transaction remain outside this scope.


## Phase 59: offline visual reference review

Run `python scripts/render_existing_marker_review.py IMAGE PDIC --project ID
--page ID --split development --transform identity --output review.html`.
Open the generated HTML locally. It contains the canonical grayscale image
at original pixel resolution and the same exact-byte reference template.
No remote resources, predicted coordinates, automatic labels, or project
writes. Image and reference are encoded as data; user strings are rendered
via textContent, not markup. Original and review positions are distinct.
Zoom, marker navigation, original-line visibility, manual interval picking,
editable geometry and explicit previous-marker geometry reuse are provided.
Each row must pass geometry/interval checks and be explicitly confirmed;
any input edit removes confirmation and clears page attestation. A complete
export requires all rows confirmed plus reviewer and independent-review
attestation. Draft export always remains incomplete. No automatic session
persistence or draft import; reviewers must export before closing.
Local HTML is sensitive project content; keep it within the authorized
project environment. Full-resolution embedding may be costly for very
large scans. Five synthetic renderer tests added; no browser interaction
or native project acceptance verified yet. No changes to production save,
parameters, or algorithm.


## Phase 60: explicit draft restore and Chromium interaction smoke

Draft JSON now includes a versioned review_session with confirmed row
indices and current row. Restore checks exact immutable page identity,
image/PDIC digests, transform, source size and each row's ordered identity,
word and original coordinate. Validate draft types and all confirmed row
geometry before committing any state; malformed import leaves current state
untouched. User explicitly confirms replacement; page attestation always
resets, and editing reviewer also resets attestation. Only drafts with
versioned session metadata can be restored; phase 59 drafts are not
supported. Drafts remain incomplete, complete exports omit session metadata.
This is integrity/type checking, not authentication of manual review.

Local Chromium 144/Playwright exercised the exact phase 59 and phase 60 HTML
blobs with synthetic payload: pixel picking (100% and 150%), geometry reuse,
draft download/import, current row and partial interval restoration, six
invalid draft rejections without state loss, complete export and invalidation
on reviewer or row edits. No JS errors or HTTP(S) requests observed.
Local file navigation was blocked by environment policy; test used
about:blank/set_content and in-browser file input/download, not file://.
The optional smoke script is provided for reproduction; it is not a new
mandatory app dependency or CI gate. No automatic saving or native book
review, no production algorithm/settings/PDIC changes.


## Phase 61: review-to-frozen-plan preflight and integration smoke

`python scripts/prepare_existing_marker_plan.py IMAGE PDIC --reference REF
--effective-settings EFFECTIVE --configurations CONFIGS --revision REV
--max-steps 5 --output PLAN` accepts a completed reference, six effective
leaf settings and a JSON array of named baseline/one-factor configurations.
The generated plan records local absolute paths and exact file hashes.
Reuse the single-page runner's factored prepare_frozen to validate the
captured bytes, original identity, grayscale geometry and every review
interval, without evaluating any refinement, including validation pages.
Any input changed during preparation is rejected by frozen-byte checks.
The runner still requires the selected configuration for validation execution.
Plans are local (recreate or rebase paths if moving inputs); no input writes.

The optional Chromium smoke now renders actual synthetic source image and
UTF-16 PDIC through the real renderer, exports the reviewed JSON, builds
the frozen plan and calls the actual trajectory runner for baseline/gap4.
Assert original file bytes unchanged and expected synthetic interval errors.
Six new Python regression instances cover preflight without algorithm calls,
both splits and invalid reviews; new tests and expanded browser smoke
have not been executed here. This is not native book acceptance. Existing
repository acceptance documentation explicitly states original full-resolution
dictionary scans are not in the repository. Real source data and independent
human labels remain prerequisites. No production settings or algorithm changes.


## Phase 63: persisted-unit study contract (not UI input percentages)

Exact source review of profile/settings_model.py, geometry/layout_percent_helpers.py
and ui/settings/field_form_runtime.py confirms the Settings Center converts
image-relative percentages to integer source pixels on save. The OCR
left tolerance separately converts percent of configured column width to
integer pixels. The study runner assigns stored AppSettings values directly,
after migration; there is no second percent-to-pixel conversion. Therefore
the existing integer allowlist is intentional, not a type mismatch.

Run `python scripts/study_parameter_schema.py` to print the explicit
machine-readable study input contract. It exposes the existing types and
experimental bounds for every allowed parameter, distinguishing source pixels,
converted UI denominators, native percentages, fractions and line-height
multiples. For fields without a specifically reviewed unit the description
says native_setting. No accepted bounds, defaults or runtime assignments
are changed. In particular do not narrow pixel bounds to 0–100 because a
GUI field shows percent, or interpret the broad experimental bounds as a
recommendation. Example: on a 2000px-high page 1.3% character height means
26 source pixels; on a configured 700px column 34px tolerance is about 4.86%.
Pass 26 and 34 respectively to the study, not 1.3 or 4.86. Effective
geometry may subsequently change through page adaptation.

Source inspection found no int/float mismatches among the 54 directly
declared fields; 20 additional expanded keys are boolean flags. Seven
regression instances check the live model default types, production
conversion map, direct pixel assignment and percent/fraction distinction.
Tests not executed locally; CI required. No inference about empirically
optimal ranges or native scanned-page sensitivity.


## Phase 64: distinguish configured values from effective manual controls

The Settings Center now separates the six common/manual refinement controls
(four daily, two expert) from the four automatic white-gap expert thresholds.
All ten remain editable, including inactive thresholds for future use.
Live notes explain the automatic switch, zero manual movement budget, minimum
1px manual clearance, and the one-row bridge (all positive radii equivalent
only in the manual leaf). No settings are rewritten, disabled or removed.
The study input contract adds fourteen branch-scoped dependency notes, including
the automatic OCR header cutoff switch. Do not treat a branch condition as
global proof of an unused parameter.

The existing-marker single-page report also records a derived numeric-control
dictionary for every marker and comparison to the same marker's baseline.
It mirrors the current ink-top leaf: rounded movement limit, minimum clearance,
10% edge exclusion cap, clipped short-anchor width, combined observation
radius and one-row bridge. Zero movement short-circuits. Equal derived controls
are a fixed-geometry diagnostic, not an accuracy result; unequal controls do
not imply different Y. All original experiments still execute. Batch summaries
count equal-control markers and wholly equal-control pages; absent historical
evidence is null, never interpreted as zero. Regenerate earlier development
reports before freeze because aggregate shape changes. Production leaf logic
and settings defaults are untouched.

Local independent assertions exercised the pure derived-control helper;
the actual leaf parity and integration regression suite is added for CI,
not locally executed. Six synthetic parity pairs (16 images, four initial
positions each) and six further regression instances cover the control
signature, UI grouping, status, study and batch reports, and scope metadata.
Native project data and Tk human acceptance remain pending.
