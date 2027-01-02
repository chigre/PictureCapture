# Whole-page review of existing dictionary results

The operator can prepare a read-only review of the first 100 scans in the
same natural file order used by Picture Capture. This does not execute OCR
or modify source images, settings, PDIC, auxiliary or SECTION sidecars.

```sh
python scripts/audit_dictionary_pages.py /path/to/dictionary --output /path/to/new-review --limit 100 --split development --transform identity
```

Use the actual reading transform and study split. The output directory must
be new and outside the original project. Open index.html offline, then each
page. Each review contains the full grayscale scan, toggleable saved-coordinate
crosshairs, a source-coordinate list, and the original image/PDIC hashes in
manifest.json. Crosshairs are not a guess at column boundaries. The source
is not overwritten. Missing/malformed PDIC and unreadable scans are reported,
not silently removed; a short project or read error produces a nonzero exit.
review.csv records reviewer decisions; each separate incomplete reference JSON
is compatible with the independent full-page detection study.

First inspect each entire scan with the markers hidden, independently label
the reference lanes and all genuine headword boundaries, then reveal and compare
the existing PDIC. Check all columns, page header/body transitions and the
separate stroke and radical headings. Record missing, extra and displaced
markers separately. Duplicate coordinates and out-of-bounds coordinates are
structural flags; blank headword strings may be legitimate before OCR.

Do not infer that a saved marker is correct because it was produced by the
software, or claim a parameter/algorithm cause from counts alone. With frozen
independent references, reproduce the original settings and exact software
revision, then run controlled single-factor variants on development pages.
Reserve distinct validation pages for the final configuration; use the existing
page detection and parameter sensitivity protocols. The real 100-page audit is
not complete until the actual scan/PDIC input is available and independently
reviewed. Synthetic tests only verify report and non-mutation contracts.
