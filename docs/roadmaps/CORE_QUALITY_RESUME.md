# Current development priorities

The October–November 2026 round-by-round execution log is superseded. Read
the [historical log at its last retained revision](https://github.com/chigre/PictureCapture/blob/9b549ba47e5c8a97db7e4303e8d1c7f883d1f05e/docs/roadmaps/CORE_QUALITY_RESUME.md)
for historical regression evidence and individual commit references. The old
[STATE JSON](CORE_QUALITY_STATE.json) and [upgrade plan](CORE_QUALITY_UPGRADE_PLAN.md)
are historical archive pointers, not a live task queue.

## Current scope

**Owner-approved 2026-12-26 strategic direction:** read the [long-term product and engineering strategy](PRODUCT_ENGINEERING_STRATEGY.md) at every new session. Aim for leading dictionary-digitization production quality and verified human throughput, not perpetual local refactors. The ten programs, PC-Bench, milestone goals and cross-session contract are maintained there; this file remains the operational entry. Immediate priority remains PERF/EXEC and production-blocking DATA/QA, with OCR/REV benchmarking in parallel. No version bump is authorized by the proposed roadmap.

- **P0: startup-to-actionable readiness and runtime speed.** Owner direction (2026-12-20): prioritize process launch and imports, main-window construction, restoration of the previous project/page, first usable canvas marker and first accepted proofreading keystroke. Do not equate a visible window or a finished background queue with readiness. Measure balanced baseline/candidate trials using `scripts/benchmark_saved_session_startup.py`; retain exact display, source, marker, crop and reference-index parity. Profile phases before choosing the next optimization. Defer noncritical resources until the foreground is actionable without compromising persistence/recovery or first-use semantics. Secondary thumbnail/cache/edge-case work is not the default next batch unless measured on this critical path or necessary to unblock it.
- Maintain dependency/security review, semantic redundancy and documentation consolidation as supporting work; do not let it displace P0. Review the Linux CI redundancy artifact and [security reconciliation](../SECURITY_QUALITY_RECONCILIATION_20261212.md). Treat static candidates as leads, not deletion authority. Verify external package metadata through the real resolver; audit the resolved lock and validate packaging before adoption.
- [#541](https://github.com/chigre/PictureCapture/issues/541): measured runtime efficiency (CPU, startup, page navigation, OCR, crop, memory and file IO); eliminate duplicate computation and unused code.
- Consolidate redundant historical documentation into current user, architecture and maintenance guides. Retain references to historical Git revisions rather than new round-by-round documents.
- Address verified dependency/security and quality findings; retain existing compatibility and data safeguards until an explicit change is agreed.
- Complete CPU production endurance and full regression gates. Actual GPU hardware acceptance is deferred.
- #562 completed and closed; #503 and #483 closed as redundant at owner direction. Their existing safeguards and tests remain, but separate operator acceptance is no longer a delivery requirement.

- PC-Bench initial local evaluation protocol: [pilot manifest and metrics](PC_BENCH_PILOT.md). Existing detection tools and historical provenance remain valid for their stated evidence class. No real dataset score until independent labels and lawful access are available.

## Resume safely

Check live main, sole active Draft PR and exact-head CI in GitHub before editing.
Read [AGENTS.md](../../AGENTS.md), [change policy](../architecture/CHANGE_POLICY.md)
and [CI risk policy](../architecture/CI_RISK_POLICY.md). Prefer one canonical
implementation, preserve public/persisted contracts, verify same-input output
parity and measure actual changed hot paths. Do not claim hardware, real scan
or platform acceptance based on synthetic results. No private project data or
training upload. Keep completed engineering reports in Git history; do not
append recurring progress logs here.

## Documentation and cleanup ownership

- Current architecture: [architecture guide](../architecture.md),
  [package map](../architecture/PACKAGE_OWNERSHIP_ROADMAP.md) and
  [root inventory](../architecture/ROOT_MODULE_CLASSIFICATION_20261023.md).
- Current recovery discipline: [refactor status](../refactor/REFACTOR_STATUS.md).
- Historical architecture and quality records:
  [complete documentation tree at the pre-consolidation revision](https://github.com/chigre/PictureCapture/tree/1d2907d247de7b8e605ea6e60e932e7471ce2efe/docs).
  Preserve pinned evidence instead of duplicating round logs in the live tree.
- Before deleting code or documents, check actual references, entrypoints,
  persisted contracts and tests. Do not treat a historical filename or a large
  module as proof of redundancy.

The [historical architecture report index](../architecture/HISTORICAL_REPORTS.md)
provides exact links for individually archived reports.
