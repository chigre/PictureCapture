# Security and quality reconciliation

## Current security status (2026-12-15)

The live development priorities are maintained in [CORE_QUALITY_RESUME.md](roadmaps/CORE_QUALITY_RESUME.md); the live branch and exact-head checks are authoritative. The historical narrative below is not current installation policy.

- At `435cfb1041b6303ead64b9e050db38f64e8af00d`, [the actual lock audit](https://github.com/chigre/PictureCapture/actions/runs/49545103339/job/152544185242) reported 130 unique registry package/version pairs and zero OSV matches. [Candidate runtime validation](https://github.com/chigre/PictureCapture/actions/runs/49545103444) and [OCR Platform Smoke](https://github.com/chigre/PictureCapture/actions/runs/49545103396) succeeded at that revision. Standard CPython 3.13 is now the sole owner-approved baseline; former Python 3.10 support was retired with the dependency migration.
- The audit report now records the exact lockfile SHA-256; candidate sealing checks that digest as well as the count and findings. This binds bytes to the report, not to an independently authenticated signer.
- macOS PyInstaller installation, isolated PEP 517 build dependencies, native OCR/system packages, Actions action revisions, and native GitHub security alert lists remain separate audit surfaces. A clean OSV lock report does not cover them automatically.
- The experimental candidate workflow resolves macOS PyInstaller into a separate `macos-build` dependency group, audits the resulting lock and attempts both Intel and Apple Silicon app builds without publication. Both macOS architectures and all three CPU candidate runtime jobs passed in [49546299470](https://github.com/chigre/PictureCapture/actions/runs/49546299470). The exact audited candidate lock (SHA-256 `30e689e6a8346711fd2704b7bfb5e5f88bfd2c68c12b02dde2936e279c743cea`) and project manifest are adopted in the development branch; macOS release packaging now uses the locked `macos-build` group. Final exact-head CI and release publication remain separate.
- The Linux CI redundancy artifact lists tracked Markdown link and historical-document candidates, plus Ruff unused imports, redefinitions and unused local variables for review only. Dynamic exports, callbacks, plugin registration, and test fixtures require caller and compatibility review before deletion.
- #562 is closed; #483 and #503 are closed as redundant at owner direction. #541 remains active. Actual GPU acceptance is deferred, and formal CPU endurance remains a separate milestone gate.


## Historical baseline (2026-12-12; superseded)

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


## Subsequent 2026-12-12 reconciliation

Issue [#562](https://github.com/chigre/PictureCapture/issues/562#issuecomment-7632015136)
is now **closed as completed for physical architecture relocation**, based on
merged main `8d85fec7397a9c8a657d81304fad50a3ae8f37a9` rather than an unmerged
candidate. Main [CI 47915481000](https://github.com/chigre/PictureCapture/actions/runs/47915481000)
six matrix + final gate passed, Linux 6019 tests, architecture policy passed;
[OCR 47915480408](https://github.com/chigre/PictureCapture/actions/runs/47915480408)
three jobs passed. [Default CodeQL 47915481172](https://github.com/chigre/PictureCapture/actions/runs/47915481172)
Python and Actions both succeeded. Thus CodeQL configuration was not absent:
GitHub default setup performed the analysis without a checked-in workflow.
This still does not prove an empty native alert list. Five retained root
owners are documented. Real-scan operator acceptance and outstanding
security/quality work remain separate under #483, #503, #541 and #669.

Actual GitHub Dependabot [run 47915704409](https://github.com/chigre/PictureCapture/actions/runs/47915704409/job/146964867000)
reported no resolvable security update for Pillow/filelock and a 403 Forbidden
response from the configured official Paddle CPU index during aiohttp/certifi
resolution. Setuptools also reported an updater error. Therefore moving to
Python 3.11 alone may not solve every lock resolution failure. The candidate
workflow must use the real resolver and preserve diagnostics; do not replace
official packages with an unverified mirror or fabricate hashes.

Persisted publication recovery candidate 6486f06 and the follow-up distinguish
target, backup and stage file roles before writes or deletes, reject malformed
journal shape, duplicate keys, relative paths, overlapping roles, non-files
and symlinks; pending/committed state is determined from the terminal suffix.
Exact old production blob `ace698473c9b5789a64dd62b27e781dc46751050`:
11 failures, 4 passes in the first 15 targeted tests; repaired source
`b7e588eda2006f57f334842ea36fda396566e635`: 15 passes.
Final source `acf396af38a11c513ea5e36c7bfd5725ae4c1d9a`, test blob
`7124f38535c2dacdcf1c490f0896a900cee1a8fd`: 16 passes on Linux,
with only QT project path resolution substituted. No production data-loss
incident alleged. This is role/path validation, not authentication of arbitrary
hostile journal content or proof against concurrent filesystem races. Full
CI remains required, including preprocessing recovery.

The previous full matrix on b7a9e3b has succeeded. Production endurance
concurrency is now revision-specific with cancellation disabled: new security
fixes should not discard the running b7a9e3b two-hour measurement. Each run
must be interpreted at its own checked-out revision. GPU hardware remains
deferred.
