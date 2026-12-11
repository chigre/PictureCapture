# Security and quality reconciliation — 2026-12-12

## Current source of truth

- Main: `8d85fec7397a9c8a657d81304fad50a3ae8f37a9`.
- Draft PR #669 at `b7a9e3bf65f4c6a62afbbb9fb112f2df086a02d2`.
- Previous full matrix plus gate: [48848792425](https://github.com/chigre/PictureCapture/actions/runs/48848792425), six OS/Python jobs succeeded.
- First live independent OSV audit:
  [48853780919](https://github.com/chigre/PictureCapture/actions/runs/48853780919/job/150225947723):
  137 unique registry package/version pairs; 142 advisory matches across six packages.
  Do not interpret aliases in GHSA/PYSEC as independent vulnerabilities or prove
  application exploitability from matching a package version.

| Package | Locked version | Match records | Verified example minimum fix |
|---|---|---:|---|
| Pillow | 12.3.0 | 62 | 13.0.0 ([upstream release](https://pillow.readthedocs.io/en/stable/releasenotes/13.0.0.html)) |
| filelock | 4.0.1 | 41 | 4.3.0 ([GHSA-22wc-j8c9-7gxg](https://osv.dev/vulnerability/GHSA-22wc-j8c9-7gxg)) |
| aiohttp | 3.14.3 | 34 | 3.14.4 ([GHSA-24c4-3p7v-29cm](https://github.com/advisories/GHSA-24c4-3p7v-29cm)) |
| certifi | 2026.7.22 | 2 | 2026.10.18 ([GHSA-6q48-6c7w-9gw2](https://github.com/advisories/GHSA-6q48-6c7w-9gw2), critical) |
| multidict | 6.9.0 | 2 | 6.9.1 ([GHSA-54p9-h82j-f925](https://github.com/advisories/GHSA-54p9-h82j-f925)) |
| setuptools | 84.0.0 | 1 | 84.1.0 ([GHSA-xmj3-9gf7-h52w](https://github.com/advisories/GHSA-xmj3-9gf7-h52w)) |

Example minimum fixes do not guarantee that every advisory is cleared. Re-run
the live audit and full tests on the actual resolved lock. Both Pillow 13
and filelock 4.3 require Python >=3.11, whereas the repository promises 3.10.
[PEP 619](https://peps.python.org/pep-0619/) states Python 3.10 reached EOL
on 2026-10-01. Do not silently reduce the declared support or existing matrix.
The proposed candidate workflow generates two read-only artifacts: preserve
3.10 and evaluate 3.11+, without changing tracked pyproject/lock or publishing.
Only a reviewed candidate with real registry hashes and a clean scan can be
adopted. The alternative Python 3.11 floor requires owner agreement or a
separately justified security-backport policy for 3.10.

## Security and quality scope

Release workflow fixes validate a numeric vMAJOR.MINOR.PATCH tag before
checkout, check out refs/tags explicitly, disable checkout credential
persistence, isolate write permission to publisher jobs, avoid raw shell
interpolation, and verify release artifact checksums. Publishing itself has
not been run. Existing macOS PyInstaller installation remains a separate
unlocked build-tool dependency to audit.

Repository-native Dependabot, code scanning, secret scanning and Code Quality
alert lists were not accessible to the connected API. OSV audit is an
independent additional check, not a substitute for those lists. Do not
disable GitHub default CodeQL setup or dismiss alerts without evidence.

## Issues

- #562: historical root relocation delivered, both main and PR have five
  direct-root Python files, #663 merged. Final CodeQL/real-scan acceptance not
  independently verified; keep open.
- #541: actual 1,024-PNG, 1,000-page index and 32 native OCR texts passed on all
  three platforms; no equivalence to all multi-core roadmap items. Background
  OCR cache compaction implementation added at 4ae3557; awaiting exact-head CI.
- #503: automated synthetic Undo/Redo evidence is not human Windows E3.
- #483: W1-W11 human acceptance and general moved-marker identity are open.
- P1 GPU actual Windows acceptance explicitly deferred; do not mark it passed.
- Two-hour production endurance run [48853780862](https://github.com/chigre/PictureCapture/actions/runs/48853780862)
  was started, not yet complete at this checkpoint.


## #541 PNG width normalization — isolated performance evidence

Candidate 8c2ddd9 adds bounded two-thread normalization and enables it through
the existing crop worker policy. Existing direct callers default to one
worker. The coordinator alone dispatches work, aggregates output statistics,
and calls progress callbacks. Cancellation and exceptions drain previously
started work before returning. Duplicate glob matches are deduplicated and
ambiguous destination aliases/symlinks are refused. PNG publication remains
per-file atomic, not a whole-project atomic transaction.

Independent Linux/Pillow 12.3.0 check used exact Git blob
`b9efa8b3ca74a3b2bcd7954b4c32c90ee9adb1fd` and test blob
`331fd30d8ac64a74388bb196bf9dadade1d162a9` with only the project-storage
path resolver substituted by a synthetic QT directory. Four tests passed.
A 48-image synthetic text/rule fixture (700–840 by 900 pixels, normalized to
1000 pixels with alpha) was copied before each run. Serial: 1.840, 1.960,
1.876 seconds. Two threads: 0.917, 0.956, 0.980 seconds. Median 1.876 vs
0.956 seconds (1.962x), all 288 output files matched byte-for-byte across
runs. This is isolated Linux evidence, not installed-wheel/Windows
throughput or a full-project export speedup. Full candidate CI is pending.

The dependency remediation workflow remains a candidate. No supported Python
version has been removed, no registry hashes have been hand-edited and no
security findings have been dismissed. Production endurance at b7a9e3b
should be allowed to complete rather than cancelled by repeated PR pushes.
