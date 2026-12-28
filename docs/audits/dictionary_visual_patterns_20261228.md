# Visual dictionary marker matching (no OCR)

In Draw > 图案样本（画/部）, select a tight crop of a real printed 画/畫
or 部 from the current page, choose the corresponding role and add the sample.
Multiple samples support print/font variants; up to eight per type.
The initial normalized-correlation threshold is 0.82, adjustable 0.60–0.99.
Samples and the threshold are stored in the project root's
picture_capture_dictionary_patterns.json; keep this file with the project.
The dialog uses canonical reading orientation, including rotation/mirroring.

The automatic auxiliary, SECTION and combined actions use only local
grayscale image correlation at three scales (85%, 100%, 115%), with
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
