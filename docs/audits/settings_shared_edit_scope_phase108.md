# Phase 108 — shared edit scope and Profile draft semantics (#671)

| Input or state | Existing owner / effective meaning | Change |
|---|---|---|
| right_ratio | project display/click length; % of effective column, 1–100 | shared edited-value check |
| paddle_band_width_ratio | OCR candidate band percentage, 1–100 | shared edited-value check |
| paddle_separator_roi_width_ratio | Y-refinement horizontal sampling, 10–100% | shared edited-value check |
| paddle_max_input_side | OCR input long edge, px; existing reviewed bounds 256–20000 | shared edited-value check |
| paddle_preprocessing | OCR input preprocessing enum | shared edited-value check |
| crop_parallel_workers | project crop parallelism, 0–8, 0 auto | remains validated by the dedicated crop editor; excluded from shared Settings Center fields |
| profile_setup_version | completion marker, not recognition evidence | separate from configured parser draft |
| profile_parser_controls_version | persisted explicit parser choices; zero = historical/default | preserve configured draft's backend and expert thresholds on unrelated edits |
| column_start_offsets | per-column original-image pixel offsets | invalidate representative-page evidence when edited |

The Settings Center used unconditional checks after per-control checks, so
unrelated saves could fail on old values. The main panel had duplicated
checks. The common helper now checks only the five genuinely shared edited
fields. Crop parallelism lives in a separate crop_vars form and remains
validated by crop_settings_payload; it is not part of the shared AppSettings
field form. No clamping or new persisted limits. The direct Settings Center save entry point is also
used by the reusable-default button, bypassing its lifecycle rollback:
restore pre-save live fields on failure while preserving the existing
uncertain-publication fence and never claiming a disk rollback.

Phase 107 excludes the setup-completion flag from reusable defaults.
Explicit parser configuration must nevertheless survive a draft save or
new-volume Wizard metadata edit, rather than reseeding unrelated hidden
expert thresholds. Explicit language/structure changes and deliberate
preset reset retain the prior reseeding behavior. Legacy parser-version-zero
drafts retain the prior behavior. Validation evidence is distinct from both.
Nine additional test instances; exact-head CI required. No schema change.
