# 2026-12-13 production endurance failure: revision 29b459f

## Exact acceptance evidence

- Last accepted PR revision: `706be34b2ae458f57f6f4c7026500e44d4c5ed8a`, run [49086239268](https://github.com/chigre/PictureCapture/actions/runs/49086239268), job 150992211156.
- Failed PR revision: `29b459f8aab71c9673da365caee469c74734053a`, run [49104146764](https://github.com/chigre/PictureCapture/actions/runs/49104146764), job 151048782804, original artifact 16677500024.
- 110 complete mixed workload cycles, 7251.02 seconds, 112640 crop images, 3520 exact native OCR texts, 22990 navigation operations. The final settled RSS gate failed: 233930752 bytes > 134217728 bytes. All five other workflows succeeded. The run is a failure, not an acceptance.
- Baseline: median settled cycle 3–5. Tail: median last three cycles. Values below are independently calculated from the phase JSON of the two complete logs, in MiB.

| Metric | 706be34 baseline | 706be34 tail | 706be34 delta | 29b459f baseline | 29b459f tail | 29b459f delta |
|---|---:|---:|---:|---:|---:|---:|
| RSS | 373.31 | 446.34 | 73.04 | 375.72 | 598.82 | 223.09 |
| glibc arena | 291.62 | 338.39 | 46.78 | 294.46 | 431.72 | 137.26 |
| glibc free | 245.87 | 257.49 | 11.62 | 248.67 | 348.45 | 99.79 |
| glibc approximate non-free | 46.97 | 81.56 | 34.59 | 46.96 | 83.92 | 36.95 |
| smaps anonymous | 328.54 | 396.18 | 67.64 | 330.80 | 552.02 | 221.21 |
| Pillow logical decoded pixels | 2.38 | 2.38 | 0 | 2.38 | 2.38 | 0 |

Both runs settled at exactly three decoded Pillow objects, 24 Tk images in the sampled control state, and approximately 3614 Tcl commands. The passed run had 101 cycles; the failed run had 110. The failure is consistent with a substantial increase in anonymous resident memory and allocator free-space retention, but these observations do not establish the leak owner, fragmentation mechanism, or causal commit. Native allocator counters do not sum to RSS. Approximate non-free growth was present in both runs.

The first observed `lexical-lookup_0` worker in the failed log is cycle 86, phase `large-review-navigated`; the previous three settled cycles already had a median RSS of 488.86 MiB. The passing log did not show that worker. This is a useful difference to investigate, not proof that the worker caused the regression.

## Confirmed owner defect and next diagnostic

Candidate `efdf594` removes the ReviewWindow reference from the background lexical lookup closure, keeping the existing result queue and owner-thread serial checks. The independent local real-thread weakref probe passed all 12 paired cases; it proves window ownership behavior, not native RSS improvement. The network job may still complete after close.

The next diagnostic records selected Python object type counts using the existing GC snapshot at settled/closed boundaries, allocated block counts, and GC generation counters. These are read-only observations and include unreachable cycles; they are not retained ownership proofs. No GC collection, allocator trimming, process restart, workload omission, RSS budget change or acceptance substitution is introduced. The 120-minute gate remains authoritative. Preserve both pass and failure evidence and investigate repeatability before attributing a cause.
