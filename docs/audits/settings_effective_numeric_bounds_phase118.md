# Phase 118 — inventory effective numeric validation bounds

The Settings surface matrix now reads the shared numeric validation contracts
from profile/ocr_parameter_contract.py in addition to the Settings Center
spinner schema. This prevents the audit from incorrectly labeling compact-only
fields as having no documented range.

The generated settings_surface_inventory.csv includes an
effective_numeric_bounds column, with the exact owner map and tuple:
- REVIEWED_INPUT_BOUNDS for fields governed by the shared reviewed numeric
  contract;
- QUICK_ONLY_INPUT_BOUNDS for compact-menu controls that are not Settings
  Center spinners.

The range_review_status column now distinguishes:
1. a Settings Center spinner range plus a shared validator;
2. a Settings Center spinner range whose native validator still needs review;
3. a shared numeric contract without a Settings Center spinner;
4. no literal range or shared numeric contract, requiring owner review.

The summary reports the number of fields with shared bounds, how many are
compact-only, and how many use the reviewed map. Regression tests pin the
known compact-only bounds (page_section_width 1–20 and
crop_preview_font_size 5–200) and the Settings Center/main-window columns
bound (1–12).

This remains a static contract inventory: the separate Phase 116 integration
test verifies the compact apply path actually invokes the validator. The
inventory itself does not prove every widget can display every boundary or
that legacy stored values are migrated. No defaults or persisted values
changed.
