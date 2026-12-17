"""Project crop publication and its historical compatibility entry points."""
from __future__ import annotations

import os as os  # Compatibility hook used by crop publication callers.
from collections.abc import Callable
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
import unicodedata

from ..persistence.file_lock import exclusive_file_lock
from ..persistence.file_publication import (
    _publish_temp_path as _publish_temp_path,
    _write_journal as _write_journal,
    journal_path,
    publish_file_transaction,
    recover_journal as _recover_journal,
)
from ..persistence.project_storage import qt_root


def _journal_path(parent: Path, token: str, state: str = "pending") -> Path:
    return journal_path(parent, token, state, namespace="crop")


# A bounded set of lanes lets parallel export workers publish independent
# pages concurrently. Equal/case-aliasing output stems share the same lane.
_LANES = 32


def _lane_directory(root: Path, lane: int) -> Path:
    return root / f".crop-publications-{lane:02x}"


def _page_lane(root: Path, page_stem: str) -> Path:
    key = unicodedata.normalize("NFC", page_stem.casefold())
    first = sha256(key.encode("utf-8", "surrogatepass")).digest()[0]
    return _lane_directory(root, first % _LANES)


def _checked_directory(directory: Path) -> Path:
    if directory.is_symlink() or directory.is_junction() or (
        directory.exists() and not directory.is_dir()
    ):
        raise ValueError(f"Unsafe crop publication directory: {directory}")
    return directory


def _publication_lock(directory: Path):
    path = _checked_directory(directory) / "publish.lock"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Unsafe crop publication lock: {path}")
    return exclusive_file_lock(path, busy_message="切图正在由其他进程发布")


def _journals(folder: Path):
    for state in ("pending", "committed"):
        yield from sorted(folder.glob(f".crop-publish-*.{state}.json"))


def _project_journals(root: Path):
    yield from _journals(root)
    for folder in root.iterdir():
        if folder.is_dir():
            yield from _journals(folder)


def recover_incomplete_crop_publications(project_root: Path) -> int:
    """Wait for active publication before repairing any abandoned journals."""
    root = qt_root(Path(project_root)).resolve()
    if not root.is_dir():
        return 0
    found = list(_project_journals(root))
    if not found:
        # Opening a project without recovery work does not create locks.
        return 0
    lanes = [_lane_directory(root, index) for index in range(_LANES)]
    folders = {journal.parent for journal in found}
    if folders.difference(lanes):
        # Old journals contain no lane ownership. Stop new publishers in
        # every lane while recovering those journals rather than guessing.
        with ExitStack() as all_lanes:
            for lane in lanes:
                all_lanes.enter_context(_publication_lock(lane))
            journals = list(_project_journals(root))
            for journal in journals:
                _recover_journal(journal, allowed_root=root)
            return len(journals)
    recovered = 0
    for folder in sorted(folders):
        with _publication_lock(folder):
            for journal in _journals(folder):
                _recover_journal(journal, allowed_root=root)
                recovered += 1
    return recovered


def _publish_file_transaction(
    replacements: list[tuple[Path, Path]], *,
    stale_paths: list[Path] | Callable[[], list[Path]] | None = None,
    project_root: Path | None = None,
    page_stem: str | None = None,
    cleanup_directory: Path | None = None,
) -> None:
    """Publish a crop page and its manifests, then clean up the previous set."""
    root = qt_root(project_root).resolve() if project_root is not None else None
    parents = {path.parent for pair in replacements for path in pair}
    if cleanup_directory is not None:
        parents.add(cleanup_directory)
    if stale_paths is not None and not callable(stale_paths):
        parents.update(path.parent for path in stale_paths)

    def publish(directory: Path | None = None) -> None:
        stale = stale_paths() if callable(stale_paths) else stale_paths
        if directory is not None and any(
            not parent.resolve().is_relative_to(root)
            for parent in {path.parent for path in stale or ()}
        ):
            raise ValueError("Stale crop paths refer outside the publication project")
        publish_file_transaction(
            replacements, namespace="crop",
            rollback_failure="切图发布失败，且回滚旧文件时发生错误；已保留隐藏 .bak 恢复副本。",
            stale_paths=stale, journal_directory=directory,
        )

    # The historical standalone crop API can export to an arbitrary directory
    # outside QT. Those files are not project-open recovery's responsibility.
    if root is None or page_stem is None or not parents or any(
        not parent.resolve().is_relative_to(root) for parent in parents
    ):
        publish()
        return
    directory = _page_lane(root, page_stem)
    with _publication_lock(directory):
        # Only this lane's journals are scanned; output PNGs need not be
        # enumerated here. Another app may have exited without reopening.
        for journal in _journals(directory):
            _recover_journal(journal, allowed_root=root)
        # Evaluate stale names only after recovery has restored old files.
        publish(directory)
