from __future__ import annotations

"""Crash-recoverable publication of related output files.

A journal is written before any existing output is moved aside. A committed
marker separates rollback from cleanup so an interrupted publish is recoverable
without guessing which of several output files is authoritative.
"""

from collections.abc import Callable
import errno
import json
import logging
import os
import re
import stat
from pathlib import Path
import uuid


_LOG = logging.getLogger(__name__)


def _publish_temp_path(target: Path) -> Path:
    """Return a same-filesystem temporary path for one eventual atomic publish."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")


def journal_path(parent: Path, token: str, state: str = "pending", *, namespace: str) -> Path:
    return parent / f".{namespace}-publish-{token}.{state}.json"


def _replace_verified(source: Path, target: Path) -> None:
    """Verify a same-filesystem rename before advancing the journal state.

    Metadata identity is a bounded-cost move witness, not a content hash or
    protection against concurrent uncooperative writers. A no-op adapter
    must never count as publication or successful rollback.
    """
    before = source.lstat()
    os.replace(source, target)
    try:
        source.lstat()
    except FileNotFoundError:
        pass
    else:
        raise RuntimeError(f"Publication rename left its source in place: {source.name}")
    after = target.lstat()
    if (not stat.S_ISREG(after.st_mode)
            or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
            != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)):
        raise RuntimeError(f"Publication rename identity could not be verified: {target.name}")


def _unlink_verified(path: Path) -> None:
    """Confirm removal before retiring any recovery intent."""
    path.unlink(missing_ok=True)
    try:
        path.lstat()
    except FileNotFoundError:
        return
    raise OSError(errno.EIO, "Publication removal could not be verified", str(path))


def _write_journal(path: Path, payload: dict) -> None:
    temp = _publish_temp_path(path)
    try:
        with temp.open("w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        _replace_verified(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _recovery_path(value: object) -> Path:
    if not isinstance(value, str) or not value:
        raise ValueError("Invalid publication path")
    path = Path(value)
    if not path.is_absolute():
        raise ValueError("Publication recovery paths must be absolute")
    return path


def _unique_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate publication journal key")
        result[key] = value
    return result


def _validate_persisted_recovery(
    journal: Path, originals, staged, boundary: Path,
    allow_hidden_crop_target: Callable[[Path], bool] | None = None,
) -> None:
    """Validate every role before performing any persisted recovery mutation."""
    paths = [path for target, backup, _ in originals for path in (target, backup)] + staged
    if any(not path.resolve().is_relative_to(boundary) for path in paths):
        raise ValueError(f"Publication journal refers outside its project: {journal}")
    resolved = [path.resolve() for path in [journal, *paths]]
    if len(set(resolved)) != len(resolved):
        raise ValueError("Publication journal contains overlapping file roles")
    if any(path.is_symlink() or (path.exists() and not path.is_file())
           for path in [journal, *paths]):
        raise ValueError("Publication journal refers to a symlink or non-file")
    crop = journal.name.startswith(".crop-publish-")
    for target, backup, _ in originals:
        if (backup.parent != target.parent or not backup.name.startswith(f".{target.name}.")
                or not backup.name.endswith(".bak")):
            raise ValueError("Publication backup does not belong to its target")
        if crop:
            name = target.name
            is_crop = (name.endswith(".png") and any(
                marker in name for marker in ("_WW_", "_SW_", "_PIC_")
            ))
            is_manifest = name.endswith((".PWWords", ".PSWords", ".PPPictures", ".PWWWidths.json"))
            is_plan = target.parent == boundary / "CropPlan" and name.endswith(".json")
            is_unlined = target.parent == boundary / "PSW_UNLINED" and (
                (name.endswith(".png") and "_UL_" in name) or name.endswith(".UnlinedLines")
            )
            if not (is_crop or is_manifest or is_plan or is_unlined):
                raise ValueError(f"Not a crop publication target: {target}")
            if name.startswith(".") and (
                allow_hidden_crop_target is None or not allow_hidden_crop_target(target)
            ):
                raise ValueError(f"Not a crop publication target: {target}")
    for temp in staged:
        is_temp = temp.name.startswith(".") and temp.name.endswith(".tmp")
        is_preprocess = (not crop and temp.name.startswith((".preprocess-image-", ".preprocess-report-")))
        if not (is_temp or is_preprocess):
            raise ValueError("Publication stage is not a temporary file")


def _validate_profile_pair_roles(journal, originals, staged, targets):
    """A profile-pair journal may touch only the two caller-owned targets."""
    match = re.fullmatch(r"\.settings-profile-publish-([0-9a-f]{32})\.(?:pending|committed)\.json",
                         journal.name)
    if match is None or len(originals) != 2 or len(staged) != 2:
        raise ValueError("Invalid Settings/Profile journal roles")
    token = match.group(1)
    if {target for target, _, _ in originals} != set(targets):
        raise ValueError("Unexpected Settings/Profile target")
    for target, backup, _ in originals:
        if (target.parent != journal.parent
                or backup != target.with_name(f".{target.name}.{token}.bak")):
            raise ValueError("Unexpected Settings/Profile backup")
    for temp, (target, _, _) in zip(staged, originals):
        if temp.parent != target.parent or re.fullmatch(
            re.escape(f".{target.name}.") + r"[0-9a-f]{32}\.tmp", temp.name
        ) is None:
            raise ValueError("Unexpected Settings/Profile stage")


def recover_journal(
    journal: Path, *, allowed_root: Path | None = None,
    defer_committed_cleanup: bool = False,
    allow_hidden_crop_target: Callable[[Path], bool] | None = None,
    expected_profile_targets: tuple[Path, Path] | None = None,
) -> None:
    journal = Path(journal)
    pending = journal.name.endswith(".pending.json")
    committed = journal.name.endswith(".committed.json")
    if not (pending or committed):
        raise ValueError("Invalid publication journal state")
    suffix = ".pending.json" if pending else ".committed.json"
    opposite = ".committed.json" if pending else ".pending.json"
    sibling = journal.with_name(journal.name.removesuffix(suffix) + opposite)
    if sibling.exists() or sibling.is_symlink():
        raise ValueError("Ambiguous publication journal states; preserve recovery files")
    # A journal and the paths it names must stay inside the recovery boundary.
    if allowed_root is not None:
        boundary = Path(allowed_root).resolve()
        if not journal.resolve().is_relative_to(boundary):
            raise ValueError(f"Publication journal is outside its project: {journal}")
        if journal.is_symlink() or not journal.is_file():
            raise ValueError("Publication journal is a symlink or non-file")
    payload = json.loads(journal.read_text(encoding="utf-8"), object_pairs_hook=_unique_json_keys)
    if not isinstance(payload, dict) or type(payload.get("version")) is not int or payload["version"] != 1:
        raise ValueError(f"Unsupported publication transaction: {journal}")
    if not isinstance(payload.get("originals"), list) or not isinstance(payload.get("staged"), list):
        raise ValueError("Invalid publication journal file lists")
    originals = []
    for item in payload["originals"]:
        if (not isinstance(item, dict) or not {"target", "backup", "existed"} <= item.keys()
                or type(item["existed"]) is not bool):
            raise ValueError("Invalid publication original record")
        originals.append((_recovery_path(item["target"]), _recovery_path(item["backup"]), item["existed"]))
    staged = [_recovery_path(path) for path in payload["staged"]]
    if allowed_root is not None:
        _validate_persisted_recovery(journal, originals, staged, boundary, allow_hidden_crop_target)
    if expected_profile_targets is not None:
        if allowed_root is None:
            raise ValueError("Settings/Profile recovery requires a boundary")
        _validate_profile_pair_roles(journal, originals, staged, expected_profile_targets)
        if committed:
            # A committed pair must still contain both targets before we
            # discard its backups. Missing files require manual inspection.
            for target in expected_profile_targets:
                try:
                    mode = target.lstat().st_mode
                except FileNotFoundError:
                    raise ValueError("Committed Settings/Profile target is missing; preserve backups") from None
                if not stat.S_ISREG(mode):
                    raise ValueError("Committed Settings/Profile target is not a regular file")
    if pending:
        # Validate all original states before changing any file. Missing
        # originals and unexpected backups are not a completed rollback.
        for target, backup, existed in originals:
            if existed and not backup.exists() and not target.exists():
                raise ValueError(f"Publication original and backup are missing: {target}")
            if not existed and backup.exists():
                raise ValueError(f"Unexpected publication backup: {backup}")
        # Roll back a transaction that never received the durable commit marker.
        for target, backup, existed in reversed(originals):
            if backup.exists():
                _replace_verified(backup, target)
            elif not existed:
                _unlink_verified(target)
    # Once committed, these are only transaction-owned cleanup files. Leave
    # the marker in place if removing one fails, so a later open can retry.
    # Validation and pending rollback failures never take this path.
    cleanup = [backup for _, backup, _ in originals] if committed else []
    try:
        for path in (*cleanup, *staged, journal):
            _unlink_verified(path)
    except OSError as exc:
        if pending or not defer_committed_cleanup:
            raise
        _LOG.warning("Deferred committed publication cleanup (%s): %s", exc.errno, journal.name)


def _preflight_publication(pairs, stale_paths):
    """Validate live file roles before the first journal or rename."""
    stages = [temp for temp, _ in pairs]
    targets = [target for _, target in pairs]
    if len({path.resolve() for path in targets}) != len(targets):
        raise ValueError("Duplicate publication target")

    # A stale glob normally also contains the replacement target. Exact
    # duplicate target names are legitimate; aliases are not.
    originals = list(dict.fromkeys([*targets, *(Path(p) for p in stale_paths)]))
    roles = [*stages, *originals]
    if len({path.resolve() for path in roles}) != len(roles):
        raise ValueError("Overlapping publication file roles")

    existing = {}
    for path in roles:
        try:
            info = path.lstat()
        except FileNotFoundError:
            existing[path] = False
            continue
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"Publication path is not a regular file: {path.name}")
        existing[path] = True
    for stage in stages:
        if not existing[stage]:
            raise FileNotFoundError(f"Missing publication stage: {stage.name}")
    return [(target, existing[target]) for target in originals]


def publish_file_transaction(
    replacements: list[tuple[Path, Path]],
    *,
    namespace: str,
    rollback_failure: str,
    stale_paths: list[Path] | None = None,
    journal_directory: Path | None = None,
    defer_committed_cleanup: bool = False,
    verify_before_commit: Callable[[], None] | None = None,
) -> None:
    """Publish one page of files, rollback on errors, recover on next project open."""
    pairs = [(Path(temp), Path(target)) for temp, target in replacements]
    if not pairs and not stale_paths:
        return
    token = uuid.uuid4().hex
    originals = [
        (target, target.with_name(f".{target.name}.{token}.bak"), existed)
        for target, existed in _preflight_publication(pairs, stale_paths or [])
    ]
    directory = journal_directory if journal_directory is not None else originals[0][0].parent
    journal = journal_path(directory, token, namespace=namespace)
    committed = journal_path(directory, token, "committed", namespace=namespace)
    payload = {
        "version": 1,
        "originals": [
            {"target": str(target.resolve()), "backup": str(backup.resolve()), "existed": existed}
            for target, backup, existed in originals
        ],
        "staged": [str(temp.resolve()) for temp, _target in pairs],
    }
    # Make journal paths absolute: reopening from another working directory is safe.
    journal.parent.mkdir(parents=True, exist_ok=True)
    _write_journal(journal, payload)
    journal_bytes = journal.read_bytes()
    try:
        for target, backup, existed in originals:
            if existed:
                _replace_verified(target, backup)
        for temp, target in pairs:
            target.parent.mkdir(parents=True, exist_ok=True)
            _replace_verified(temp, target)
        if verify_before_commit is not None:
            # The caller's content check must run while rollback is still
            # possible. Exceptions take the existing pending rollback path.
            verify_before_commit()
        _replace_verified(journal, committed)
    except Exception:
        # Preserve the journal and backups for the next recovery if rollback fails.
        if not committed.exists():
            try:
                recover_journal(journal)
            except Exception as restore_exc:
                raise RuntimeError(rollback_failure) from restore_exc
        raise
    finally:
        if committed.exists():
            # A broken filesystem adapter can copy rather than move the marker,
            # or return a different destination. Do not destroy rollback
            # evidence when the commit state itself is ambiguous.
            if journal.exists() or committed.read_bytes() != journal_bytes:
                raise RuntimeError("Ambiguous publication commit marker; preserve recovery files")
            # Failed backup cleanup must leave the committed journal for recovery.
            recover_journal(committed, defer_committed_cleanup=defer_committed_cleanup)
