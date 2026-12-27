# Phase 107 — parameter scope audit: reusable project defaults (#671)

This slice audits project-default capture and source-volume reuse, not the entire Settings Center.

| Field or group | Owner / scope | Default or source | Decision |
|---|---|---|---|
| columns | AppSettings; project layout | model default; source volume may override | retain reuse |
| right_ratio | AppSettings; project canvas display | 100% of effective column | retain independently of crop width |
| crop_width_percent | AppSettings; project crop | 100% of column | retain |
| dictionary identity, body page range, image suffix, wordslist, bookmarks, illustrated page overrides | volume-specific | target project | retain exclusion |
| focused_review_page_range | AppSettings; volume-specific review selection | empty | exclude from reusable snapshots |
| profile_setup_version | AppSettings; completion state of current Profile setup | 0 | exclude from reusable snapshots |
| profile_last_validated_pages | AppSettings; representative-page evidence | empty list | exclude from reusable snapshots |
| crop special_pages, page_overrides | crop JSON; page-specific | target volume | filter at capture AND application of older templates |
| project metadata storage description | Settings Center project details | managed or legacy route | clarify both layouts |

Evidence: settings_model.py, parameter_templates.py, wizard_bootstrap.py,
wizard_persistence.py, settings/project.py, existing template tests. The
old template capture included Profile completion/validation evidence and
focused review range, and older template imports could overwrite target
crop page overrides. Source project reads also bypassed configuration
publication ownership. Changes preserve existing persisted keys and
defaults, do not migrate or rewrite existing projects, and affect future
template capture/application only.

Source Settings reads now share the native configuration directory lock,
reject unresolved journals before reading and recheck the active route
after capture. This is not a transaction with the independently owned
crop JSON; target Settings and crop template writes remain separate.
No change to OCR output, Profile geometry or machine preferences.
Eight regression instances added; full CI and manual UI remain required.
