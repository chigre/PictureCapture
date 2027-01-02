"""Shared strict read-only manual-selection source validation."""
from __future__ import annotations

from pathlib import Path
from .candidate_delete import _load_unambiguous_json
from .transactions import _bytes_or_absent


def _validated_manual_selection(path: Path, stem: str) -> tuple[bytes | None, dict]:
    """A display fallback must never authorize wiping human selection bytes."""
    source = _bytes_or_absent(path)
    if source is None:
        return None, {"version": 1, "overrides": {}}
    try:
        document = _load_unambiguous_json(source)
    except (UnicodeError, ValueError, TypeError) as exc:
        raise RuntimeError("R3 人工候选选择文件损坏或含歧义字段，拒绝覆盖") from exc
    if (
        not isinstance(document, dict)
        or type(document.get("version", 1)) is not int
        or document.get("version", 1) != 1
        or ("page" in document and document["page"] != stem)
        or not isinstance(document.get("overrides"), dict)
    ):
        raise RuntimeError("R3 人工候选选择格式或页归属不可信，拒绝覆盖")
    document.setdefault("version", 1)
    return source, document
