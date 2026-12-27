# Phase 113 — cross-surface Settings inventory and custom-control ownership

## What this batch adds

The existing AST audit enumerates every AppSettings field and its static read/write
sites. It did not, however, give a single row per actual UI surface, and it did
not include controls that are deliberately stored outside AppSettings. This
phase adds a second, complementary report:

- settings_surface_inventory.csv — AppSettings fields with evidence in the
  standard Settings Center schema, custom Settings Center panels, compact
  main-window menus, and Project Profile wizard/menus.
- custom_control_inventory.csv — the integrated crop form, page-level crop
  overrides, unlined-export/merge controls, and machine-local inference
  performance controls.
- settings_surface_summary.json — row counts and explicit limitations.

The audit now scans all compact and quick-settings modules and the complete
Profile wizard module family, rather than relying only on a short hand-picked
list of references. Direct QUICK_FIELD_TYPES / Boolean / color controls are
distinguished from dynamically constructed compact-menu references.

## Concrete ownership findings

### Crop controls are not ordinary AppSettings fields

The Settings Center crop tab owns a separate set of project options. With a
project open, the crop form publishes to the project _CropSettings.json sidecar.
The sidecar is normalized by crop/settings.py and consumed by crop/export
workflows. In a no-project session, only the parallel_workers value is copied
back to AppSettings.crop_parallel_workers; the rest of the crop sidecar is not
a general user-preference store.

The parallel_workers key in the project sidecar takes precedence over the
AppSettings.crop_parallel_workers fallback. The UI describes 0 as automatic,
1 as serial, and the crop payload rejects values above 8. This is distinct
from illustration_detect_parallel_workers, which controls automatic
illustration detection rather than PNG crop export.

General top/bottom crop coordinates are original-image pixels and apply only
to Section=0 pages. A page with Section>0 uses its page-specific Section
boundary. The nested special_pages map is therefore a page-level override,
not another global crop threshold.

### Unlined export and single-line merge share the crop sidecar but have separate owners

The merge option and the unlined-row filter are loaded and saved by their
dedicated crop modules. They are only presented when a project root is
available. The unlined filter has a master switch and a blank-row child switch;
the child and its threshold are disabled unless the parent is enabled. The
threshold is continuous left-white width as a percentage of the selected
slice, defaults to 50%, and uses a strict greater-than comparison. The older
overall-ink percentage key is deprecated and removed on save; its old numeric
value is not migrated to the new measurement.

### Inference performance controls are machine-local

The device, oneDNN and CPU worker controls in the Settings Center performance
panel use runtime_environment / save_runtime_setting, not project AppSettings.
Their help explicitly says they do not travel with dictionary projects. Saving
clears relevant runtime caches; only newly created OCR/TextDetection engines
use the new configuration. The AppSettings paddle_device field is retained as
compatibility storage and must not be presented as the authoritative machine
preference.

## Guardrails and remaining review

This is a source-backed inventory, not proof of every widget being visible,
enabled, correctly sized, or persisted in every window state. Dynamic controls,
Profile preset seeding, project-vs-page precedence, and no-project save routes
still require focused manual trace. No field, key, default, Profile, project,
or page geometry was deleted or migrated.

The next implementation slice should use the inventory to select high-impact
misleading or duplicate controls, then add save/reopen, Profile round-trip,
page override, reset/apply/cancel and real crop/OCR parity tests before changing
UI structure. Cross-platform Tk, DPI, scrolling, keyboard focus, and
startup-to-actionable measurements remain separate acceptance gates.
