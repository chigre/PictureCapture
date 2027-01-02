# Root module classification — current five-file contract

The direct `src/picture_capture/*.py` inventory was checked at the
pre-consolidation snapshot `1d2907d247de`. Issue #562 is closed;
PR #663 is merged. Keep the five physical root contracts below.
The repository's OS launch/install wrappers remain at repository root so
documented launch commands continue to work.

## Remaining root contracts (5/5 classified)

| Root file | Domain owner | Reason to retain the current root path |
| --- | --- | --- |
| `__init__.py` | package | Version metadata and side-effect-free package import. |
| `__main__.py` | bootstrap | `python -m picture_capture` and `freeze_support()` entry. |
| `app.py` | bootstrap / ui | Retained Tk app entrypoint and all callback signatures. Complete 24-method preprocessing mode, perspective edit, analysis, diagnostic, preview and batch export workflow now physically resides in `ui/preprocess_workflow.py`; 12-method foreground batch scheduling and task progress now reside in `ui/batch_workflow.py`, and nine-method recent-project launcher, project restore and page reload now reside in `ui/project_session_workflow.py`; other sizeable GUI responsibilities remain for staged extraction. |
| `models.py` | shared models | Entry/AppSettings/ProjectState identity, settings schema and historical model imports. |
| `ocr_channel.py` | ocr | OCR selection/session/cache facade; `OcrTextChoice` serialized identity remains this module. |

## Compatibility and canonical ownership

- `processing`, `paddle_headwords`, `processing_core`,
  `paddle_headwords_core` and `training_export` retain their historical
  import paths as packages. Preserve verified callable/model identities,
  spawn behavior and live patchpoints. Do not restore redundant root files.
- Project and SECTION storage: `persistence/project_storage.py` and
  `persistence/page_sections.py`.
- Verified OCR resume: `ocr/page_resume.py`. Its environment fingerprint
  covers the entire package, not only the OCR directory.
- Pixel normalization and image analysis: `preprocess/page_pixels.py` and
  `preprocess/analysis_image.py`. The latter re-exports shared primitives
  by identity. Retired internal root imports are not new public contracts.
- CLI and launcher: `bootstrap/cli.py`, `bootstrap/launcher.py`.
  Documented console and module commands remain stable.

The root inventory regression and architecture ratchet remain unchanged.
Further cleanup must preserve public Tk signatures, persisted data formats,
pickle/import identity and Windows spawn. See the
[package ownership map](PACKAGE_OWNERSHIP_ROADMAP.md) for current domains.

## Historical migration evidence

The full dated root inventory and every earlier migration cohort are
[available unchanged at the pre-consolidation revision](https://github.com/chigre/PictureCapture/blob/1d2907d247de7b8e605ea6e60e932e7471ce2efe/docs/architecture/ROOT_MODULE_CLASSIFICATION_20261023.md).
The historical statements about open PRs, pending manual acceptance and larger
root counts refer only to their recorded phases.
