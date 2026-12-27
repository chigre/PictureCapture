# Phase 121 — make compact Profile help auditable and single-source

The generated inventory showed that several compact Layout/Profile controls had
usable tooltips after Phase 117, but the audit still marked them as missing
because their help strings were inline in widget construction.

This phase introduces COMPACT_FIELD_HELP in
compact_layout_profile_menu.py as the single literal source for the compact
menu's dependency explanations. The UI now reads those values for:
- the ordinary per-page auto-layout master and its dependent geometry fields;
- the two geometry fields that do not have a per-page automatic update path;
- reduced-image experimental settings;
- Profile header/footer and side-content percentages;
- Profile header/footer/side-content modes and the A/B first-page selector.

The audit extracts COMPACT_FIELD_HELP from compact UI modules and records
help_source as either Settings Center schema or Compact menu tooltip. The
surface inventory therefore no longer mistakes existing compact help for a
missing description. This also reduces drift risk: the tooltip and inventory
use the same string rather than duplicated copies.

No settings, widget state, geometry, defaults, Profile persistence or OCR
behavior changed. Regression tests verify that the actual UI source and the
inventory report the same Profile dependency text.
