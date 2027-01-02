# Phase 120 — distinguish numeric fields from non-numeric settings in range review

The prior summary counted every surface row without a spinner as a missing
range, including booleans, strings, display colors, metadata and workflow
markers. That count was not a meaningful range-review queue.

The inventory now parses scalar type annotations from the AppSettings dataclass
and adds:
- settings_value_type — the declared AppSettings type;
- numeric_scalar — true only for scalar int/float fields, not bool or list[int];
- numeric_range_applicability — whether a numeric range is applicable to a
  direct user input, already explicit, or requires owner review;
- a type-aware range_review_status.

The summary now reports:
- numeric_appsettings_fields;
- numeric_fields_with_explicit_range;
- numeric_fields_without_explicit_range;
- numeric_fields_not_direct_user_input;
- numeric_fields_requiring_owner_review;
- numeric_surface_rows_without_explicit_range.

This prevents a boolean or color field from appearing as a missing numeric
range. A numeric field without a literal bound is not automatically a defect:
coordinates and geometry can have image-dependent limits, and compatibility
fields may inherit another storage layer's contract. The review status
therefore asks for owner inspection before adding a fixed bound.

Regression tests check integer, string and dynamic-geometry examples and
ensure the numeric counts partition the AppSettings scalar numeric fields.
No runtime settings, UI controls, defaults or persistence behavior changed.
