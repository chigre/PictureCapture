"""Page-local auxiliary crop boundaries, deliberately independent of PDIC.

These lines are physical partition hints and never carry Entry identity,
headword text or PDIC numbering. They are saved in a dedicated JSON sidecar.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import os
import tempfile

from ..persistence.project_storage import is_managed_project, storage_root

FORMAT = "picture-capture-auxiliary-lines-v1"


@dataclass(frozen=True)
class AuxiliaryLine:
    x: int
    y: int


def auxiliary_line_path(image_path: str | Path) -> Path:
    page = Path(image_path)
    root = page.parent
    folder = storage_root(root) / "data" if is_managed_project(root) else root / "QT"
    return folder / "AuxiliaryLines" / f"{page.stem}.json"


def _auxiliary_source(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        if path.is_symlink():
            raise
        return None


def _parse_auxiliary_lines(source: bytes | None, *, strict: bool) -> list[AuxiliaryLine]:
    if source is None:
        return []
    try:
        payload = json.loads(source.decode("utf-8"))
    except (ValueError, RecursionError):
        if strict:
            raise
        return []
    if (not isinstance(payload, dict) or payload.get("format") != FORMAT
            or not isinstance(payload.get("lines"), list)):
        if strict:
            raise ValueError("Invalid auxiliary line document")
        return []
    result = []
    for item in payload["lines"]:
        try:
            x, y = int(item["x"]), int(item["y"])
            if x < 0 or y < 0:
                raise ValueError("Invalid auxiliary line coordinates")
        except (TypeError, ValueError, KeyError, OverflowError) as exc:
            if strict:
                raise ValueError("Invalid auxiliary line coordinates") from exc
            continue
        result.append(AuxiliaryLine(x, y))
    return result


def read_auxiliary_lines(image_path: str | Path, *, strict: bool = False) -> list[AuxiliaryLine]:
    """Read crop hints tolerantly; require intact data before enabling edits."""
    try:
        return read_auxiliary_edit_source(image_path, strict=strict)[1]
    except OSError:
        if strict:
            raise
        return []


def read_auxiliary_edit_source(image_path: str | Path, *, strict: bool = True):
    source = _auxiliary_source(auxiliary_line_path(image_path))
    return source, _parse_auxiliary_lines(source, strict=strict)


_UNCHECKED = object()


class AuxiliaryLineConflict(RuntimeError):
    """The sidecar no longer matches the version presented to the editor."""


class AuxiliaryPublicationUnconfirmed(OSError):
    """The replace returned, but the new sidecar could not be verified."""


def write_auxiliary_lines(image_path: str | Path, lines) -> Path:
    path = auxiliary_line_path(image_path)
    _publish_auxiliary_lines(path, lines)
    return path


def publish_auxiliary_edit(image_path: str | Path, lines, expected: bytes | None) -> bytes:
    return _publish_auxiliary_lines(auxiliary_line_path(image_path), lines, expected=expected)


def _publish_auxiliary_lines(path, lines, *, expected=_UNCHECKED) -> bytes:
    payload = {
        "format": FORMAT,
        "lines": [{"x": int(line.x), "y": int(line.y)} for line in lines],
    }
    data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # Compare immediately before replace; this is not an inter-process
        # atomic CAS, but an already observed external edit is never replaced.
        if expected is not _UNCHECKED and _auxiliary_source(path) != expected:
            raise AuxiliaryLineConflict("Sidecar changed since load")
        os.replace(temporary, path)
        # A normal return from a filesystem adapter is not proof that the
        # staging file was consumed or that our exact bytes reached the target.
        # Never attempt rollback over another writer's post-replace bytes.
        try:
            if Path(temporary).exists() or _auxiliary_source(path) != data:
                raise AuxiliaryPublicationUnconfirmed("Auxiliary sidecar publication not confirmed")
        except AuxiliaryPublicationUnconfirmed:
            raise
        except OSError as exc:
            raise AuxiliaryPublicationUnconfirmed("Auxiliary sidecar readback failed") from exc
    finally:
        Path(temporary).unlink(missing_ok=True)
    return data


class AuxiliaryLineEdits:
    """Small undoable state machine shared by click/drag/delete UI actions."""

    def __init__(self, lines=()):
        self.lines = list(lines)
        self._history: list[list[AuxiliaryLine]] = []

    def staged(self):
        staged = AuxiliaryLineEdits(self.lines)
        staged._history = list(self._history)
        return staged

    def accept(self, staged):
        self.lines, self._history = staged.lines, staged._history

    def snapshot(self):
        self._history.append(list(self.lines))
        if len(self._history) > 100:
            self._history.pop(0)

    def add(self, line: AuxiliaryLine):
        self.snapshot()
        self.lines.append(line)

    def move(self, index: int, line: AuxiliaryLine):
        if not (0 <= index < len(self.lines)):
            return False
        self.snapshot()
        self.lines[index] = line
        return True

    def delete(self, index: int):
        if not (0 <= index < len(self.lines)):
            return False
        self.snapshot()
        self.lines.pop(index)
        return True

    def undo(self):
        if not self._history:
            return False
        self.lines = self._history.pop()
        return True
