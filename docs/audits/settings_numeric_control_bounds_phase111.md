# Phase 111 — enforce documented numeric controls before value normalization

This phase extends the shared reviewed-input bounds to numeric controls whose
Spinbox endpoints or runtime normalization previously allowed a different
stored/effective value. It does not infer limits from data types: every bound
matches the existing Settings Center schema and was checked against the
corresponding runtime owner.

| Parameter group | Reviewed range | Reason |
|---|---:|---|
| columns | 1–12 | documented layout column control |
| ordinary_right_divisor | 1–5 | ordinary engine floors values below 1; Settings Center caps at 5 |
| upward_ratio | 0.1–10 | ordinary engine floors values below 0.1; Settings Center caps at 10 |
| whitespace_adjustment | 0–30 px | ordinary engine floors negatives; UI caps at 30 |
| column_track_radius | 0.5–50% | runtime bounds differ from UI lower floor |
| column_track_block_height | 0.5–25% | runtime bounds differ from UI lower floor |
| column_track_max_step | 0.5–50% | runtime bounds differ from UI lower floor |
| paddle_band_left_margin | 0–5000 px | runtime floors negatives; UI caps at 5000 |
| paddle_header_rule_margin | 0–1000 px | runtime floors negatives; UI caps at 1000 |
| batch_interval | 0.5–3600 s | explicit project control range |
| guide/headword/illustration opacity | 0–100% | model normalizer previously silently clamped |
| main_entry_font_size | 5–200 pt | shared compact/main editor control |
| illustration outline/border width | 1–20 px | quick controls already enforced this; Settings Center now shares it |
| illustration label font size | 5–200 pt | quick controls already enforced this; Settings Center now shares it |

The Settings Center already calls validate_reviewed_input on edited fields.
The compact quick-settings path now calls the same validator on the raw value
before assigning it to AppSettings, so compatibility setters cannot hide an
out-of-range user entry by clamping it first. Unedited historical settings are
not revalidated during unrelated saves. Geometry percentages that require a
loaded source image retain their existing image-aware conversion/validation.

The existing parametrized contract test automatically covers every new range
against SETTING_SPIN, including endpoints, non-finite values and integer
semantics. A source-contract test ensures the quick UI validates before stage.
No default, persisted schema, algorithm threshold or runtime clamp is changed.
