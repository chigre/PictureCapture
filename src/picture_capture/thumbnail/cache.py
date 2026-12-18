"""Disposable, source-validated page-index PNG cache inside the project.

One flat folder holds human-readable page names.  If two sources share a
case-insensitive stem, only those pages use a stable short path-hash suffix.
The PNG metadata binds it to the exact source path and a content-aware source
fingerprint.  Never alter source scans, OCR, PDIC, SECTION or Profiles.
"""
from __future__ import annotations

from collections import Counter
from contextlib import closing
from concurrent.futures import CancelledError
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from threading import Event, Lock
import unicodedata
from typing import Iterable, Mapping

from PIL import ExifTags, Image, PngImagePlugin

from picture_capture.persistence.project_storage import storage_root
from picture_capture.preprocess.analysis_image import normalize_page_rgb
from picture_capture.preprocess.page_pixels import (
    normalize_owned_decoder_rgb, normalize_page_rgb as _canonical_normalize_page_rgb,
)

CACHE_VERSION = "page-index-v5"
CACHE_BOUNDS = (120, 120)
FINGERPRINT_KEY = "picture_capture_source_fingerprint"
SOURCE_KEY = "picture_capture_source_path_hash"
SOURCE_FILENAME_KEY = "picture_capture_original_filename"
_SAMPLE_BYTES = 32 * 1024
_WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


def thumbnail_cache_dir(project_root: Path) -> Path:
    return storage_root(project_root) / "cache" / "page_index_thumbnails"


def _canonical(source_path: Path) -> str:
    return str(Path(source_path).resolve())


def _canonical_hash(identity: str) -> str:
    return hashlib.sha256(identity.encode("utf-8", "surrogatepass")).hexdigest()


def _path_hash(source_path: Path) -> str:
    return _canonical_hash(_canonical(source_path))


def _safe_stem(source_path: Path, *, digest: str | None = None) -> str:
    """Keep ordinary names exactly, sanitizing only non-portable edge cases."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(source_path).stem)
    name = unicodedata.normalize("NFC", name).rstrip(" .")
    if not name:
        name = "page"
    # Windows also reserves device names followed by an extension.
    if name.split(".", 1)[0].rstrip(" ").casefold() in _WINDOWS_RESERVED:
        name = "_" + name
    # Bound UTF-8 bytes, not code points: supplementary-plane characters
    # consume four bytes each on Linux/macOS.
    encoded = name.encode("utf-8", "surrogatepass")
    if len(encoded) > 180:
        name = encoded[:166].decode("utf-8", "ignore") + "__" + (digest or _path_hash(source_path))[:12]
    return name


def thumbnail_name_map(image_paths: Iterable[Path]) -> dict[str, str]:
    """Deterministic flat filenames, safe for duplicate page names and Windows.

    E.g. 080127.jpg -> 080127.png. If both a/001.jpg and b/001.png
    exist, both are named 001__<stable-12-hex>.png.
    """
    identities = {_canonical(path): Path(path) for path in image_paths}
    stems = {identity: _safe_stem(path) for identity, path in identities.items()}
    counts = Counter(stem.casefold() for stem in stems.values())
    # Reserve ordinary unique names first. A generated hash-suffixed name
    # can itself be an actual source stem (or collide with another suffix).
    result = {identity: stem + ".png" for identity, stem in stems.items()
              if counts[stem.casefold()] == 1}
    used = {name.casefold() for name in result.values()}
    for identity in sorted(stems):
        if identity in result:
            continue
        stem = stems[identity]
        digest = _canonical_hash(identity)
        candidate = stem + "__" + digest[:12] + ".png"
        sequence = 0
        while candidate.casefold() in used:
            sequence += 1
            candidate = stem + "__" + digest[:12] + f"_{sequence}.png"
        result[identity] = candidate
        used.add(candidate.casefold())
    return result


class DeferredThumbnailNames(Mapping[str, str]):
    """One immutable project snapshot, materialized by the first worker lookup.

    Path.resolve() can touch the filesystem for every project page. Snapshot
    just the immutable Path objects on Tk; share the complete collision map
    across the two workers, never a partially filled set of names.
    """

    def __init__(self, image_paths: Iterable[Path]):
        self._paths = tuple(image_paths)
        self._lock = Lock()
        self._cancelled = Event()
        self._names: dict[str, str] | None = None

    def cancel(self) -> None:
        # The UI may retire this snapshot during a project switch. Never
        # take the worker's lock or wait for a filesystem call on Tk.
        self._cancelled.set()

    def _check_cancelled(self) -> None:
        if self._cancelled.is_set():
            raise CancelledError()

    def _active_paths(self):
        for path in self._paths:
            self._check_cancelled()
            yield path
        self._check_cancelled()

    def _resolve(self) -> dict[str, str]:
        self._check_cancelled()
        with self._lock:
            self._check_cancelled()
            if self._names is None:
                names = thumbnail_name_map(self._active_paths())
                self._check_cancelled()
                self._names = names
                self._paths = ()
            return self._names

    def __getitem__(self, identity: str) -> str:
        return self._resolve()[identity]

    def __iter__(self):
        return iter(self._resolve())

    def __len__(self) -> int:
        return len(self._resolve())


def thumbnail_cache_path(
    project_root: Path, source_path: Path, names: Mapping[str, str] | None = None,
) -> Path:
    identity = _canonical(source_path)
    return _bound_cache_path(project_root, Path(source_path), names, identity)


def _bound_cache_path(
    project_root: Path, source_path: Path, names: Mapping[str, str] | None,
    identity: str, *, digest: str | None = None,
) -> Path:
    filename = names.get(identity) if names is not None else None
    return thumbnail_cache_dir(project_root) / (filename or (_safe_stem(source_path, digest=digest) + ".png"))


def _metadata_identity(source_path: Path, *, digest: str | None = None) -> dict[str, str]:
    return {
        SOURCE_KEY: digest or _path_hash(source_path),
        SOURCE_FILENAME_KEY: Path(source_path).name,
    }


def _file_version(info) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _path_handle_match(path_info, handle_info, *, windows: bool) -> bool:
    # Windows' CRT descriptor stat does not expose the same file identifiers
    # as pathname stat, and can report timestamps at coarser precision.
    # Compare like with like for the full path and handle versions below.
    if windows:
        return (path_info.st_size == handle_info.st_size
                and path_info.st_mtime_ns // 1_000_000_000
                == handle_info.st_mtime_ns // 1_000_000_000)
    return _file_version(path_info) == _file_version(handle_info)


def source_fingerprint(source_path: Path) -> str:
    """Metadata + sampled actual source bytes, not just a filename/stat.

    Sample beginning, quartiles, middle and end (at most ~192KiB). This detects
    ordinary in-place edits even if size/mtime are preserved, without hashing
    every huge scan on each reopen. This is a *sample*, not a full-file hash.
    """
    return _fingerprint_resolved(Path(source_path).resolve())


def _fingerprint_resolved(path: Path, before: os.stat_result | None = None) -> str:
    if before is None:
        before = path.stat()
    h = hashlib.sha256()
    identity = [
        CACHE_VERSION, str(path), int(before.st_dev), int(before.st_ino),
        int(before.st_size), int(before.st_mtime_ns), int(before.st_ctime_ns),
    ]
    h.update(json.dumps(identity, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "surrogatepass"))
    size = before.st_size
    starts = sorted({0, max(0, size // 4 - _SAMPLE_BYTES // 2),
                     max(0, size // 2 - _SAMPLE_BYTES // 2),
                     max(0, size * 3 // 4 - _SAMPLE_BYTES // 2),
                     max(0, size - _SAMPLE_BYTES)})
    with path.open("rb") as stream:
        handle_before = os.fstat(stream.fileno())
        if not _path_handle_match(before, handle_before, windows=os.name == "nt"):
            raise OSError("Source image changed before thumbnail fingerprint read")
        for offset in starts:
            stream.seek(offset)
            block = stream.read(_SAMPLE_BYTES)
            h.update(offset.to_bytes(8, "little"))
            h.update(len(block).to_bytes(8, "little"))
            h.update(block)
        if _file_version(os.fstat(stream.fileno())) != _file_version(handle_before):
            raise OSError("Source image changed during thumbnail fingerprint read")
    after = path.stat()
    if _file_version(before) != _file_version(after):
        raise OSError("Source image changed while computing its thumbnail fingerprint")
    return h.hexdigest()


def _read_valid_thumbnail(
    cache_path: Path, fingerprint: str, metadata: Mapping[str, str] | None = None,
) -> Image.Image | None:
    try:
        # Verify and decode the same open file. Reopening the pathname
        # could read a different PNG after a concurrent atomic publication.
        # Pillow requires a new decoder after verify(), not a new file handle.
        with cache_path.open("rb") as stream:
            with Image.open(stream) as probe:
                if probe.format != "PNG" or probe.info.get(FINGERPRINT_KEY) != fingerprint:
                    return None
                if metadata is not None and any(probe.info.get(key) != value
                                                for key, value in metadata.items()):
                    return None
                if not (0 < probe.width <= CACHE_BOUNDS[0] and 0 < probe.height <= CACHE_BOUNDS[1]):
                    return None
                probe.verify()
            stream.seek(0)
            with Image.open(stream) as saved:
                saved.load()
                return saved.convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return None


def _private_gray_thumbnail_input(source):
    """Detach only proven opaque, unrotated, single-frame gray PNG pixels."""
    if (normalize_page_rgb is not _canonical_normalize_page_rgb
            or type(source) is not PngImagePlugin.PngImageFile
            or source.mode != "L" or source.width * source.height < 1_000_000):
        return None
    source.load()
    if (source.mode != "L" or "transparency" in source.info
            or source.getexif().get(ExifTags.Base.Orientation, 1) != 1
            or getattr(source, "n_frames", 1) != 1):
        return None
    return source.copy()


def _build_thumbnail(source_path: Path) -> Image.Image:
    """Antialias every scan mode before reducing it to a tiny full-page view.

    Pillow uses nearest-neighbor resizing for modes '1' and 'P' regardless
    of the LANCZOS argument. Converting *after* thumbnail() produced jagged
    black speckles for binary/paletted pages. Normalize EXIF, palette,
    bilevel and transparent pages to opaque RGB before resampling.
    """
    with Image.open(source_path) as source:
        try:
            source.draft("RGB", CACHE_BOUNDS)
            gray = _private_gray_thumbnail_input(source)
        except BaseException:
            source.close()
            raise
        if gray is not None:
            # Both integer reduction and Lanczos are channel-independent for
            # opaque gray pixels. Expand only the final tiny preview to RGB.
            with closing(gray):
                source.close()
                gray.thumbnail(CACHE_BOUNDS, Image.Resampling.LANCZOS)
                return gray.convert("RGB")
        display = normalize_owned_decoder_rgb(source, normalize_page_rgb)
    try:
        display.thumbnail(CACHE_BOUNDS, Image.Resampling.LANCZOS)
    except BaseException:
        display.close()
        raise
    return display


def _publish_cache(
    image: Image.Image, destination: Path, signature: str,
    metadata: Mapping[str, str] | None = None,
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".thumbnail-", suffix=".tmp", dir=str(destination.parent),
    )
    try:
        try:
            with os.fdopen(descriptor, "wb", closefd=False) as stream:
                meta = PngImagePlugin.PngInfo()
                meta.add_text(FINGERPRINT_KEY, signature)
                if metadata is not None:
                    for key, value in metadata.items():
                        meta.add_text(key, value)
                image.save(stream, format="PNG", pnginfo=meta)
                # This file is a disposable, source-validated preview, not user
                # data. Closing the stream before atomic replacement is enough
                # for concurrent readers; a crash-lost/corrupt cache is rebuilt
                # on next access. Avoid per-thumbnail disk durability barriers
                # that can stall viewport refresh on Windows/network storage.
        finally:
            os.close(descriptor)
        os.replace(temporary, destination)
    except BaseException:
        # The staging name is private; cleanup must not mask the write error.
        try:
            Path(temporary).unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _legacy_cache_path(project_root: Path, source_path: Path, *, digest: str | None = None) -> Path:
    digest = digest or _path_hash(source_path)
    return thumbnail_cache_dir(project_root) / digest[:2] / (digest + ".png")


def _retire_legacy_cache(project_root: Path, source_path: Path, *, digest: str | None = None) -> None:
    """Remove only a specifically recognized old generated thumbnail, never unknown files."""
    old = _legacy_cache_path(project_root, source_path, digest=digest)
    try:
        with Image.open(old) as preview:
            if (preview.format != "PNG" or
                not isinstance(preview.info.get(FINGERPRINT_KEY), str) or
                len(preview.info[FINGERPRINT_KEY]) != 64):
                return
        old.unlink()
        old.parent.rmdir()  # Only succeeds when no other old thumbnails remain.
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        pass


def get_page_thumbnail(
    project_root: Path, source_path: Path,
    names: Mapping[str, str] | None = None,
) -> Image.Image:
    """Always validate source identity, even if same-name PNG already exists."""
    # Pin one resolved target for sampling, naming and decoding; retain the
    # original spelling for the displayed filename and generated stem.
    source_path = Path(source_path)
    resolved = source_path.resolve()
    identity = str(resolved)
    digest = _canonical_hash(identity)
    before = resolved.stat()
    source_version = _file_version(before)
    signature = _fingerprint_resolved(resolved, before)
    destination = _bound_cache_path(project_root, source_path, names, identity, digest=digest)
    metadata = _metadata_identity(source_path, digest=digest)

    def source_is_current() -> bool:
        # Stat alone misses a symlink retarget to another name of the same inode.
        return (_canonical(source_path) == identity
                and _file_version(resolved.stat()) == source_version)

    # The project-level name map is mandatory for ambiguous stems. A cache
    # with the right filename but another page's metadata is stale and must
    # be replaced at this exact destination, not silently diverted elsewhere.
    cached = _read_valid_thumbnail(destination, signature, metadata)
    if cached is not None:
        try:
            # The fingerprint and cache read must describe the same source.
            # Check metadata again without rereading sampled source bytes.
            if not source_is_current():
                raise OSError("Source image changed during thumbnail cache read")
            return cached
        except BaseException:
            cached.close()
            raise

    # V1's old hash-directory metadata only checked path/stat, not source
    # image bytes. Never adopt an old thumbnail as proof of current pixels:
    # rebuild once from the scan, then safely retire the old disposable file.
    image = _build_thumbnail(resolved)
    try:
        # Never associate pixels decoded from an old source with a newer fingerprint.
        if _fingerprint_resolved(resolved) != signature or not source_is_current():
            raise OSError("Source image changed during thumbnail decode")
        try:
            _publish_cache(image, destination, signature, metadata)
        except OSError:
            # Read-only project cache: display still works from original/old preview.
            return image
        _retire_legacy_cache(project_root, source_path, digest=digest)
        return image
    except BaseException:
        image.close()
        raise


def display_page_thumbnail(
    project_root: Path, source_path: Path, width: int,
    names: Mapping[str, str] | None = None,
) -> Image.Image:
    image = get_page_thumbnail(project_root, source_path, names)
    try:
        image.thumbnail((int(width), round(int(width) * 1.4)), Image.Resampling.LANCZOS)
    except BaseException:
        image.close()
        raise
    return image
