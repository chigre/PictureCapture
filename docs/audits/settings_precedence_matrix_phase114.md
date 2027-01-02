# Phase 114 — settings scope, precedence and persistence matrix

The supplemental inventory now emits settings_precedence_matrix.csv. This
phase traces the actual owners rather than inferring scope from the fact that a
field happens to live on AppSettings.

## Precedence and persistence rules established from source

| Layer | Scope | Actual rule |
|---|---|---|
| Project AppSettings | Project | settings.json is authoritative for mutable project state when present. A Profile sidecar does not overwrite it. |
| Project Profile sidecar | Project semantic Profile | Used as fallback when settings.json or dictionary_profile_id is absent; matching-preset grammar metadata remains available to OCR. v3 components bootstrap AppSettings only when settings.json is absent. |
| Main-window quick settings | Active project | Edits are staged and validated, then applied to the live AppSettings. Debounced quick save calls save_settings and writes settings.json; it does not publish dictionary_profile.json. |
| Settings Center | Active project | Crop sidecar is published first when changed, then settings.json, Profile sidecar, and optional rules. These are ordered separate publications, not one atomic multi-file transaction. A late failure is surfaced as uncertain. |
| Project Profile wizard | Active project | Builds settings and Profile payloads together, publishes the pair under the configuration lock, then copies values to the live settings object. Step saves are drafts; final confirmation applies runtime. |
| Inference performance | Machine | Device, oneDNN and CPU workers are stored in runtime_environment. They do not travel with projects and affect newly created engines after cache clearing/recreation. |
| Crop controls | Project | _CropSettings.json stores crop-only options. Its parallel_workers value overrides the AppSettings.crop_parallel_workers fallback. In no-project mode only that worker count is copied to AppSettings. |
| Page Section | Individual page | A per-image sidecar stores original-image X/Y boundary segments. Section>0 supersedes generic crop top/bottom; Section=0 uses the generic page bounds. |
| Ordinary auto-layout | Individual page/run | A copy of AppSettings receives selected detected geometry fields. The project baseline is not mutated or persisted. |
| Crop special_pages | Legacy | The key is loaded/normalized/preserved but no active processing consumer was found. It is not the current page-list Section store. |

## Important corrections to the previous audit model

1. Project Profile is not a second settings.json. On project open, settings.json
   remains authoritative. dictionary_profile.json provides preset/grammar
   context and a bootstrap fallback only when settings.json is absent.
2. Quick settings and Settings Center have different publication paths.
   Quick settings writes the active settings.json only. Settings Center can
   write multiple project files in order and must report uncertain outcomes
   if a later file fails.
3. Project Profile wizard uses a paired publication contract; live settings
   are copied only after the pair is verified.
4. Machine-local inference preferences must not be confused with project
   AppSettings. The AppSettings paddle_device field is compatibility storage.
5. Page Section boundaries are stored in a per-image page-sections sidecar.
   They are not the legacy special_pages object in _CropSettings.json.
6. ordinary_auto_layout is a per-page derived copy, not a project setting
   writeback. Only selected fields override the baseline for that run.

## Remaining work

The matrix is source-traced but does not claim to have tested every path on
Windows/macOS, every legacy project format, every Profile migration, or every
save-failure recovery case. Next acceptance work should add paired project
open/save/reopen tests, quick-vs-Settings-Center precedence tests, Profile
wizard interruption/recovery tests, crop sidecar precedence tests, and
per-image Section conflict/retry tests. No existing project file or persisted
value was migrated by this audit.
