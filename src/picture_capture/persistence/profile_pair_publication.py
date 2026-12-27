"""Exclusive-scope Settings/Profile publication.

Native Wizard saves and standard configuration writers share directory
ownership. Low-level callers must hold that same scope; external editors and
older application versions do not participate. Recovery is explicit, not an
atomic snapshot for outside readers or a power-loss durability promise.
"""
from __future__ import annotations

import os
from pathlib import Path
import stat

from .configuration_scope import (
    configuration_directory_scope, configuration_journals, configuration_write_scope,
    project_configuration_journals, require_clear_configuration_routes,
)
from .file_publication import _publish_temp_path, publish_file_transaction, recover_journal


def _targets(directory, settings_name):
    directory = Path(directory)
    if directory.is_symlink() or directory.is_junction() or not directory.is_dir():
        raise ValueError("Unsafe Settings/Profile directory")
    directory = directory.resolve()
    if settings_name not in {"settings.json", "picture_capture_settings.json"}:
        raise ValueError("Unknown Settings filename")
    return directory / settings_name, directory / "dictionary_profile.json"


def _read_regular(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise ValueError("Settings/Profile target must be a regular file")
    return path.read_bytes()


def _journals(directory):
    return configuration_journals(directory)


def read_profile_pair(directory, settings_name):
    """Capture both old byte values under the caller's exclusive scope."""
    targets = _targets(directory, settings_name)
    if _journals(targets[0].parent):
        raise RuntimeError("Unresolved Settings/Profile publication; recover first")
    return tuple(_read_regular(path) for path in targets)


def publish_profile_pair(directory, settings_name, *, expected, payloads):
    """Publish two prepared canonical byte strings or retain recoverable intent.

    expected is the caller's previously read (Settings, Profile) byte pair;
    None means that the corresponding original did not exist. A changed
    snapshot is rejected rather than overwritten. Caller owns exclusivity.
    """
    targets = _targets(directory, settings_name)
    directory = targets[0].parent
    if len(expected) != 2 or len(payloads) != 2 or any(type(b) is not bytes for b in payloads):
        raise ValueError("Expected two prepared Settings/Profile byte payloads")
    if read_profile_pair(directory, settings_name) != tuple(expected):
        raise RuntimeError("Settings/Profile changed since preparation")
    if tuple(payloads) == tuple(expected):
        return False
    stages = []
    try:
        for target, data in zip(targets, payloads):
            stage = _publish_temp_path(target)
            with stage.open("xb") as stream:
                stages.append(stage)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if stage.read_bytes() != data:
                raise RuntimeError("Settings/Profile stage verification failed")
        if read_profile_pair(directory, settings_name) != tuple(expected):
            raise RuntimeError("Settings/Profile changed during preparation")
        def verify_payloads():
            if tuple(_read_regular(path) for path in targets) != tuple(payloads):
                raise RuntimeError("Settings/Profile publication could not be verified")

        publish_file_transaction(list(zip(stages, targets)), namespace="settings-profile",
                                 rollback_failure="Settings/Profile rollback failed",
                                 defer_committed_cleanup=True,
                                 verify_before_commit=verify_payloads)
        verify_payloads()
        return True
    finally:
        # A surviving journal owns the stages. Never remove its recovery
        # evidence independently, including after an interrupted rollback.
        if not _journals(directory):
            for stage in stages:
                stage.unlink(missing_ok=True)


def recover_profile_pair(directory, settings_name):
    """Recover one owned journal under exclusive scope; never guess a route."""
    targets = _targets(directory, settings_name)
    directory = targets[0].parent
    journals = _journals(directory)
    if len(journals) > 1:
        raise RuntimeError("Multiple Settings/Profile journals; inspect before recovery")
    for journal in journals:
        recover_journal(journal, allowed_root=directory, expected_profile_targets=targets,
                        defer_committed_cleanup=True)
    return len(journals)


def publish_profile_pair_coordinated(directory, settings_name, *, expected, payloads):
    """Use the same cooperative lock as the standard single-file writers."""
    targets = _targets(directory, settings_name)
    with configuration_write_scope(targets[0]):
        return publish_profile_pair(targets[0].parent, settings_name,
                                    expected=expected, payloads=payloads)


def recover_profile_pair_coordinated(directory, settings_name):
    """Explicit recovery under shared ownership; never called by normal writes."""
    targets = _targets(directory, settings_name)
    with configuration_directory_scope(targets[0].parent, recovery=True):
        return recover_profile_pair(targets[0].parent, settings_name)


def inspect_project_profile_recovery(project_root):
    """Return one recoverable marker on the active route, or fail without writes."""
    from .project_storage import settings_path, profile_path
    root = Path(project_root).expanduser().resolve()
    markers = project_configuration_journals(root)
    if not markers:
        return None
    if len(markers) != 1:
        raise RuntimeError("Multiple Settings/Profile journals; inspect before recovery")
    marker = markers[0]
    target, sidecar = settings_path(root), profile_path(root)
    if target.parent != sidecar.parent or marker.parent != target.parent:
        raise RuntimeError("Settings/Profile recovery route is ambiguous; preserve recovery files")
    _targets(marker.parent, target.name)
    info = marker.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Unsafe Settings/Profile recovery marker")
    if not marker.name.endswith((".pending.json", ".committed.json")):
        raise ValueError("Invalid Settings/Profile recovery marker state")
    # Consent is specific to the observed marker version, not to future
    # transactions that might appear while the confirmation dialog is open.
    return (marker, target.name, marker.read_bytes())


def recover_project_profile_configuration(project_root, expected):
    """Explicit recovery of the confirmed marker, under shared writer ownership."""
    root = Path(project_root).expanduser().resolve()
    observed = inspect_project_profile_recovery(root)
    if expected is None or observed != expected:
        raise RuntimeError("Settings/Profile recovery marker changed; inspect again")
    marker, settings_name, _ = observed
    with configuration_directory_scope(marker.parent, recovery=True):
        if inspect_project_profile_recovery(root) != expected:
            raise RuntimeError("Settings/Profile recovery marker changed; inspect again")
        recover_profile_pair(marker.parent, settings_name)
        # Committed cleanup may be deferred on a denied unlink. Do not claim
        # success or permit project opening while any recovery intent remains.
        require_clear_configuration_routes(root)
