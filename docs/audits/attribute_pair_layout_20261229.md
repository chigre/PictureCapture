# Attribute-pair layout experiment (2026-12-29)

Independent visual entry proposals, not default ordinary drawing. No OCR,
PDIC input, or hard-coded dictionary/page identity in the detector. The
experiment used one two-glyph template (small printed 部 and 画) from page 1,
anchor offset 104.5 px, exported physical lane starts and a fixed 1180 px
lane width. Search radii are .11/.14 lane widths, separation .09-.255 lane
widths, score threshold .76. These are development choices, not universal
parameters. All 100 pages were independently processed using NumPy/Pillow
and the existing tiled correlation routine. The same 42 px vertical,
same-column one-to-one evaluation against the unchanged saved PDIC gives:

| version | TP | FP | FN |
| --- | ---: | ---: | ---: |
| V2 normal engine (projection fallback) | 4623 | 91 | 9 |
| paired attributes (independent proposals) | 4625 | 3 | 7 |

All 10 disagreements were visually reviewed: the seven unmatched reference
anchors split continuous definitions; the three extra proposals appear to
be actual independently numbered headwords (two on page 26, one on page 36).
No ground truth was changed. Reference semantics may include intentional
article subdivisions, so this cannot justify deleting unmatched PDIC lines.
The template page and all 100 pages are development data, not independent
validation. Geometry came from the export, not a fresh runtime geometry
derivation. No default routing or GUI publication has been changed.

Of 4628 coarse proposals, 292 have dark pixels in the three-row interior
band; nearest zero-ink band search within 12 px resolves 285, leaving seven
for explicit review. A separator proposal with no verified empty band must
not be automatically published. The source scans and user labels are not
committed.

Local targeted tests for paired glyph matching, geometry/profile validation,
and unresolved separator handling: 3 passed. Cross-platform CI pending.
