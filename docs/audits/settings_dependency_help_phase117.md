# Phase 117 — make disabled-state dependencies explicit

This phase does not change any enable/disable condition or stored value. It
makes the reason for a disabled control discoverable at the point of use.

- Settings Center reduced-image child controls now state that they depend on
  the master “按原图尺寸自动缩图” switch. When the master is off, the child
  control is disabled, its saved selection is retained, and it does not affect
  the current estimate.
- The compact Layout/Profile menu gives the ordinary auto-layout master and
  the reduced-image master tooltips that explain which child fields become
  available and that closing the master preserves selections.
- Hovering a per-field geometry caption explains whether the field has a
  page-specific automatic update path. The two fixed-disabled placeholders
  (body_indent and horizontal_tolerance) now explain that they remain project
  baseline values rather than pretending to be selectable controls.
- Header/footer exclusion percentages, side-content percentages and the A/B
  first-page selector now explain the Profile modes that enable them.

The change is limited to help text and tooltips. It does not alter model
defaults, widget state rules, Profile semantics, geometry, page processing or
persistence. Regression checks verify the dependency explanations are present.
Native Tk tooltip behavior and narrow-window wrapping still require visual
acceptance on Windows/macOS/Linux.
