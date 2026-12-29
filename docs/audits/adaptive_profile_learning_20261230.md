# Adaptive Profile: bounded visual discovery and correction-driven rules

## Scope

2026-12-30. This phase adds two independent **read-only learning** routes,
not a new default drawing engine. Existing five headword presets and all
production drawing routes remain unchanged. The paired learner returns a
disabled configuration compatible with the existing attribute-pair dialog.
The row learner returns advisory rules only. No OCR, new dependency, trained
external model, dictionary-name dispatch, or user scan/annotation is committed.

## Hanzi Hai: automatic template discovery

Source training-v3 archive SHA-256
83947c6ab90d4f395b460b6918bcf944270e8e313c5e1225df391c1708505ba7.
Distinct image-byte hashes for all 100 pages. Zero-based discovery indices
0,3,6,9,12,15,18,21; calibration 24,27,30,33,36,39,42,45; remaining 84
held out from this fit. These pages have been used in previous development,
so they are not a new independently collected test corpus.

The bounded discovery learner takes 63 labelled entry-start neighborhoods
and 36 provisional comparison windows (midpoints of long intervals between
saved lines, NOT independently adjudicated negative truth). It normalizes
lane crops, extracts 57 local glyph hypotheses using pixel projections,
compares local correlations and enumerates same-row spatial pairs. Twelve
pairs qualify. The selected pair covers 63/63 positive windows and fires on
0/36 controls, mean minimum similarity .8897248384. Seed HZH0001 first lane
at Y3377, normalized boxes (144,49,175,83), (238,49,269,83); inspection shows
the repeated printed attributes. No previous manually cropped glyph samples
used as learning inputs. Learned center radii .08/.0855932, separation
.1076271–.2432203 lane widths, anchor offset .0264454 page widths.

Full-page predictions use live geometry via propose_attribute_pair_entries,
the existing paired detector, and previously developed opt-in tall-head
recovery (explicitly enabled for the experiment). Comparison is one-to-one
same-column, 42px vertical tolerance, against unchanged saved PDIC.

| calibration threshold | TP | FP | FN | unresolved |
| --- | ---: | ---: | ---: | ---: |
| .72 | 372 | 0 | 0 | 0 |
| .76 | 371 | 0 | 1 | 0 |
| .80 | 344 | 0 | 28 | 0 |

Freeze .72 by calibration errors then unresolved counts, before holdout.
84 held-out pages: TP 3895, FP 3, FN 7, safe 3898, unresolved 0,
F1 .9987179487. Additional frozen replay on 8 discovery pages: TP 358,
FP/FN 0. All 100 frozen predictions (including fit/calibration pages):
TP 4625, FP 3, FN 7, safe 4628, unresolved 0; F1 .9989200864.
The ten disagreements occur on the same pages and with the same counts as
the earlier manual-template experiment. Saved references remain unchanged.
This phase ran proposal/evaluation functions, not another PDIC publication.

The full command-line study is provided; due to local execution time limits
the experiment used its same discovery/calibration/evaluate functions in
stages. The first multiprocessing attempt shared an inherited ZIP handle
and failed; subsequent workers each opened an independent ZIP. Failed
attempts are not counted. No claim of pixel-level duplicate detection from
byte hashes or of fully independent semantic ground truth.

## Other Profile families

Recovered 109-page Chinese large dictionary volume 08 training-v3 archive
and 3-page Century Chinese-English archive from previously supplied files.
The paired learner's low-level raw-crop exploration on the first dictionary:
63 positive, 23 comparison windows, 79 glyph hypotheses, zero qualified
pairs; abstained. The second: 24 positive, one comparison window, below
minimum; refused. Both projects use illustration masks; the paired
production workflow intentionally does not support that geometry. These
probes are not production paired-detector validations.

For the 109-page Chinese large dictionary, a separate generic row learner
extracts 16 normalized visual/typographic/context witnesses from the actual
2412 historical captured automatic coordinates. One-to-one ordered matching
with saved PDIC supplies 2258 matched and 154 unmatched automatic candidates;
107 saved lines have no corresponding automatic marker. Missing witnesses
(101 candidates) never trigger a review flag. Split by zero-based index
modulo four: residues 0/1 discovery (55 pages), 2 calibration (27 pages),
3 holdout (27 pages). Candidate conjunctions of one/two terms are selected
with zero matched reference losses on discovery and calibration. The
learned rule flags leading_height > 1.96875 AND next_height_ratio >
.4266666666666667. This is a project-specific visual witness, not a
universal hard-coded cutoff.

| split | matched retained | matched flagged | unmatched flagged | unmatched retained |
| --- | ---: | ---: | ---: | ---: |
| discovery | 1154 | 0 | 30 | 39 |
| calibration | 559 | 0 | 15 | 16 |
| holdout | 545 | 0 | 15 | 39 |

Held-out unmatched flagged 15/54 (27.8%); no matched candidate flagged in
that split. No real markers are deleted, no missing starts are recovered,
and no fresh ordinary-engine run is claimed. Rule is advisory, not wired
into production, and needs semantic review and broader independent data.

Six new local tests passed, architecture guard passed. Source blobs of
the tested learner modules, tests and study scripts were checked against
the pushed Git files. Cross-platform CI pending; dependency security
issues remain. Future work: typed composable feature/rule registry,
additional marker/prefix and left-edge discovery families, a GUI learner
with confirmed labels and immutable fit/calibration/holdout provenance,
and opt-in reviewed publication only after independent validation.
