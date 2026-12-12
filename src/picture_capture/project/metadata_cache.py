"""Best-effort persistent card metadata; never part of project authority.

The small user-level index avoids enumerating thousands of scans on each visit.
Directory and settings stat signatures invalidate the fast path; manual refresh
remains available for changes that a filesystem does not reflect in dir mtime.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from typing import Any

from ..persistence.project_storage import project_activity_path, settings_path
from ..runtime.environment import user_config_root

VERSION = 1
FIELDS = ("full_name", "abbreviation", "image_count", "last_edited",
          "cover_path", "preview_path", "cover_source")


def _path() -> Path:
    return user_config_root() / "project_center_metadata.json"


def _stat_signature(path: Path) -> list[int] | None:
    try:
        stat = path.stat()
        return [stat.st_mtime_ns, stat.st_size]
    except OSError:
        return None


def identity(root: Path) -> dict[str, object]:
    settings = settings_path(root)
    return {
        "root": _stat_signature(root),
        "settings": _stat_signature(settings),
        "qt": _stat_signature(settings.parent),
        "activity": _stat_signature(project_activity_path(root)),
    }


def read_index() -> dict[str, Any]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("version") == VERSION:
            projects = data.get("projects")
            return projects if isinstance(projects, dict) else {}
    except (OSError, ValueError, TypeError):
        pass
    return {}


def cached_details(root: Path, index: dict[str, Any] | None = None) -> dict[str, Any] | None:
    entry = (index if index is not None else read_index()).get(str(root))
    if not isinstance(entry, dict):
        return None
    signature = identity(root)
    if signature["root"] is None or entry.get("identity") != signature:
        return None
    detail = entry.get("detail")
    if not isinstance(detail, dict):
        return None
    count = detail.get("image_count")
    if type(count) is not int or count < 0:
        return None
    if any(key in detail and not isinstance(detail[key], str)
           for key in FIELDS if key != "image_count"):
        return None
    # If the cover vanished, never reuse an obsolete preview pathname.
    preview = str(detail.get("preview_path") or "")
    if preview and not Path(preview).is_file():
        return None
    return {k: detail[k] for k in FIELDS if k in detail}


def store_details(details: list[dict[str, Any]]) -> None:
    """Atomic best-effort write from the background metadata worker."""
    path = _path()
    projects = read_index()
    previous = projects.copy()
    for detail in details:
        root = Path(str(detail.get("path") or "")).expanduser()
        if not detail.get("exists") or not root.is_dir():
            projects.pop(str(root), None)
            continue
        projects[str(root)] = {
            "identity": identity(root),
            "detail": {k: detail[k] for k in FIELDS if k in detail},
        }
    if projects == previous:
        return
    _write_index(path, projects)


def _write_index(path: Path, projects: dict[str, Any]) -> None:
    """Publish best-effort metadata through a single atomic write path."""
    temporary: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent,
            prefix=".project-center-", suffix=".tmp", delete=False,
        ) as handle:
            temporary = Path(handle.name)
            json.dump({"version": VERSION, "projects": projects}, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except OSError:
        # Read-only configuration folders must not prevent listing projects.
        pass
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                # A cleanup failure must not turn a disposable cache into
                # a project-center failure.
                pass


def clear_cached_details(root: Path) -> None:
    """Drop one cache key on explicit rescan, without touching project files."""
    projects = read_index()
    key = str(root.expanduser())
    if key not in projects:
        return
    del projects[key]
    _write_index(_path(), projects)


def _index_identity(path: Path) -> tuple[int, ...] | None:
    try:
        stat = path.stat()
        return (stat.st_dev, stat.st_ino, stat.st_size,
                stat.st_mtime_ns, stat.st_ctime_ns)
    except OSError:
        return None


def _batch_indices(rows):
    # Reuse only within this refresh and while the index file is unchanged.
    # Atomic replacement (including manual clear) invalidates the snapshot.
    index = None
    previous = None
    for row in rows:
        path = _path()
        signature = _index_identity(path)
        token = (path, signature) if signature is not None else None
        if index is None or token is None or token != previous:
            index = read_index()
            previous = token if signature == _index_identity(path) else None
        yield row, index


def details_with_cache(rows: list[dict[str, object]]) -> list[dict[str, Any]]:
    """Load fast details, scan only misses, then update the persistent index."""
    from .recent_projects import recent_project_details

    details = [
        recent_project_details(row, cache_index=index)
        for row, index in _batch_indices(rows)
    ]
    # Publication must still read the current index, not the batch snapshot.
    store_details(details)
    return details
