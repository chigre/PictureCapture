"""Shared, cooperative configuration publication ownership.

One persistent OS advisory lock per configuration directory. Never unlink it:
another process may already hold a handle. This is not a project lifetime lock,
nor protection against older software, migration or external file editors.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import stat

from .file_lock import exclusive_file_lock


CONFIG_LOCK_NAME = ".settings-profile.lock"
CONFIG_NAMES = frozenset({"settings.json", "picture_capture_settings.json",
                          "dictionary_profile.json"})


def configuration_journals(directory):
    # scandir propagates an unreadable directory instead of treating it as an
    # empty journal set. Include malformed marker names, fail closed.
    with os.scandir(directory) as entries:
        return sorted(Path(directory) / entry.name for entry in entries
                      if entry.name.startswith(".settings-profile-publish-")
                      and entry.name.endswith(".json"))


@contextmanager
def configuration_directory_scope(directory, *, recovery=False, timeout=1.0):
    """Acquire the shared lock; recovery alone may inspect unresolved journals.

    Not reentrant. Hold only during file operations, never across GUI dialogs.
    The timeout bounds lock contention, not actual disk I/O.
    """
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / CONFIG_LOCK_NAME
    try:
        info = lock.lstat()
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Unsafe Settings/Profile lock file")
    with exclusive_file_lock(lock, busy_message="Settings/Profile is busy", timeout=timeout):
        if not recovery and configuration_journals(directory):
            raise RuntimeError("Unresolved Settings/Profile publication; recover first")
        yield


def project_configuration_journals(project_root):
    """Read-only inventory of both possible routes, without interpreting markers."""
    from .project_storage import storage_root
    root = Path(project_root)
    found = []
    for directory in (root, storage_root(root)):
        try:
            found.extend(configuration_journals(directory))
        except FileNotFoundError:
            continue
    return tuple(found)


def require_clear_configuration_routes(project_root):
    """Refuse to classify, migrate or open a project with unresolved pair intent.

    Inspect both legacy and managed locations, even when both original files
    are temporarily absent. Read-only preflight: no lock file or directory is
    created, no recovery evidence is interpreted or removed.
    """
    if project_configuration_journals(project_root):
        raise RuntimeError(
            "Unresolved Settings/Profile publication; recover before opening or migrating. "
            "请通过手动打开项目入口检查并恢复配置事务。"
        )


@contextmanager
def configuration_write_scope(path):
    """Coordinate known live filenames; private stages/exports stay independent."""
    path = Path(path)
    if path.name.casefold() not in CONFIG_NAMES:
        yield
        return
    with configuration_directory_scope(path.parent):
        # A delayed cooperating legacy writer must not recreate an obsolete
        # configuration after migration published the managed route. Check
        # only historical root names, not arbitrary exported settings.json.
        if path.name.casefold() in {"picture_capture_settings.json", "dictionary_profile.json"}:
            from .project_storage import is_managed_project
            if is_managed_project(path.parent):
                raise RuntimeError("Project configuration route changed; reopen before saving")
        yield
