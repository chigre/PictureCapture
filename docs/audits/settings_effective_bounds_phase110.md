# Phase 110 — effective parameter bounds and dedicated crop ownership

The Settings Center has 358 persisted AppSettings fields in total, but these
are not all direct controls in one form: ordinary/OCR/display tabs, Project
Profile, crop, illustration, REF, preprocessing, focused proofreading,
illustrated-page editing, page-list preferences and compatibility/runtime
fields have distinct owners. The standard Settings Center field schema
contains 132 direct typed fields. This phase fixes two concrete ownership
mismatches rather than flattening all settings into one dialog.

| Parameter | Actual UI/runtime contract | Correction |
|---|---|---|
| paddle_lens_timeout | Settings Center integer field; help says minimum 10 s; runtime constructs LensAPI with max(10, int(timeout)) | New edited values below 10 or non-integral are rejected; no arbitrary upper limit added |
| crop_parallel_workers | Separate Settings Center crop_vars control; crop_settings_payload validates 0–8 before publishing | Removed unreachable duplicate branch from shared AppSettings validator; added direct crop-owner regression |

Before this phase, 1–9 seconds could be saved for Lens but the runtime
silently changed them to 10 seconds. The previous save guard only rejected
values <=0 and incorrectly described zero as a 60-second default. The actual
runtime call is max(10, int(timeout)); the help already documented the 10 s
floor. Validation now matches the effective value and preserves the existing
default of 60 seconds. Existing historical values are not migrated on an
unrelated save; only a newly edited timeout is checked.

Crop parallelism is not in SettingsDialog.vars; it is in crop_vars and its
own payload builder already validates the 0–8 range. Keeping it out of the
shared AppSettings field validator makes ownership explicit and avoids a
dead validation branch.

Regression additions: ten timeout boundary/format cases, help-to-save
contract witness, and crop-owner upper-bound witness. No persisted schema,
default, dependency or OCR algorithm changed. Exact-head CI required.
