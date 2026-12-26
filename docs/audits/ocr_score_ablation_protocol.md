# OCR score-only ablation protocol (phase 36)

Run from the checkout:

```sh
python scripts/evaluate_ocr_score_ablation.py /path/to/study.json > /path/to/report.json
```

Optional repeated `--threshold 5.5 --threshold 7` specifies a fixed score grid
within the current UI range 0–12. Default grid is 0, 1, 3, 5.5, 7, 9, 12.
The script calls the real production pure scoring functions, not a second
copy of the arithmetic. No production setting or artifact is modified.
Do not redirect output onto the input.

Input JSON object: `format: "picture-capture-score-study-v1"`,
`dataset_kind: "human_reviewed"` (or `"synthetic"` for fixtures), `rows: [...]`.
Each row requires globally unique `id`, `project`, `page`, `stratum`,
`split: "development" | "validation"`, and `label_source: "manual_review"`
(or `"synthetic_fixture"` for a synthetic dataset). Use stable anonymized
project identifiers. All pages from a project must be in the same split.
Keep alternate scans/editions of the same material together too; the tool
cannot recognize them automatically.

Two row kinds:

- `kind: "candidate"`, `is_headword: true | false`, `features`: exact
  primitive snapshot of all twelve CandidateScoreFeatures fields. Use
  `dataclasses.asdict(snapshot)` from the actual score_candidate call.
- `kind: "quality_pair"`, `left_correct` and `right_correct`: independently
  reviewed bools; `left`, `right`: exact EngineQualityFeatures snapshots
  at the actual score_engine_quality call. Compare engines for the same
  physical headword and fixed correctness rubric; record both/neither-correct
  cases instead of inventing a winner.

The exact snapshot collection point is the existing pure scoring seam in
candidate_filter.py and pairing_arbitration.py. For offline fixture collection,
the existing R5.1/R5.2 tests demonstrate intercepting the scorer with a
call-through spy and saving asdict(snapshot). Do this in a separate test
process, not the running application. The standalone capture/label join tool is now documented in
[the score capture protocol](ocr_score_capture_protocol.md). Native real-page
capture and independent label collection still need verification. Do not reconstruct unavailable features from
accepted status or total score. Do not label all existing PDIC entries or
nearest saved lines as independently reviewed truth; candidate IDs may
collide, and nearest-neighbor links do not prove ownership.

Candidate experiments: baseline + 12 individual term removals + grouped
tail/visual removal, per split and stratum. Metrics are candidate-pool
score-only sensitivity, specificity, precision, F1, counts, and gate changes.
They omit hard negatives, special CJK paths, user rules, fusion, missed
candidates, and post-processing. They are not page-level detection accuracy.

Quality experiments: baseline + ten term/group removal variants. All keep
forced-rule terms. Report correct/incorrect q rankings, ties, coverage,
both/neither-correct pair counts, and changed rankings. Do not count ties
as correct or omit them from the primary decisive-pair denominator.
Ranking is not the final voting decision or a calibrated probability.

Predeclare any tuning using development projects, freeze it, and evaluate
once on validation projects. The tool never chooses a winner or updates
defaults. Report sample counts, case selection, source/settings revision and
reviewer adjudication externally. Human-labelled data and real-page end-to-end
replay, coordinate accuracy, runtime, uncertainty by independent project,
and native GUI acceptance remain required. Synthetic tests validate arithmetic
and input contracts only. The fixed 5.5 review-risk signal is distinct from
the configured ordinary candidate acceptance threshold (default 1.0).
