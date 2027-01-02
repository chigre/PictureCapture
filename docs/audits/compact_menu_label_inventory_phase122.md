# Phase 122 — extract compact-menu labels into the settings inventory

The audit previously populated labels only from the Settings Center schema.
As a result, Profile fields and compact display controls could have a visible
label in the main window but appear blank in the inventory.

The label extractor now reads:
- compact Layout/Profile tuple definitions (layout rows, Profile text/mode/
  percentage fields);
- compact headword Profile check and numeric field definitions;
- direct compact display builder calls such as value(), check(), choice(),
  font_style() and family_line().

The inventory adds label_source and preserves the Settings Center schema label
when one exists. Otherwise it uses the compact menu's actual field label. This
does not invent labels from internal field names. Where the UI uses only a
generic icon/color swatch or a dynamically composed label, the field can
remain blank and will need a dedicated mapping or manual review.

Regression tests verify compact Profile labels and a compact display numeric
label. No visible label, widget, default or behavior changed in this phase;
the change only improves the audit representation of labels already present
in the UI.
