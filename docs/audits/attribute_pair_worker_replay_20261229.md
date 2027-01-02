# Attribute-pair ordinary worker: 100-page production-entry replay

2026-12-29. User archive SHA-256 83947c6ab90d4f395b460b6918bcf944270e8e313c5e1225df391c1708505ba7.
Exact prior V3 attribute detector (blob 4b6f3da77842aa4be57d29fb6347f17e25a52935)
and V2 compound detector (e1be7bd6926ff6409494f8dec03a10aed8e9b0f2) restored from
previous reproducible outputs; no changes to scans or reference PDIC.

Opt-in project config attribute_pair_profile.json, version 1, enabled true,
threshold .76, paired sample payload from V3, tall_head_recovery true
only in second replay. Fixed straight horizontal LTR columns, no illustration
mask or GPU preflight. Live effective_page_settings/derive_geometry returns
starts 50,1354,2658 and nominal width 1180; cap the trailing lane to configured
width. Real ordinary detect_entries_job was called on all 100 original images
in isolated project copies with no existing PDIC. No historical annotation
coordinates were supplied to detection. Standard PDIC serialization and
automatic baseline capture were used, but publication is create-only with a
hard link of a verified temporary file. Existing PDIC or unresolved page
causes a fail-closed refusal. No default change for projects without config.

First full replay: 100 pages processed, 4628 candidates, 4621 certified empty
bands, 98 pages published (4553 entries), two review-required pages
HZH0064 (5 unresolved) and HZH0090 (2 unresolved); no partial publication.
A second-pass tall-head exception checks the closest empty three-row band
above the failed coarse separator, at most .65 attribute height, with
aligned left ink and short upper-label ink, empty right tail, and preceding
attribute anchor as a search boundary. Opt-in only, existing successful
separators untouched.

Second full replay: 100/100 pages successfully wrote 4628 new PDIC entries.
98 pages byte-coordinate identical to the first replay; all 4621 previously
safe proposals unchanged. Seven recovered Y coordinates:
HZH0064 318->301, 846->830, 186->169, 515->499, 1043->1026;
HZH0090 425->389, 1029->991.
All source and output PDIC hashes verified, and independent one-to-one
same-column alignment at 42 pixels to original 4632 annotations:
4625 TP, 3 FP, 7 FN; precision 99.935%, recall 99.849%, F1 99.892%.
The earlier semantic review of 3 apparent real headword omissions and 7
manual definition subdivisions is not used to modify the reference.
Median per-page measured worker wall time 1.047 s; p95 1.158 s;
two processes, sum 104.476 s, not a GUI throughput benchmark.

8 targeted local tests passed. The replay tested detector blob
44452d06010d959db899465716699cd5c4ba47bb, workflow
3eb57338d001aef59ad4d8383e0d525257ce64b7, and ordinary worker
67742a4288b78ab6ddd6b85225c7aa1c810b5593.
This is an explicitly configured production worker branch, not validation
of the complete Tk GUI or automatic selection on other dictionaries.
No independent external corpus, no default activation, no destructive
conversion of existing annotations. Filesystems without hard links fail closed.
