"""Real project-open and storage-recovery workflow for ProjectState.

The class and pickle identity remain in models.py. A call-time dependency map
preserves legacy monkeypatch hooks and avoids import cycles at module import.
"""
from __future__ import annotations

from contextlib import nullcontext
import json
from pathlib import Path
from typing import Any


# Small or absent reference lists do not justify a second worker at startup.
_MIN_OVERLAP_WORD_BYTES = 512 * 1024


def open_project_state(cls: type[Any], root: Path, *, deps: dict[str, Any], defer_words: bool = False) -> Any:
    """Open a dictionary project without silently migrating legacy folders."""
    restore_requested = defer_words
    root = root.expanduser().resolve()
    if not root.is_dir():
        raise NotADirectoryError(root)

    from ..persistence.configuration_scope import (
        configuration_directory_scope, require_clear_configuration_routes,
    )
    # The old Settings/Profile files may be absent during an interrupted
    # publication. Do not bootstrap new defaults or publish a storage route.
    require_clear_configuration_routes(root)

    # Promotion can temporarily remove every working scan. Recover before the
    # page list and storage route are established.
    from ..preprocess.storage import recover_incomplete_preprocess_promotions
    recover_incomplete_preprocess_promotions(root)
    images = deps["project_page_images"](root)

    # Storage v2: a clean/new scan folder gets exactly one software-owned
    # child directory. Existing legacy projects remain readable until the GUI
    # explicitly migrates them, so opening a project never silently moves data.
    # Do not create anything in an empty/non-project folder selected by mistake.
    from ..persistence.project_storage import (
        ensure_project_storage, has_legacy_project_data, is_managed_project,
        profile_path as active_profile_path,
        qt_root, settings_path as active_settings_path,
    )
    ensured_storage = None
    if images and (is_managed_project(root) or not has_legacy_project_data(root)):
        try:
            from .. import __version__
        except Exception:
            __version__ = "unknown"
        ensured_storage = ensure_project_storage(root, __version__)
    # Recover page-level PNG/manifest transactions before any export can start.
    # An uncommitted transaction is rolled back; committed ones finish cleanup.
    from ..crop.publish import recover_incomplete_crop_publications
    recover_incomplete_crop_publications(root)
    from ..preprocess.storage import recover_incomplete_preprocess_publications
    recover_incomplete_preprocess_publications(root)
    require_clear_configuration_routes(root)
    json_settings = active_settings_path(root)
    json_profile = active_profile_path(root)
    if json_settings.parent != json_profile.parent:
        raise RuntimeError("Project configuration route changed; reopen the project")
    # Existing projects and new scan folders share the writer's lock during
    # Settings/Profile reads. Do not create a lock for an empty folder with
    # no configuration; if configuration appears there, reject and reopen.
    lock_required = bool(images or json_settings.exists() or json_profile.exists())
    read_scope = configuration_directory_scope(json_settings.parent) if lock_required else nullcontext()

    def verify_configuration_route():
        require_clear_configuration_routes(root)
        if (active_settings_path(root) != json_settings or active_profile_path(root) != json_profile
                or (not lock_required and (json_settings.exists() or json_profile.exists()))):
            raise RuntimeError("Project configuration route changed; reopen the project")

    with read_scope:
        verify_configuration_route()
        settings_has_profile = None
        if json_settings.exists():
            from ..profile.settings_model import read_project_settings_snapshot
            snapshot = read_project_settings_snapshot(deps["AppSettings"], json_settings)
            if snapshot is None:
                settings = deps["AppSettings"].from_json(json_settings)
            else:
                settings, settings_has_profile = snapshot
        else:
            settings = deps["AppSettings"]()
            # A v3 profile sidecar can bootstrap a project that predates
            # settings.json.  Never apply this over an existing modern/legacy
            # settings file: those remain authoritative.
            try:
                from ..profile.dictionary import apply_project_profile_components
                apply_project_profile_components(json_profile, settings)
            except Exception:
                pass
        # settings.json is authoritative for mutable project state.  The profile
        # sidecar is only a compatibility fallback for projects that do not yet
        # have settings.json; it must never overwrite a user's newer selection.
        if settings_has_profile is None:
            # Compatibility for injected loaders and the no-settings path.
            settings_has_profile = False
            if json_settings.exists():
                try:
                    saved_settings = json.loads(json_settings.read_text(encoding="utf-8-sig"))
                    settings_has_profile = bool(
                        isinstance(saved_settings, dict)
                        and str(saved_settings.get("dictionary_profile_id") or "").strip()
                    )
                except (OSError, ValueError, TypeError):
                    settings_has_profile = False
        if not settings_has_profile:
            try:
                from ..profile.dictionary import project_profile_preset_id
                settings.dictionary_profile_id = project_profile_preset_id(
                    json_profile, getattr(settings, "dictionary_profile_id", "latin_structured_symbols")
                )
            except Exception:
                pass
        verify_configuration_route()
    words_path = deps["resolve_wordslist_path"](root, settings.wordslist_path)
    def read_words():
        return deps["read_noncomment_lines"](words_path) if words_path.exists() else []

    if defer_words:
        try:
            defer_words = words_path.stat().st_size >= _MIN_OVERLAP_WORD_BYTES
        except OSError:
            defer_words = False
    words = [] if defer_words else read_words()
    active_qt = qt_root(root)
    # Managed storage already created these five directories. Preserve the
    # legacy layout and a changed storage route after transaction recovery.
    if ensured_storage is None or active_qt != ensured_storage / "QT":
        for name in ("PaddleOCR", "PSW", "PWW", "PIC", "PicDic"):
            (active_qt / name).mkdir(parents=True, exist_ok=True)
    state = cls(root=root, images=images, settings=settings, words=words)
    if defer_words:
        # The state is private to the opener. All storage recovery and
        # settings resolution have completed before concurrent readers start.
        return state, read_words
    return (state, None) if restore_requested else state
