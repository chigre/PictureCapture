# Visual dictionary marker matching (no OCR)

In Draw > 图案样本（画/部）, select a tight crop of a real printed 画/畫
or 部 from the current page, choose the corresponding role and add the sample.
Multiple samples support print/font variants; up to eight per type.
The initial normalized-correlation threshold is 0.82, adjustable 0.60–0.99.
Samples and the threshold are stored in the project root's
picture_capture_dictionary_patterns.json; keep this file with the project.
The dialog uses canonical reading orientation, including rotation/mirroring.

The automatic auxiliary, SECTION and combined actions use only local
grayscale image correlation at five scales (82%, 91%, 100%, 110%, 121%), with
physical size tied to page width, column-restricted search and duplicate
suppression. They do not instantiate OCR, call Tesseract or fall back to
text recognition. Missing templates stop the action. SECTION uses the
first match in the unique middle column; auxiliary searches each column.
The line is placed above the matched glyph; actual title geometry should
be checked on real scans. Existing sidecars, preview and stale-image
publication guards remain unchanged.

The threshold and search bands are initial engineering defaults, not
validated optimum values. Body glyphs of the same shape and size may
still match; use a title-size sample and inspect preview results.
Synthetic images test the mathematical and scope contracts; the first
100 real pages must be evaluated before claiming production accuracy.


## Interactive calibration and batch approval

The sample dialog now shows stored glyph thumbnails, removes individual
samples, and previews matches on the current page without writing any line.
Optional sample-relative column position restricts matching to a band around
the captured position (±22% of column width). Uncalibrated samples retain the
broad search bands. Threshold values are normalized-correlation scores, not
probabilities. Low-contrast windows are excluded. The FFT uses smooth padded
sizes and bounded-height overlapping input tiles, preserving all valid output
rows; no OCR service is involved.

After batch matching, a graphical page review opens before final
confirmation. Red lines are new auxiliary proposals, blue lines are
new SECTION proposals, and dashed rectangles show their matched patterns
with similarity scores. All eligible pages are initially checked; operators
can deselect any page, including using select-none and approving only reviewed
pages. Failed, stale, and zero-candidate pages cannot be selected. Final
publication still verifies source revisions and companion sidecar versions.
This preview shows proposed boundaries, not a guarantee of display renderer
pixel equivalence. Real-page performance and false-positive rates remain
unmeasured.


## Individual approval and offline threshold capture

In the batch preview, click a proposed line or glyph rectangle to reject or
restore only that candidate. A partially selected page is indicated in the
page list. Existing auxiliary lines remain unchanged; auxiliary and SECTION
proposals may be selected independently.

For the first 100 real pages, use the project’s captured glyph samples and
a copy of the exact active settings:

```sh
python scripts/capture_dictionary_patterns.py /path/to/dictionary --settings /path/to/settings-copy.json --output /path/to/new-report --revision EXACT_CHECKOUT_SHA --limit 100 --threshold 0.78 --threshold 0.86
```

This calls the same read-only page proposal owner as the GUI, using the
project's stored threshold plus optional alternative thresholds. It records
the actual proposed additions, coordinates and scores, warnings, per-attempt
timing and image/settings/template hashes. Existing lines may suppress
duplicate proposals; counts do not represent all detected headings. Failed
attempts and short input batches remain explicit. The CSV leaves manual
missed/extra counts blank until a reviewer checks the original images.
The command does not publish any lines or modify the original project.
Compare only identical input pages and configuration snapshots. Do not
select a threshold based only on counts or claim performance without
independent real-page review. No real 100-page experiment was executed here.


Raw accepted matches before existing-sidecar suppression are now also captured.
For independent evaluation, prepare a JSON reference with format
picture-capture-visual-marker-reference-v1, project, mode, split
(development/validation), reviewer, label_source=independent_manual_review,
and pages. Each page must have page, image_sha256, canonical_size,
layout_transform, complete_page_reviewed=true, and markers consisting of
role (auxiliary/section), zero-based physical column, and intended line top_v
in canonical pixels. Record only the first true middle-column SECTION.
Review actual scans independently before viewing predictions; the reference
must include pages with zero targets. Freeze the pixel tolerance in advance.

```sh
python scripts/evaluate_dictionary_patterns.py report.json independent-reference.json --tolerance-px 6 --output evaluation.json
```

Six pixels is illustrative, not an optimized tolerance. The evaluator uses
the shared one-to-one ordered matching owner, reports TP/FP/FN separately
by role and threshold, signed Y errors and missed/extra coordinates, and
rejects incomplete pages or inconsistent images/geometries. It does not
select a threshold or equate saved-line additions with detection accuracy.
