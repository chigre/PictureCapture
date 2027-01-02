# Resumable engineering protocol

The earlier architecture-specific scheduled-run protocol is historical.
[Read the original protocol](https://github.com/chigre/PictureCapture/blob/1d2907d247de7b8e605ea6e60e932e7471ce2efe/docs/refactor/RESUMABLE_EXECUTION_PROTOCOL.md) for its prior phase rules.

For current work, use [CORE_QUALITY_RESUME.md](../roadmaps/CORE_QUALITY_RESUME.md)
and [REFACTOR_STATUS.md](REFACTOR_STATUS.md). Before editing, verify live main,
active PRs, exact head, relevant CI, ownership and actual callers/tests.
Avoid competing branch updates; stop on unexplained failures or concurrent
changes. Keep changes reviewable, preserve behavior and file formats unless
explicitly authorized, and report verification limitations. Apply
[AGENTS.md](../../AGENTS.md) and the
[architecture policy](../architecture/CHANGE_POLICY.md) without weakening
their guards. Do not write a new round-by-round checkpoint for every change.
