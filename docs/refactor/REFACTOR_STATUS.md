# Picture Capture refactor status

## Current ownership and recovery entry

Issue [#562](https://github.com/chigre/PictureCapture/issues/562) is completed and closed.
Its implementation PR [#663](https://github.com/chigre/PictureCapture/pull/663) is merged.
The remaining five physical package-root Python files are intentional
entrypoint, GUI, model and OCR compatibility contracts, not a migration queue.
See the [current root inventory](../architecture/ROOT_MODULE_CLASSIFICATION_20261023.md)
and [package ownership map](../architecture/PACKAGE_OWNERSHIP_ROADMAP.md).

For active development priorities, use
[CORE_QUALITY_RESUME.md](../roadmaps/CORE_QUALITY_RESUME.md).
GitHub's live default branch, active PR, exact head and CI are authoritative;
do not resume a task based on a historical phase heading or saved state file.
At the pre-consolidation snapshot (`1d2907d247de`), PR #669
was the active draft. That snapshot is not an assertion about later PR status.

## Continuing engineering constraints

- Read [AGENTS.md](../../AGENTS.md) and the
  [architecture change policy](../architecture/CHANGE_POLICY.md).
- Keep actual implementation owners, explicit dependencies, public Tk
  signatures, model/pickle identity, spawn imports and persisted project formats.
- Retain architecture guards and regression coverage; no new runtime installers,
  bulk namespace mutations or redundant root compatibility files.
- Verify the exact revision with the independently classified CI tier.
  Synthetic CI does not establish real scanned-page or native GPU acceptance.
- Use [production acceptance](../PRODUCTION_P1_ACCEPTANCE.md) for current
  CPU regression and endurance evidence, not the retired Phase 8/13 task queue.

## Historical evidence

The complete previous checkpoint, including all Phase 5–13 milestones,
individual PRs, historical CI and unresolved-at-the-time conditions, is
[preserved at the exact pre-consolidation Git revision](https://github.com/chigre/PictureCapture/blob/1d2907d247de7b8e605ea6e60e932e7471ce2efe/docs/refactor/REFACTOR_STATUS.md).
The old phase numbers are historical; they must not be interpreted as active
work or independent acceptance requirements.
The [historical execution protocol](RESUMABLE_EXECUTION_PROTOCOL.md) now
points to the current recovery discipline.
