"""Project crop publication and its historical compatibility entry points."""
from __future__ import annotations

import os as os  # Compatibility hook used by crop publication callers.
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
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
from .output_ownership import hidden_crop_target_stem


def _journal_path(parent: Path, token: str, state: str = "pending") -> Path:
    return journal_path(parent, token, state, namespace="crop")


# A bounded set of lanes lets parallel export workers publish independent
# pages concurrently. Equal/case-aliasing output stems share the same lane.
_LANES = 32
_PublishCrops = Callable[[list[tuple[Path, Path]], list[Path] | None], None]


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
    # Legacy QT roots may contain tens of thousands of generated crops.
    # Native directory-entry type information avoids constructing and
    # stat'ing a Path for every regular file. Keep following directory
    # symlinks, as Path.is_dir did; preserve its platform error policy.
    with os.scandir(root) as entries:
        for entry in entries:
            try:
                directory = entry.is_dir()
            except OSError:
                directory = Path(entry.path).is_dir()
            if directory:
                yield from _journals(Path(entry.path))


def _hidden_crop_owner(project_root: Path, qt: Path) -> Callable[[Path], bool]:
    """Resolve actual source owners lazily; regular recovery does not scan pages."""
    stems: set[str] | None = None

    def accepts(target: Path) -> bool:
        nonlocal stems
        stem = hidden_crop_target_stem(target, qt)
        if stem is None:
            return False
        if stems is None:
            from ..models import project_page_images
            stems = {
                page.stem for page in project_page_images(project_root)
                if page.name.startswith(".") and not page.is_symlink()
            }
        return stem in stems

    return accepts


def recover_incomplete_crop_publications(project_root: Path) -> int:
    """Wait for active publication before repairing any abandoned journals."""
    project_root = Path(project_root).resolve()
    root = qt_root(project_root).resolve()
    if not root.is_dir():
        return 0
    found = list(_project_journals(root))
    if not found:
        # Opening a project without recovery work does not create locks.
        return 0
    accepts_hidden = _hidden_crop_owner(project_root, root)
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
                _recover_journal(
                    journal, allowed_root=root, defer_committed_cleanup=True,
                    allow_hidden_crop_target=accepts_hidden,
                )
            return len(journals)
    recovered = 0
    for folder in sorted(folders):
        with _publication_lock(folder):
            for journal in _journals(folder):
                _recover_journal(
                    journal, allowed_root=root, defer_committed_cleanup=True,
                    allow_hidden_crop_target=accepts_hidden,
                )
                recovered += 1
    return recovered


@contextmanager
def crop_publication_scope(
    project_root: Path | None, page_stem: str | None, parents: set[Path],
) -> Iterator[_PublishCrops]:
    """Recover and hold one page lane, yielding its transaction publisher.

    Callers that derive output bytes from existing crops can take the same
    lane before reading them, then publish without recursively locking it.
    """
    root = qt_root(project_root).resolve() if project_root is not None else None

    def publish(
        replacements: list[tuple[Path, Path]], stale_paths: list[Path] | None,
        *, directory: Path | None = None,
    ) -> None:
        if directory is not None:
            actual = {path.parent for pair in replacements for path in pair}
            actual.update(path.parent for path in stale_paths or ())
            if any(not parent.resolve().is_relative_to(root) for parent in actual - parents):
                raise ValueError("Crop paths refer outside the publication project")
        publish_file_transaction(
            replacements, namespace="crop",
            rollback_failure="切图发布失败，且回滚旧文件时发生错误；已保留隐藏 .bak 恢复副本。",
            stale_paths=stale_paths, journal_directory=directory,
            defer_committed_cleanup=True,
        )

    # Historical standalone exporters may target arbitrary directories, not
    # part of project-open recovery. Keep their journal next to their files.
    if root is None or page_stem is None or not parents or any(
        not parent.resolve().is_relative_to(root) for parent in parents
    ):
        yield publish
        return
    directory = _page_lane(root, page_stem)
    with _publication_lock(directory):
        accepts_hidden = _hidden_crop_owner(Path(project_root).resolve(), root)
        for journal in _journals(directory):
            _recover_journal(
                journal, allowed_root=root, defer_committed_cleanup=True,
                allow_hidden_crop_target=accepts_hidden,
            )
        yield lambda pairs, stale=None: publish(pairs, stale, directory=directory)


def _publish_file_transaction(
    replacements: list[tuple[Path, Path]], *,
    stale_paths: list[Path] | Callable[[], list[Path]] | None = None,
    project_root: Path | None = None,
    page_stem: str | None = None,
    cleanup_directory: Path | None = None,
) -> None:
    """Publish a crop page and its manifests, then clean up the previous set."""
    parents = {path.parent for pair in replacements for path in pair}
    if cleanup_directory is not None:
        parents.add(cleanup_directory)
    if stale_paths is not None and not callable(stale_paths):
        parents.update(path.parent for path in stale_paths)

    with crop_publication_scope(project_root, page_stem, parents) as publish:
        # Evaluate stale names only after recovery has restored old files.
        stale = stale_paths() if callable(stale_paths) else stale_paths
        publish(replacements, stale)
