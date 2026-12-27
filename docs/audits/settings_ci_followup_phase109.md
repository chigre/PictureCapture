# Phase 109 — exact-head CI follow-up and validation ownership

Baseline: a7e3aca57c2939ef908eb92ea354dedec2de9ac2.

The exact-head CI run executed 10,692 Linux tests and 3,665 tests in one
Windows shard plus 7,335 deselected across three shards. The only reported
test failure was a stale source-text assertion in
test_compact_layout_profile_menu_20261011.py, which expected the removed
inline right_ratio condition rather than the new shared edited-value
validator. The macOS job was cancelled by the fail-fast matrix after the
Linux/Windows assertion failure. OCR smoke, startup and navigation diagnostics
passed. Dependency audit remained blocked by the upstream-unfixed Pillow
GHSA-rr9w-vmjp-9cg9; the isolated candidate resolved Pillow 13.0.0 again.

This phase updates the assertion to verify the shared helper call and moves
the common project-control validator out of the OCR-specific parameter
contract into ui/settings/parameter_validation.py. The helper retains
existing bounds and checks only explicitly edited fields. No dependency,
security suppression, OCR algorithm or persisted default is changed.

Exact-head CI on the new commit is required; this is a test/ownership repair,
not a claim that the previous full CI passed.
