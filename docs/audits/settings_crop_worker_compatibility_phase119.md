# Phase 119 — distinguish crop worker fallback storage from the visible control

The generated inventory had one false UI row: AppSettings.crop_parallel_workers
was listed as a Settings Center custom control because the crop panel references
it in no-project mode. The visible project control is a different key,
parallel_workers, stored in the project's _CropSettings.json sidecar.

The source contract is:
- With a project open, the sidecar parallel_workers value is authoritative and
  overrides AppSettings.crop_parallel_workers.
- With no project root, the crop panel copies the selected worker count into
  the in-memory AppSettings fallback; it does not create a project sidecar.
- The AppSettings field is therefore compatibility/fallback storage, not a
  separate visible Settings Center control.

The audit now classifies crop_parallel_workers as compatibility_storage and
returns a dedicated no-direct-UI path status. The surface inventory omits the
false Settings Center/custom-control row. The actual parallel_workers control
remains in custom_control_inventory.csv with its 0–8 range, 0=auto semantics,
help text and project-sidecar persistence owner.

This correction changes only audit classification and reporting. It does not
change the crop panel, worker count, project sidecar, defaults or runtime
precedence.
