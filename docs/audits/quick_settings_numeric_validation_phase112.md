# Phase 112 — one numeric validation owner for compact quick controls

The Phase 111 shared validator already covers the Settings Center ranges for
illustration outline width, illustration-label border width and label font
size. The compact quick-settings apply path still repeated those three checks
inline and separately guarded page-section width and crop-preview font size.
That left the same task-menu save operation with two validation owners.

This phase moves the two quick-menu-only ranges into a separate explicit
contract in ocr_parameter_contract.py:

| Quick-only field | Existing range | Unit / use |
|---|---:|---|
| page_section_width | 1–20 integer | Canvas SECTION display-line width |
| crop_preview_font_size | 5–200 integer | Crop preview label base font size |

The quick apply path now calls validate_reviewed_input once for all reviewed
fields before staging. The validator resolves Settings Center bounds first,
then the explicitly named quick-only map. The five overlapping display
controls no longer carry duplicate inline checks.

This does not widen or narrow any range, change defaults, or alter rendering,
cropping, persistence, Profile semantics or project files. Existing custom
checks for geometry-dependent percentages, main_entry_x_ratio and the legacy
separator safety value remain in their owning branches.

Regression coverage exercises both endpoints, fractional values, non-finite
and malformed input, and asserts the compact apply function has no duplicate
field-specific guards for these five controls. This is a validation-ownership
cleanup, not evidence that every quick control has completed its separate
runtime usability review.
