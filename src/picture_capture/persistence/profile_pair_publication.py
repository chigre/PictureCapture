"""Exclusive-scope Settings/Profile publication pilot.

Not a GUI entry point. The caller must coordinate ALL writers and recovery
for this project directory before using these functions. Legacy Settings
writers do not yet share that ownership; do not automatically invoke this
pilot from project open or the wizard. This is process-crash recovery, not
an atomic snapshot for outside readers or a power-loss durability promise.
"""
from __future__ import annotations

import os
from pathlib import Path
import stat

from .configuration_scope import (
    configuration_directory_scope, configuration_journals, configuration_write_scope,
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
