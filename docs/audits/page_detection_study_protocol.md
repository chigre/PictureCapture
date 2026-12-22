# Independent full-page detector evaluation (phase 39)

The earlier score ablation evaluates only emitted candidates. This tool
evaluates final markers from a standalone page detector against a complete,
independent manual reference. It also accepts prediction files conforming to
the documented format. It does not treat saved PDIC or auto markers as truth.

## Reference first

```sh
python scripts/evaluate_page_detection_study.py reference-template --image scan.png --project book-a --page 001 --stratum latin --split development --transform identity > reference.json
```

Review the entire source image before looking at predictions. Fill reviewer
ID, disjoint rectangular half-open source lanes with id and source_box
[x0,y0,x1,y1], and every true marker with id, lane, source_xy [x,y], word
(use empty word if spelling not evaluated). Assign lanes independently of
detector geometry. For curved or irregular columns, carefully choose
nonoverlapping rectangular regions; complex overlapping layout is outside
this first protocol. Empty lanes and markers are valid for a verified blank
page. Set complete_page_reviewed=true only after checking all page regions.
Choose the actual reading transform (identity/mirror_x/rotate_ccw90/
rotate_cw90) independently; the existing LayoutTransform maps source
coordinates to U/V. Freeze reference bytes and matching tolerances before
looking at predictions.

## Capture and evaluate

```sh
python scripts/evaluate_page_detection_study.py capture --image scan.png --settings settings-copy.json --project book-a --page 001 --stratum latin --split development --mode paddleocr --config baseline --page-index 0 --revision EXACT_SHA > predicted.json
python scripts/evaluate_page_detection_study.py evaluate --pair reference.json predicted.json --tolerance-v 6 --tolerance-u 10 > result.json
```

The sample tolerances are illustrative, not recommendations. Use original
source pixels, independently predeclared per study. Capture modes left_edge,
paddleocr and combined use actual final detect_entries return, copied input
settings/rules/Profile, temporary OCR cache, no source image path and no
manual overrides or project SECTION/PPP. Pass explicit rules/Profile if
needed. Disable Lens; a reported secondary engine error fails capture rather
than being treated as successful output. Machine-local model caching may
occur. First-call wall time excludes reading image/settings, and includes
local detector/cache overhead, not a controlled cold/warm performance test.
Record engine/executable versions, hardware and exact revision externally.
No native scan has been run in this change.

Repeat --pair for all pages/configurations. Multiple configurations must
cover identical page identities and exact reference file bytes; duplicate
configuration/page, duplicated image bytes across distinct pages, and project
split leakage are rejected. Page-specific settings hashes are retained
rather than assuming every page uses identical settings. No missing or failed
run is imputed; report attempted/excluded pages externally and do not silently
drop failures. Development and validation results are separate (one split
alone is allowed for a frozen study). Do not choose parameters on validation.

One-to-one monotone matching in independent lanes maximizes count then
minimizes total absolute V error, subject to both U/V tolerance. Predictions
outside all lanes count as FP. Unmatched truth counts as FN even if no OCR
candidate exists. Possible duplicate FP means an unmatched prediction had a
valid edge to a matched truth; this is a diagnostic, not human proof. Exact
duplicate source points are counted separately. Outputs include per-page
matched IDs, missed/spurious positions, signed U/V and source X/Y errors,
median absolute error and nearest-rank P95, pooled counts/precision/recall/F1,
count-exact page rate (not zero pixel error), matched-word exact fraction
(case-sensitive, nonempty truth only) and runtime summaries. Undefined
denominators are null, including empty/empty F1; verified blank pages still
count toward count-exact page rate. No optimal-range or significance claim
is made. Full native GUI and project workflow acceptance remain separate.

For a frozen one-factor batch comparison and development-only selection, see [parameter sensitivity runner](parameter_sensitivity_study_protocol.md).
