# Hanzi Hai archive: seven real scans, initial visual probe

Source: user-uploaded 汉字海测试_training_20261220_164827_965348(1).zip
(training-v3, December 20). Archive contains seven pages, not the first
100: HZH0007, 0012, 0447, 0448, 1888, 1889, 2197. The 109-page
08PNG_training_20261016_175239_320162.zip is a different dictionary
(汉语大词典08), not Hanzi Hai.

An isolated local numerical reproduction of the current five-scale NCC
algorithm (SciPy FFT, exported fixed column geometry, not full GUI or
exact checked-out implementation) used the actual HZH2197 九画 glyph,
source crop [686,902,814,1034], tight size 113×116 px, relative lane
center .594. Default threshold .82. No OCR. All five visible stroke
headings on 2197 matched; no hits on the other six pages (at .76
candidate extraction as well). Scores, top coordinates before ink
refinement: 910/.971, 1632/.953, 2081/.894, 2799/.970, 3249/.979.
This is a development probe with the sample page included, not an
independent accuracy estimate. There is no verified positive middle
column 部 heading in these seven scans. Section recall remains unknown.

The export's historical ordinary baseline and saved PDIC agree on 199
markers across seven pages (28,32,30,31,33,33,12). This agreement is not
semantic accuracy. Visual review of HZH2197 shows 9 actual entry
headwords and five centered stroke headings; the saved PDIC has 12
anchors. Three ordinary anchors at Y=903,1625,2073 coincide with
stroke headings, which should be separate auxiliary lines. The other
two title rows had no ordinary anchors. Do not silently delete them:
add a diagnostic overlap warning in graphical review and capture reports.
The original archive is unchanged and no scan or PDIC is committed.

Next acceptance: independently review all real pages, obtain the first
100 scans and a true middle-column 部 sample, compare on fixed
development/validation splits. Do not substitute the unrelated 109-page
archive or claim full-product accuracy from the isolated reproduction.


## Follow-up: exact detector module

The current dictionary_patterns.py was copied into an isolated local package
and verified with git hash-object against the repository blob
61ab9793e19e39fbdbae5ba8aa488a50dd4d128f. The Otsu helper reproduced
the repository computation using NumPy bincount (identical small-crop
histogram path); the fixed column geometry came from the export
(column starts 55, 1345, 2635; widths 1170; bottom 5390; identity).
This is an exact detector-module test, not a full project/GUI execution.
Seven real images × four thresholds = 28 actual detector calls.

| Threshold | HZH2197 hits | Other six pages hits |
|---|---:|---:|
| .78 | 5 | 0 |
| .82 | 5 | 0 |
| .86 | 5 | 0 |
| .90 | 4 | 0 |

At .82 the refined glyph top / score / line Y:
911/.9706/897; 1632/.9530/1618; 2081/.8940/2067;
2799/.9695/2785; 3249/.9787/3235.
The .90 threshold misses 十一画. Keep .82 provisionally; no independent
positive test-page estimate. The template page was used during development.
The three PDIC collisions are at Y=903,1625,2073, each within six or
seven pixels of a proposed line. The other six pages' historical ordinary
baseline agreement is not a full manual audit of semantic entry accuracy.

Additional accessible export PNG_training_20261105_175617_052174.zip
contains three 世纪汉英 pages, not Hanzi Hai. The original scan archives and
derived image overlays remain private; only the audit findings are committed.


## Five-template robustness probe, December 29 follow-up

Archive SHA-256: af514071aa29ab719a0989036de5e47ba41311d05549dd6ab30b3603f5d89581.
Same seven original scans and verified detector blob
61ab9793e19e39fbdbae5ba8aa488a50dd4d128f; fixed exported geometry and
equivalent Otsu helper. Five tight glyph crops (九画, 十画, 十一画, 十四画,
十五画) were individually used with column-relative position calibration
and extraction threshold .78. All 35 detector calls completed. The
following table summarizes five target similarities per template:

| Template | 九画 | 十画 | 十一画 | 十四画 | 十五画 | Other six pages |
|---|---:|---:|---:|---:|---:|---:|
| 九画 | .971 | .953 | .894 | .970 | .979 | 0 |
| 十画 | .983 | .933 | .895 | .951 | .965 | 0 |
| 十一画 | .985 | .922 | .920 | .943 | .954 | 0 |
| 十四画 | .908 | .957 | .953 | .982 | .973 | 0 |
| 十五画 | .969 | .925 | .870 | .952 | .983 | 0 |

All 25 same-page target/template combinations survive .82 and .86; 22
survive .90. Excluding each template's own glyph leaves 20 cross-instance
matches at .82, still from the same development page, not independent
positive-page validation. Lower threshold extraction produced zero
candidates on the other six pages, not a general false-positive guarantee.
Do not change .82 default or claim a measured benefit of column calibration
without independent cross-page validation. The uncalibrated comparison did
not finish and is excluded.

The HZH2197 ordinary anchors are all X=44. Its first physical lane start
is X=55. Conflict inspection now uses the live row-dependent column start
and a bounded near-edge tolerance; this retains the observed 11-pixel
offset without assigning distant body anchors to arbitrary columns.
Existing auxiliary anchors use the same dynamic geometry so a previously
saved line on a curved lane remains recognized on repeated runs. Review
remains available for conflicts/warnings even when existing-sidecar
suppression leaves zero new candidates. No automatic PDIC deletion.


## Left-headword ink evidence, follow-up

Reopened all seven original archive PNGs and the 199 saved PDIC annotation
anchors. For each, measured dark pixels (gray <128) in the source-coordinate
rectangle x+10 through x+150, y through y+70 (exclusive). These dimensions
correspond to the exported character_height=70 and identity transform.
No detector rerun is claimed for this particular measurement.

The three known HZH2197 title overlaps at Y=903,1625,2073 each have zero
dark pixels in the left patch. The other 196 saved anchors have minimum
dark fraction 0.1643877551; on HZH2197 the other nine range
0.3446938776 to 0.4520408163. These are descriptive measurements on the
existing export, not an independently adjudicated universal separation rule.
The reviewer now sees the analogous canonical patch and dark fraction
alongside candidate score and signed coordinate offset. Named or ambiguous
overlaps are flagged; no automatic removal, no global ink cutoff and no
ordinary detector retraining. The first-100-page claim remains unverified.


## Complete first-100-page archive, December 29 follow-up

User supplied 正文_纯黑白_背透_training_20261228_044259_677904.zip.
SHA-256 83947c6ab90d4f395b460b6918bcf944270e8e313c5e1225df391c1708505ba7.
This is the actual consecutive HZH0001–HZH0100 corpus (100 PNGs, all
100 captured_at_automatic_draw baselines, software 2.14.2). It replaces
the previous data-availability limitation for these 100 pages.

For all 100 pages, verified original image dimensions, saved PDIC and
baseline PDIC coordinates against annotation/baseline JSON, and correction
counts. Historical ordinary drawing: 4,689 automatic anchors, 4,632
human-confirmed saved anchors, 4,603 unchanged, 29 added, 86 deleted,
0 moved; 50 pages contain corrections. Against saved PDIC: precision
98.1659%, recall 99.3739%, F1 98.7662%. These are historical, not a
rerun of the current ordinary detector. HZH0001 (11 additions) and
HZH0036 (13 additions) account for 24/29 omissions. All 115 correction
crops were visually inspected. The omissions are sparse/thin genuine
headwords, and false detections are predominantly body/definition
continuations or additional lines inside an existing entry. Export-time
nearest same-column diagnostic candidates (49 px vertical, 3 line heights
horizontal) for omissions: 11 absent, 11 rejected_row_front/body,
5 size_or_density/body, 2 accepted/entry; all 86 deletions associated
with accepted/entry and historical source ordinary_layout_role.
Export diagnostics are evidence, not guaranteed historical causal traces.
Left-ink cutoff .10 would eliminate 17/86 deleted anchors but also
22/4603 unchanged anchors; do not promote that diagnostic into an automatic
deletion rule.

### Exact visual marker detector and regression fix

Isolated copy of the exact current dictionary_patterns.py blob
199401b4d9eb2fb53d735a133c42ee846abf661a (git hash-object verified),
with equivalent Otsu histogram helper and exported diagnostic column
bounds, not full-product geometry derivation or GUI. Real template
crops from HZH0001: 画 [690,2180,840,2330], 部 [1990,210,2190,415],
relative centers .601695 and .619492. Both thresholds .82; no OCR.
Ran 100/100 pages successfully, producing 245 auxiliary and 11 SECTION
candidates. All 256 candidate crops visually verified as target headings.
An independent whitespace/row-isolation review generated 255 proposals,
all covered by the matches; it is not exhaustive independent ground truth.
The exact _match_band full-lane diagnostic sweep at .74 found the same
245 auxiliary and 12 SECTION headings (all middle-column matches).
One additional true radical heading on HZH0038 (variant in parentheses):
glyph top 2395, x2286, w150, h155, center .85339, broad score .91683.
The prior calibrated section bound .83949 excluded it despite sufficient
similarity. The broad candidate was visually verified.

Patch changes only SECTION calibrated position radius from .22 to .32
of the lane. Auxiliary remains .22, score thresholds stay .82.
Patched detector blob cae54107129e35ab0e964dfa2fae653ad6b2e3de was
rerun on all 100 pages: 245 auxiliary predictions exactly identical;
12 SECTION candidates, no original section lost, all prior section
top coordinates unchanged; HZH0038 recovered at top 2395, score .90059,
line Y2372. Existing section match scores can change slightly due to
band resizing. All 12 were visually verified in baseline/broad crops.
Observed candidate-union coverage is 245/245 and 12/12 after the fix;
not an independent full-page recall guarantee. The development corpus
includes template page and influenced the patch. Keep the .82 thresholds
and do not claim performance on other dictionaries or unseen pages.
No source scans/PDIC or private review images committed. Complete
reports and contact sheets provided separately to the user.
