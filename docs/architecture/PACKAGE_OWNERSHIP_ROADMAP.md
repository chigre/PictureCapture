# Package ownership map

This is the current navigation map, not the former Issue #562 migration log.
Issue #562 is closed. The direct package-root inventory contains five files;
see [root contracts](ROOT_MODULE_CLASSIFICATION_20261023.md) for the checked
inventory and retained compatibility boundaries.

| Package | Responsibility |
| --- | --- |
| `bootstrap/`, `ui/` | Launch, composition, controllers, widgets, settings and UI workflows |
| `models.py` | Public model identities and shared settings/state contracts |
| `processing/`, `processing_core/` | Historical processing facades and compatibility entrypoints |
| `paddle_headwords/`, `paddle_headwords_core/`, `ocr_channel.py` | Historical OCR facades and public/serialized contracts |
| `runtime/` | Existing core runtime owner and environment integration; no new installer pattern |
| `detection/`, `design/`, `layout/`, `ordinary/`, `unlined/` | Detection, layout composition, ordinary and unlined row processing |
| `geometry/`, `preprocess/`, `visual/` | Coordinate primitives, pixel transformations, image analysis and visualization |
| `ocr/`, `refinement/` | OCR engines, candidate policy, cache, publication and marker refinement |
| `crop/`, `illustration/`, `ref/` | Crop plans/output, illustration association and REF workflows |
| `io/`, `persistence/` | File formats, project routing, atomic writes and sidecar transactions |
| `project/`, `profile/`, `thumbnail/` | Project discovery/recents, template semantics and disposable thumbnail cache |
| `proofreading/`, `lexicon/`, `text/` | Review editing/provenance, lexicon and text processing |
| `quality/`, `training/`, `training_export/`, `data/` | Metrics, provenance, training/export and packaged resources |
| `compat/` | Explicit historical compatibility boundaries |

The map describes broad responsibility, not permission to introduce new
cross-layer dependencies. Use [architecture](../architecture.md) and
[change policy](CHANGE_POLICY.md) for current invariants; trace actual callers
before changing any owner. Keep historical facade aliases only where they
preserve a verified import, monkeypatch, spawn or serialization contract.
Do not introduce duplicate implementations or per-file root shims.

## Historical migration evidence

All earlier staged package moves, root-count changes, commit references and
acceptance notes are retained in the
[complete pre-consolidation roadmap](https://github.com/chigre/PictureCapture/blob/1d2907d247de7b8e605ea6e60e932e7471ce2efe/docs/architecture/PACKAGE_OWNERSHIP_ROADMAP.md).
Use the Git tree and current tests, not that roadmap's historical pending
status, to identify the physical owner of an implementation.
