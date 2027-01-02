"""Physical owner of crash-safe AppSettings JSON read/write semantics.

The public AppSettings class stays in models.py for serialized identity. Dependencies
are resolved by the original methods at call time so monkeypatches still work.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..persistence.configuration_scope import configuration_write_scope


def serialize_settings_json(self: Any, *, deps: dict[str, Any]) -> str:
    """Prepare the exact existing Settings payload without publishing a file."""
    payload = deps["canonicalize_app_settings_payload"](deps["asdict"](self))
    for name in ("guide_opacity", "headword_marker_opacity", "illustration_fill_opacity"):
        payload[name] = deps["_normalize_display_opacity"](payload.get(name, 40.0))
    return deps["json"].dumps(payload, ensure_ascii=False, indent=2)


def write_settings_json(self: Any, path: Path, *, deps: dict[str, Any]) -> None:
    """Stage whole settings JSON and verify the same-directory replacement."""
    Path = deps["Path"]
    tempfile = deps["tempfile"]
    os = deps["os"]
    _APP_SETTINGS_SAVE_LOCK = deps["_APP_SETTINGS_SAVE_LOCK"]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = serialize_settings_json(self, deps=deps)

    # Publish only fully written settings: interrupted writes must not
    # truncate an existing project configuration. A unique same-directory
    # temporary file also prevents parallel saves sharing a fixed .tmp.
    with configuration_write_scope(path), _APP_SETTINGS_SAVE_LOCK:
        # Match the bytes produced by the existing text-mode publisher,
        # including Windows line endings. Never skip replacing a symlink.
        expected = serialized.replace("\n", os.linesep).encode("utf-8")
        try:
            if not path.is_symlink() and path.is_file():
                with path.open("rb") as stream:
                    if stream.read(len(expected) + 1) == expected:
                        return
        except OSError:
            # A failed optional comparison must not prevent publication.
            pass
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as stream:
                temporary = Path(stream.name)
                stream.write(serialized)
                stream.flush()
                os.fsync(stream.fileno())
            if temporary.read_bytes() != expected:
                raise RuntimeError("Settings staging bytes do not match intended JSON")
            os.replace(temporary, path)
            if temporary.exists() or path.read_bytes() != expected:
                raise RuntimeError(
                    "Settings publication could not be verified; inspect the target "
                    "before retrying"
                )
        except Exception as publication_error:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError as cleanup_error:
                    failure = RuntimeError(
                        "Settings publication and temporary-file cleanup failed; "
                        "inspect the target and .tmp file"
                    )
                    failure.publication_error = publication_error
                    failure.cleanup_error = cleanup_error
                    raise failure from publication_error
            raise


def read_settings_json(cls: type[Any], path: Path, *, deps: dict[str, Any], include_profile_presence: bool = False) -> Any:
    """Migrate legacy configuration and preserve persisted defaults."""
    json = deps["json"]
    _normalize_display_opacity = deps["_normalize_display_opacity"]
    migrate_app_settings_payload = deps["migrate_app_settings_payload"]
    raw = json.loads(path.read_text(encoding="utf-8"))
    # Capture persisted presence before defaults or migrations alter the payload.
    has_profile = (bool(isinstance(raw, dict) and str(raw.get("dictionary_profile_id") or "").strip())
                   if include_profile_presence else False)
    # Existing project configs created before the 100%-width default
    # retain the historical 60% when this field was absent.
    raw.setdefault("paddle_separator_roi_width_ratio", 60.0)
    for name in ("guide_opacity", "headword_marker_opacity", "illustration_fill_opacity"):
        raw[name] = _normalize_display_opacity(raw.get(name, 40.0))
    raw = migrate_app_settings_payload(raw, cls)

    known = cls.__dataclass_fields__
    settings = cls(**{key: value for key, value in raw.items() if key in known})
    return (settings, has_profile) if include_profile_presence else settings
