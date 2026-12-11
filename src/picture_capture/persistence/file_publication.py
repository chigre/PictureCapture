from __future__ import annotations

"""Crash-recoverable publication of related output files.

A journal is written before any existing output is moved aside. A committed
marker separates rollback from cleanup so an interrupted publish is recoverable
without guessing which of several output files is authoritative.
"""

import json
import os
from pathlib import Path
import uuid


def _publish_temp_path(target: Path) -> Path:
    """Return a same-filesystem temporary path for one eventual atomic publish."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")


def journal_path(parent: Path, token: str, state: str = "pending", *, namespace: str) -> Path:
    return parent / f".{namespace}-publish-{token}.{state}.json"


def _write_journal(path: Path, payload: dict) -> None:
    temp = _publish_temp_path(path)
    try:
        with temp.open("w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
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


def _validate_persisted_recovery(journal: Path, originals, staged, boundary: Path) -> None:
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
            if not (is_crop or is_manifest or is_plan) or name.startswith("."):
                raise ValueError(f"Not a crop publication target: {target}")
    for temp in staged:
        is_temp = temp.name.startswith(".") and temp.name.endswith(".tmp")
        is_preprocess = (not crop and temp.name.startswith((".preprocess-image-", ".preprocess-report-")))
        if not (is_temp or is_preprocess):
            raise ValueError("Publication stage is not a temporary file")


def recover_journal(journal: Path, *, allowed_root: Path | None = None) -> None:
    journal = Path(journal)
    pending = journal.name.endswith(".pending.json")
    committed = journal.name.endswith(".committed.json")
    if not (pending or committed):
        raise ValueError("Invalid publication journal state")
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
        _validate_persisted_recovery(journal, originals, staged, boundary)
    if pending:
        # Roll back a transaction that never received the durable commit marker.
        for target, backup, existed in reversed(originals):
            if backup.exists():
                os.replace(backup, target)
            elif not existed:
                target.unlink(missing_ok=True)
    else:
        # The full new set was published. Keep it and discard its backups.
        for _target, backup, _existed in originals:
            backup.unlink(missing_ok=True)
    for temp in staged:
        temp.unlink(missing_ok=True)
    journal.unlink(missing_ok=True)


def publish_file_transaction(
    replacements: list[tuple[Path, Path]],
    *,
    namespace: str,
    rollback_failure: str,
    stale_paths: list[Path] | None = None,
    journal_directory: Path | None = None,
    defer_committed_cleanup: bool = False,
) -> None:
    """Publish one page of files, rollback on errors, recover on next project open."""
    pairs = [(Path(temp), Path(target)) for temp, target in replacements]
    if not pairs:
        return
    token = uuid.uuid4().hex
    old_candidates: list[Path] = []
    seen: set[str] = set()
    for path in [*(target for _temp, target in pairs), *(stale_paths or [])]:
        key = os.fspath(path)
        if key not in seen:
            seen.add(key)
            old_candidates.append(path)

    originals = [
        (target, target.with_name(f".{target.name}.{token}.bak"), target.exists())
        for target in old_candidates
    ]
    directory = journal_directory if journal_directory is not None else pairs[0][1].parent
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
    try:
        for target, backup, existed in originals:
            if existed:
                os.replace(target, backup)
        for temp, target in pairs:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(temp, target)
        os.replace(journal, committed)
    except Exception:
        # Preserve the journal and backups for the next recovery if rollback fails.
        try:
            recover_journal(journal)
        except Exception as restore_exc:
            raise RuntimeError(rollback_failure) from restore_exc
        raise
    finally:
        if committed.exists():
            # Failed backup cleanup must leave the committed journal for recovery.
            try:
                recover_journal(committed)
            except OSError:
                if not defer_committed_cleanup:
                    raise
