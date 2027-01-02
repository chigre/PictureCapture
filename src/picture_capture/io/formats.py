from __future__ import annotations

from pathlib import Path
import os
import re
import tempfile

from ..models import Entry, PolygonRegion
from ..text.encoding import decode_text_bytes, read_text_detected
from ..persistence.project_storage import pdic_path_for_image, note_page_artifact_edit


def pdic_path(image_path: Path) -> Path:
    """Return the active PDIC path for legacy or managed-v2 projects."""
    return pdic_path_for_image(image_path)


def write_text_atomic(path: Path, text: str, *, encoding: str = "utf-8") -> None:
    """Publish one text file atomically so concurrent readers never see a partial write."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding=encoding,
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        # Verify the stage against the intended text, including native
        # newline translation, before it can replace the previous file.
        expected_bytes = native_text_bytes(text, encoding=encoding)
        if temp_path.read_bytes() != expected_bytes:
            raise RuntimeError("Atomic sidecar staging bytes do not match intended text")
        os.replace(temp_path, path)
        # A filesystem adapter may return normally without moving the staged
        # file. A concurrent writer may also replace the destination after
        # our call. Neither case can be reported as a successful PDIC/PPP
        # publication: fail closed and never overwrite a foreign version.
        try:
            staging_remains = temp_path.exists()
            committed_bytes = path.read_bytes()
        except OSError as verification_error:
            failure = RuntimeError(
                "Atomic sidecar replace returned but its disk state cannot "
                "be verified; inspect the target and .tmp file"
            )
            failure.verification_error = verification_error
            raise failure from verification_error
        if staging_remains or committed_bytes != expected_bytes:
            raise RuntimeError(
                "Atomic sidecar replace returned without a verified byte-exact "
                "publication; inspect the target and .tmp file"
            )
    except Exception as publication_error:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError as cleanup_error:
                # Failure to remove an unfinished PDIC/PPP staging file must
                # not hide the original write/replace error. Keep both exact
                # exception objects available for safe manual recovery.
                failure = RuntimeError(
                    "Atomic sidecar publication failed and temporary-file "
                    "cleanup also failed; inspect the target and .tmp file"
                )
                failure.publication_error = publication_error
                failure.cleanup_error = cleanup_error
                raise failure from publication_error
        raise


def native_text_bytes(text: str, *, encoding: str = "utf-8") -> bytes:
    """Match default text-mode newline translation for unpublished proposals."""
    return text.replace("\n", os.linesep).encode(encoding)

def _file_bytes_equal(target: Path, payload: bytes) -> bool:
    """Compare complete file bytes with bounded temporary memory."""
    chunk_size = max(65536, min(1024 * 1024, len(payload)))
    offset = 0
    equal = True
    with target.open("rb") as stream:
        for chunk in iter(lambda: stream.read(chunk_size), b""):
            end = offset + len(chunk)
            if equal and (end > len(payload) or chunk != payload[offset:end]):
                equal = False
            offset = end
    return equal and offset == len(payload)


def write_text_if_changed(path: Path, text: str, *, encoding: str = "utf-8") -> bool:
    """Skip atomic replacement when the serialized content is already identical.

    Compare file bytes, not timestamps: existing files retain their mtime when
    nothing changed, while changed files still use the existing atomic writer.
    """
    target = Path(path)
    # write_text_atomic uses text mode; Windows stores its LF lines as CRLF.
    payload = native_text_bytes(text, encoding=encoding)
    try:
        if _file_bytes_equal(target, payload):
            return False
    except FileNotFoundError:
        pass
    write_text_atomic(target, text, encoding=encoding)
    note_page_artifact_edit(target)
    return True


def read_pdic(path: Path) -> list[Entry]:
    if not path.exists():
        return []
    return _parse_pdic_text(path, read_text_detected(path)[0])


def parse_pdic_bytes(path: Path, data: bytes) -> list[Entry]:
    """Decode and parse the exact captured bytes without reopening the file."""
    return _parse_pdic_text(path, decode_text_bytes(data)[0])


def _iter_pdic_fields(path: Path, text: str):
    """Validate every row using the same coordinates as the full reader."""
    for number, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        fields = raw.split("#")
        if len(fields) < 3:
            raise ValueError(f"{path.name} 第 {number} 行不是有效的 PDIC 记录")
        try:
            x, y = int(float(fields[1])), int(float(fields[2]))
        except ValueError as exc:
            raise ValueError(f"{path.name} 第 {number} 行坐标无效") from exc
        yield fields, x, y


def count_pdic_entries(path: Path) -> int:
    """Count validated markers without allocating Entry objects.

    Do not stop at the first valid row: malformed later records must fail
    exactly as they do in read_pdic. Encoding detection is unchanged.
    """
    if not path.exists():
        return 0
    return sum(1 for _ in _iter_pdic_fields(path, read_text_detected(path)[0]))


def _parse_pdic_text(path: Path, text: str) -> list[Entry]:
    entries: list[Entry] = []
    for fields, x, y in _iter_pdic_fields(path, text):
        entries.append(
            Entry(
                word=fields[0],
                x=x,
                y=y,
                current_page=fields[5] if len(fields) > 5 else path.stem,
                previous_page=fields[6] if len(fields) > 6 else "@",
                next_page=fields[7] if len(fields) > 7 else "@",
            )
        )
    return entries


# Both readers use str.splitlines(): no record separator can be literal
# text in PDIC or OCRed. Keep tabs and map CRLF to two spaces as before.
_RECORD_LINE_BREAKS = "\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029"
_LINE_TRANSLATION = str.maketrans(dict.fromkeys(_RECORD_LINE_BREAKS, " "))
_RECORD_LINE_BREAK = re.compile(f"[{_RECORD_LINE_BREAKS}]")
_PDIC_WORD_TRANSLATION = {**_LINE_TRANSLATION, ord("#"): "＃"}
_PDIC_WORD_UNSAFE = re.compile(f"[#{_RECORD_LINE_BREAKS}]")


def flatten_record_line_breaks(text: str) -> str:
    """Keep one line-oriented record; do not change its other characters."""
    return text.translate(_LINE_TRANSLATION) if _RECORD_LINE_BREAK.search(text) else text


def canonical_pdic_word(word: str) -> str:
    """Return the editable headword that will survive a PDIC round trip."""
    # Record breaks are whitespace. Trim first so no outer breaks need
    # reprocessing, while retaining validation of non-string input.
    word = word.strip()
    if _PDIC_WORD_UNSAFE.search(word):
        return word.translate(_PDIC_WORD_TRANSLATION)
    return word


def serialize_pdic_text(entries: list[Entry], image_width: int, pages: tuple[str, str, str]) -> str:
    """Serialize PDIC without touching disk; the caller owns publication."""
    current, previous, following = pages
    # Keep the legacy literal '#' page-token behavior: existing projects
    # and their neighbours must remain editable. Merged backup restoration
    # already refuses ambiguous current-page attribution. Do not silently
    # transliterate a filename or introduce a new escaping convention here.
    # Actual record breaks still cannot be represented in a single row.
    if entries:
        for name, token in zip(("current", "previous", "following"), pages):
            if not isinstance(token, str) or not token or _RECORD_LINE_BREAK.search(token):
                raise ValueError(
                    f"PDIC {name} page identifier contains a record break or is empty: {token!r}"
                )
    records: list[str] = []
    for entry in entries:
        x_percent = round(entry.x / image_width * 100, 2) if image_width else 0
        y_percent = round(entry.y / image_width * 100, 2) if image_width else 0
        word = canonical_pdic_word(entry.word)
        records.append(
            f"{word}#{entry.x}#{entry.y}#{x_percent:g}#{y_percent:g}#"
            f"{current}#{previous}#{following}"
        )
    return "\n".join(records) + ("\n" if records else "")

def write_pdic(path: Path, entries: list[Entry], image_width: int, pages: tuple[str, str, str]) -> bool:
    # Shared persistence boundary: callers include deferred saves and batch
    # writers, which do not always pass through the GUI save method.
    marker = path.with_name(f".{path.name}.r3-inflight.json")
    # exists() follows symlinks and would treat an unresolved/dangling
    # R3 recovery journal as absent. Only a missing directory entry
    # clears ownership; unreadable marker status must fail closed.
    try:
        marker.lstat()
    except FileNotFoundError:
        pass
    else:
        raise RuntimeError("Unresolved R3 transaction; refusing PDIC write")
    path.parent.mkdir(parents=True, exist_ok=True)
    return write_text_if_changed(
        path, serialize_pdic_text(entries, image_width, pages), encoding="utf-8",
    )


def read_picdic_index_records(path: Path, fallback_page: str = "") -> list[str]:
    """Convert saved PDIC rows to PicDic index rows without changing coordinates.

    Output rows have exactly four tab-separated fields::

        WORD\txx.xx\tyy.yy\tpage

    X/Y percentages are read from PDIC fields 4/5 (zero-based 3/4) rather
    than recalculated.  Keeping the stored values is important because PDIC
    is the coordinate source of truth for downstream PicDic conversion.
    """
    records: list[str] = []
    if not path.exists():
        return records
    for number, raw in enumerate(read_text_detected(path)[0].splitlines(), 1):
        if not raw.strip():
            continue
        fields = raw.split("#")
        if len(fields) < 5:
            raise ValueError(f"{path.name} 第 {number} 行缺少 X/Y 比例，无法导出 PicDic 索引")
        word = fields[0].replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()
        if not word:
            continue
        try:
            x_percent = float(fields[3].strip().rstrip("%"))
            y_percent = float(fields[4].strip().rstrip("%"))
        except ValueError as exc:
            raise ValueError(f"{path.name} 第 {number} 行 X/Y 比例无效") from exc
        page = (fields[5].strip() if len(fields) > 5 else "") or str(fallback_page or path.stem)
        page = page.replace("\t", " ").replace("\r", " ").replace("\n", " ")
        records.append(f"{word}\t{x_percent:.2f}\t{y_percent:.2f}\t{page}")
    return records


def read_ppp(path: Path) -> list[PolygonRegion]:
    if not path.exists():
        return []
    return _parse_ppp_text(read_text_detected(path)[0])


def parse_ppp_bytes(data: bytes) -> list[PolygonRegion]:
    """Parse the exact captured PPP bytes with the legacy encoding policy."""
    return _parse_ppp_text(decode_text_bytes(data)[0])


def count_ppp_regions(path: Path) -> int:
    """Count validated PPP rows without retaining polygons or coordinate pairs."""
    if not path.exists():
        return 0
    return _count_ppp_text(read_text_detected(path)[0])


def _iter_ppp_fields(text: str):
    for raw in text.splitlines():
        if not raw.strip():
            continue
        fields = raw.split("\t")
        if len(fields) >= 3:
            yield fields


def _parse_ppp_text(text: str) -> list[PolygonRegion]:
    regions: list[PolygonRegion] = []
    for fields in _iter_ppp_fields(text):
        points: list[tuple[int, int]] = []
        for token in fields[2].split("|"):
            if not token or "," not in token:
                continue
            x, y = token.split(",", 1)
            points.append((int(float(x)), int(float(y))))
        regions.append(PolygonRegion(label=fields[1], points=points))
    return regions


def _count_ppp_text(text: str) -> int:
    count = 0
    for fields in _iter_ppp_fields(text):
        # Validate every coordinate in the historical order, including
        # float-to-int failures in later rows. Never retain vertex objects.
        for token in fields[2].split("|"):
            if not token or "," not in token:
                continue
            x, y = token.split(",", 1)
            int(float(x))
            int(float(y))
        count += 1
    return count


def write_ppp(path: Path, regions: list[PolygonRegion], page_stem: str) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for index, region in enumerate(regions, 1):
        label = region.label or f"{page_stem}|P_{index:02d}|1|{page_stem}|"
        coords = "".join(f"|{x},{y}" for x, y in region.points)
        lines.append(f"{index}\t{label}\t{coords}")
    return write_text_if_changed(
        path, "\n".join(lines) + ("\n" if lines else ""), encoding="utf-8",
    )
