# Phase 115–116 — audit completeness and compact numeric contract correction

## Audit completeness

The surface inventory now reads both ordinary and annotated module-level
assignments. This matters because quick_state.py declares QUICK_FIELD_TYPES
with an annotated assignment; the earlier AST collector silently missed that
mapping and therefore could not label compact numeric/text controls with their
actual StringVar type.

The generated inventory now records, per AppSettings UI surface:
- whether a literal Settings Center spinner range is present;
- whether dedicated help text is present;
- a conservative retain/keep/verify decision candidate;
- mapped regression evidence or an explicit missing-test warning.

Custom crop, machine-local and per-page controls now carry the same decision
and evidence fields. Legacy fields such as special_pages and the old unlined
ink-percentage key remain compatibility evidence; they are not deleted or
silently migrated. The summary reports gaps in literal help, spinner ranges
and mapped targeted tests. A missing literal is a review queue, not proof of
a defect.

## Confirmed Phase 112 integration defect and correction

The compact menu-only bounds for page_section_width (1–20 integer) and
crop_preview_font_size (5–200 integer) were added to QUICK_ONLY_INPUT_BOUNDS.
However, apply_quick_settings only called validate_reviewed_input when a field
was present in REVIEWED_INPUT_BOUNDS. The validator itself knew about the
quick-only map, but the real UI path never reached it for those two fields.
The previous direct-validator tests therefore passed while the controls could
still accept out-of-range values through the compact apply path.

The quick apply path now calls the shared validator for every quick field.
The validator remains a no-op for fields without a reviewed bound, and the
existing geometry, separator and cross-field checks remain in their owners.
This restores the intended 1–20 and 5–200 contracts without changing defaults,
accepted valid values, rendering or project serialization.

A new integration regression drives the real apply function with invalid
quick-only values and verifies that it rejects them before mutating the live
AppSettings object. Existing direct boundary tests remain in place.

## Verification limits

This commit is a source/test candidate only until the new exact-head CI
completes. The integration test exercises the real quick-apply function with
a minimal Tk-independent adapter; native Tk interaction, DPI, keyboard focus,
save/reopen, and the full crop/PDIC/SECTION parity suite remain CI/manual
acceptance requirements. No GUI layout or persisted settings were changed.
