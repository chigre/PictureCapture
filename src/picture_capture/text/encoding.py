from __future__ import annotations

import codecs
from contextlib import contextmanager
from io import TextIOWrapper
from pathlib import Path

def from_bytes(data: bytes):
    """Load the optional detector only when Unicode/legacy decoding needs it."""
    from charset_normalizer import from_bytes as detect
    return detect(data)


_COMMON_CJK = frozenset(
    "的一是在不了有人我他这這中大来來上个個国國到说說们們为為子和你地出道也时時年得就那要"
    "下以生会會自着著去之过過家学學对對可她里裡后後小么麼心多天而能好都然没沒日于於起还還"
    "发發成事只作当當想看文无無开開手十用主行方又如前所本见見经經头頭面公同三已老从從动動"
    "两兩长長知民样樣现現分将將外但身些与與高意进進把法此实實回二理美点點月明其种種声聲全"
    "工己话話儿兒者向情部正名定女问問力机機给給等几幾很业業最间間新什打便位因重被走电電四"
    "第门門相次东東政海口使教西再平真听聽世气氣信北少关關并並内內数數化太目制合非型马馬色"
    "简簡体體词詞条條繁"
)


def _cjk_likelihood(text: str) -> int:
    # The score is additive. Count all three categories in one traversal;
    # common-character membership remains independent of Unicode ranges.
    common = cjk = hangul = 0
    for char in text:
        if char in _COMMON_CJK:
            common += 1
        if "\u3400" <= char <= "\u9fff":
            cjk += 1
        elif "\uac00" <= char <= "\ud7af":
            hangul += 1
    return common * 5 + cjk - hangul * 8


def decode_text_bytes(data: bytes) -> tuple[str, str]:
    """Decode imported text using BOMs, Unicode validity, and legacy fallbacks."""
    if data.startswith(codecs.BOM_UTF8):
        return data.decode("utf-8-sig"), "utf-8-sig"
    # UTF-32 LE starts with the UTF-16 LE BOM; match the longer BOM first.
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        return data.decode("utf-32"), "utf-32"
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16"), "utf-16"
    if b"\x00" in data:
        even_nulls = data[0::2].count(0) / max(1, (len(data) + 1) // 2)
        odd_nulls = data[1::2].count(0) / max(1, len(data) // 2)
        if max(even_nulls, odd_nulls) > 0.35:
            encoding = "utf-16-be" if even_nulls > odd_nulls else "utf-16-le"
            return data.decode(encoding), encoding
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    legacy_candidates: list[tuple[int, str, str]] = []
    for encoding in ("gb18030", "big5"):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        legacy_candidates.append((_cjk_likelihood(text), text, encoding))
    if legacy_candidates:
        score, text, encoding = max(legacy_candidates, key=lambda item: item[0])
        if score > 0:
            return text, encoding
    match = from_bytes(data).best()
    if match is not None and match.encoding:
        return str(match), str(match.encoding).lower()
    return data.decode("cp1252"), "cp1252"


def read_text_detected(path: str | Path) -> tuple[str, str]:
    """Read a user-supplied text file and return ``(text, detected_encoding)``."""
    return decode_text_bytes(Path(path).read_bytes())


def detect_text_file_encoding(
    path: str | Path, *, sample_size: int = 512 * 1024,
) -> str:
    """Detect a text file encoding from a bounded prefix suitable for streaming reads.

    Incremental decoders use final=False so a multibyte character split at
    the sample boundary is not mistaken for an invalid encoding.
    """
    path = Path(path)
    with path.open("rb") as handle:
        data = handle.read(max(4096, int(sample_size)))
    return _detect_text_sample(data)


def _detect_text_sample(data: bytes) -> str:
    """Use the same bounded-prefix policy for path and open-stream readers."""
    if data.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    # UTF-32 LE starts with the UTF-16 LE BOM; match the longer BOM first.
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        return "utf-32"
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    if b"\x00" in data:
        even_nulls = data[0::2].count(0) / max(1, (len(data) + 1) // 2)
        odd_nulls = data[1::2].count(0) / max(1, len(data) // 2)
        if max(even_nulls, odd_nulls) > 0.35:
            return "utf-16-be" if even_nulls > odd_nulls else "utf-16-le"

    try:
        decoder = codecs.getincrementaldecoder("utf-8")("strict")
        decoder.decode(data, final=False)
        return "utf-8"
    except UnicodeDecodeError:
        pass

    legacy_candidates: list[tuple[int, str]] = []
    for encoding in ("gb18030", "big5"):
        try:
            decoder = codecs.getincrementaldecoder(encoding)("strict")
            text = decoder.decode(data, final=False)
        except UnicodeDecodeError:
            continue
        legacy_candidates.append((_cjk_likelihood(text), encoding))
    if legacy_candidates:
        score, encoding = max(legacy_candidates, key=lambda item: item[0])
        if score > 0:
            return encoding

    match = from_bytes(data).best()
    if match is not None and match.encoding:
        return str(match.encoding).lower()
    return "cp1252"


_NATIVE_DETECT_TEXT_FILE_ENCODING = detect_text_file_encoding


@contextmanager
def _open_detected_text(path: str | Path):
    """Share the encoding detection and universal-newline stream owner."""
    path = Path(path)
    if detect_text_file_encoding is not _NATIVE_DETECT_TEXT_FILE_ENCODING:
        encoding = detect_text_file_encoding(path)
        with path.open("r", encoding=encoding, newline=None) as handle:
            yield handle
        return
    # Reopening a large wordlist repeats filesystem work and can select a
    # different file after an atomic replacement. Detect from the same handle
    # that supplies text, with the identical bounded prefix and newline policy.
    with path.open("rb") as source:
        encoding = _detect_text_sample(source.read(512 * 1024))
        source.seek(0)
        with TextIOWrapper(source, encoding=encoding, newline=None) as handle:
            yield handle


def iter_text_lines_detected(path: str | Path):
    """Detect and stream from one file handle; preserve alternate detectors."""
    with _open_detected_text(path) as handle:
        yield from handle


_NATIVE_ITER_TEXT_LINES_DETECTED = iter_text_lines_detected


def _read_noncomment_blocks(handle, *, chunk_size=262144):
    """Split bounded decoded chunks, matching iteration with newline=None.

    Only LF separates records (TextIOWrapper has already normalized CR/LF).
    Unlike str.splitlines, embedded Unicode separators remain inside words.
    Fragment lists prevent quadratic copying for unusually long lines.
    """
    result, parts = [], []
    for chunk in iter(lambda: handle.read(chunk_size), ""):
        lines = chunk.split("\n")
        if len(lines) == 1:
            parts.append(chunk)
            continue
        # ASCII proof excludes every non-LF str.strip whitespace character
        # and apostrophe; empty records are filtered below. A carried line
        # may contain earlier Unicode/whitespace, so check it separately.
        canonical = chunk.isascii() and not any(c in chunk for c in " \t\r\v\f\x1c\x1d\x1e\x1f'")
        no_comments = not canonical and "'" not in chunk
        if parts:
            parts.append(lines[0])
            lines[0] = "".join(parts)
            parts.clear()
            if canonical or no_comments:
                if (line := lines[0].strip()) and not line.startswith("'"):
                    result.append(line)
                del lines[0]
        tail = lines.pop()
        if tail:
            parts.append(tail)
        if canonical:
            result.extend(filter(None, lines))
        elif no_comments:
            result.extend(filter(None, map(str.strip, lines)))
        else:
            result.extend([line for raw in lines
                           if (line := raw.strip()) and not line.startswith("'")])
    if parts and (line := "".join(parts).strip()) and not line.startswith("'"):
        result.append(line)
    return result


def read_noncomment_text_lines(path: str | Path) -> list[str]:
    """Load reference words without a full-file decoded buffer."""
    if iter_text_lines_detected is not _NATIVE_ITER_TEXT_LINES_DETECTED:
        # Preserve explicit alternative readers and their iteration semantics.
        return [line for raw in iter_text_lines_detected(path)
                if (line := raw.strip()) and not line.startswith("'")]
    with _open_detected_text(path) as handle:
        return _read_noncomment_blocks(handle)
