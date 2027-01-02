"""Read-only project cover detection and natural scanned-page enumeration."""
from __future__ import annotations
from pathlib import Path
import re
import os

_NATURAL_DIGITS = re.compile(r"(\d+)")

def is_project_cover_image(path: Path, *, cover_stems, cover_extensions) -> bool:
    """Return True for a reserved project-card cover asset."""
    return (
        path.stem.casefold() in {stem.casefold() for stem in cover_stems}
        and path.suffix.casefold() in cover_extensions
        and path.is_file()
    )

def project_cover_path(root: Path, *, candidates: tuple[Path, ...] | None = None, cover_stems, cover_extensions) -> Path | None:
    """Find the preferred project cover without treating it as a scanned page."""
    root = Path(root)
    # _cover.* is the simple current convention. _project_cover.* remains a
    # compatibility fallback for projects that used the earlier name.
    matches = None
    for stem in cover_stems:
        for suffix in cover_extensions:
            candidate = root / f"{stem}{suffix}"
            if candidate.is_file():
                return candidate
            # Build the case-insensitive fallback inventory once, lazily.
            # Only possible covers need a filesystem type check. Preserve
            # exact-name preference and the original inventory order.
            if matches is None:
                try:
                    items = candidates if candidates is not None else tuple(root.iterdir())
                except OSError:
                    return None
                matches = {}
                wanted_stems = {name.casefold() for name in cover_stems}
                for item in items:
                    key = (item.stem.casefold(), item.suffix.casefold())
                    if key[0] in wanted_stems and key[1] in cover_extensions:
                        matches.setdefault(key, []).append(item)
            for item in matches.get((stem.casefold(), suffix), ()):
                if item.is_file():
                    return item
    return None

def project_page_images(root: Path, *, candidates: tuple[Path, ...] | None = None, image_extensions, is_cover_fn, natural_key_fn, native_cover_names=None) -> list[Path]:
    """Return actual scanned pages, excluding the reserved project cover."""
    root = Path(root)
    try:
        if candidates is not None:
            pages = [path for path in candidates
                     if path.suffix.lower() in image_extensions
                     and path.is_file() and not is_cover_fn(path)]
        else:
            pages = []
            # Native directory entries usually already carry file type data.
            # Preserve symlink resolution and pathlib's platform error policy.
            suffixes = tuple(image_extensions)
            with os.scandir(root) as entries:
                for entry in entries:
                    if not entry.name.lower().endswith(suffixes):
                        continue
                    path = Path(entry.path)
                    if path.suffix.lower() not in image_extensions:
                        continue
                    try:
                        regular = entry.is_file(follow_symlinks=False)
                        if not regular:
                            regular = path.is_file()
                    except OSError:
                        regular = path.is_file()
                    if regular:
                        # Native reserved names are a finite, case-folded set.
                        # Possible covers still get their real type check;
                        # explicit candidates and alternate predicates keep
                        # the historical per-path callback contract.
                        if (native_cover_names is not None
                                and entry.name.casefold() not in native_cover_names):
                            pages.append(path)
                        elif not is_cover_fn(path):
                            pages.append(path)
    except OSError:
        return []
    return sorted(pages, key=lambda p: natural_key_fn(p.name))

def natural_text_key(value: object) -> tuple:
    """Return the application's single natural, case-insensitive sort key."""
    parts = _NATURAL_DIGITS.split(str(value or "").casefold())
    return tuple([(0, int(part)) if part.isdecimal() else (1, part) for part in parts if part])
