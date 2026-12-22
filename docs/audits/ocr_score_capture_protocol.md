# Offline OCR score capture and manual label join (phase 37)

Run in a separate process from an exact checkout, with local OCR engines
installed. This is a standalone OCR-drawing page capture, not the current GUI
project workflow. It intentionally does not apply existing SECTION/PPP masks,
manual overrides, or combined-mode fusion. Use a copy of the project's
effective settings, set detection_method to paddleocr and Lens off; pass the
project rule file and custom Profile explicitly (an empty rule file is allowed).
The page index is the original zero-based project position, including AB
parity. Record the actual checkout revision, installed models and executable
versions externally. The revision argument is an operator declaration.

```sh
python scripts/collect_ocr_score_study.py capture --image scan.png --settings settings-copy.json --project book-a --page 001 --stratum latin --split development --page-index 0 --revision EXACT_SHA > capture-a.json
python scripts/collect_ocr_score_study.py review-packet capture-a.json > labels-a.json
```

Use the source image and the capture's source_xy marker locations, OCR text
and engine identity to independently label each row. The template contains
null decisions, never inferred labels. Set reviewer to an anonymized reviewer
ID; include true/false explicitly, and record the reason for every exclusion.
For candidate rows assign is_headword. For quality pairs first establish
same_physical_headword=true and label left/right spelling correctness
independently. If they refer to different entries, exclude with a reason.
Do not judge correctness from score or OCR accepted status. Use the review-packet output without opening the scored capture: it contains
only source coordinates, column, OCR text and lemma for each observation,
not score, q, confidence, features, accepted state or engine name. Left/right
pair orientation remains fixed, so text or repeated orientation can reveal
engine identity; masking is not proof of randomized blinding. Use the original
image matching source.image_sha256. The old labels-template command remains
available for decision-only files. No automatic nearest-PDic or candidate-ID join.

Repeat for independent validation projects, then:

```sh
python scripts/collect_ocr_score_study.py join --pair capture-a.json labels-a.json --pair capture-b.json labels-b.json > study.json
python scripts/evaluate_ocr_score_ablation.py study.json > report.json
```

The collector uses scoped call-through spies on production filter and quality
scorers, matches sequential normal-filter diagnostics to snapshots with
count/score checks, and retains their actual row object identities until the
pre-compaction report. Only retained PSM variants are emitted; CJK special projection-score rows
are counted separately, not reconstructed. In-place CJK rescue consumes the
original scored-row slot but excludes its changed score from the candidate
study; newly appended rescue rows have no ordinary snapshot. Capture summary
records skipped Tesseract columns, per-engine candidate counts and paired
quality observations. A skipped column is not a failed engine result. Quality
snapshots are bound to the actual pair object and engine prefix. Any missing
identity, out-of-page coordinate, failed secondary variant, or ambiguous
snapshot fails the capture; a page can be excluded only with documented reason.
No live project cache or PDIC writes: input image bytes are frozen, settings,
rule and optional Profile copies and generated cache live in a temp directory.
Engine model infrastructure may write its own machine-local model cache.
No Lens is used. Source image/text may be sensitive; keep captures local.

The manual join requires the SHA-256 of the exact capture bytes, each row ID
exactly once, reviewer declaration, explicit inclusion or exclusion, and
confirmed physical identity for pairs. Identical image bytes and repeated
project/page keys are rejected; all captures (even fully excluded pages)
must keep a project within one split. Duplicate JSON keys and non-finite
constants are rejected. Exclusion IDs and reasons remain in the joined study;
the phase 36 evaluator independently checks included project split leakage
and feature/label types. It cannot prove that the
reviewer actually inspected the image or that alternate scans are independent.
Capture IDs identify this frozen observation set, not durable PDIC identities.
Native OCR and real page capture have not been executed in this change;
synthetic tests include the actual filter with injected OCR records,
in-place/append rescue association, masked packet roundtrip and join rules. The experiment is
candidate-pool scoring/ranking, not end-to-end page recall or GUI acceptance.

For missed headwords and final marker geometry, see [independent page evaluation](page_detection_study_protocol.md); score capture is not a substitute for that protocol.
