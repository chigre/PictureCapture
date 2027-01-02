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
boundary. The page-list Section editor is a separate per-image persistence
contract: page_sections.py stores original-image X/Y boundary segments in a
per-image sidecar, while runtime geometry uses canonical vertical coordinates.
Changing the Section count preserves boundaries when the count is unchanged;
a new count derives equal intervals from the effective page geometry.

Do not confuse this with the nested special_pages map in _CropSettings.json.
Repository-wide static search found that key only in the crop loader/payload
preservation path, with no current runtime consumer or page-list writer. It is
therefore classified as legacy compatibility storage, not an active
per-page control. Preserve it until historical project compatibility has
been checked; do not claim it stores current Section boundaries.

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


## Corrected page-level scope finding

Phase 113 initially grouped the crop sidecar special_pages map with the
page-list Section editor. Source tracing corrected that: page-list Section
boundaries are stored by persistence/page_sections.py in a per-image sidecar,
with a dedicated conflict-aware, atomic writer. The special_pages map in
_CropSettings.json is only loaded, normalized and preserved by the current
crop UI path; no current processing consumer was found. The inventory now
separates the active PageSection boundary editor from that legacy key.
