from __future__ import annotations

"""Low-level PDIC backup restore primitives.

This module owns deterministic page-token resolution, merged-PDIC parsing and
one-page atomic publication.  It deliberately contains no Tk/UI orchestration;
controllers decide scope, confirmation, batch lifetime and refresh behavior.
"""

from dataclasses import dataclass
import os
from pathlib import Path
import re

from ..io.formats import write_pdic
from ..models import IMAGE_EXTENSIONS
from ..models import Entry as WordEntry
from ..persistence.project_storage import note_page_artifact_edit


@dataclass(frozen=True)
class _PageTokenLookup:
    literal: set[str]
    folded: dict[str, str | None]
    numeric: dict[int, str]
    suffix: dict[int, str]


def build_page_lookup(page_stems: list[str]) -> _PageTokenLookup:
    """Index exact stems and unique legacy aliases for constant-time lookup."""
    literal = set(page_stems)
    folded: dict[str, str | None] = {}
    numeric_candidates: dict[int, list[str]] = {}
    suffix_candidates: dict[int, list[str]] = {}
    for stem in page_stems:
        key = stem.casefold()
        if key not in folded:
            folded[key] = stem
        elif folded[key] != stem:
            folded[key] = None
        if stem.isdecimal():
            numeric_candidates.setdefault(int(stem), []).append(stem)
        match = re.search(r"(\d+)$", stem)
        if match:
            suffix_candidates.setdefault(int(match.group(1)), []).append(stem)
    numeric = {
        number: values[0]
        for number, values in numeric_candidates.items()
        if len(values) == 1
    }
    suffix = {
        number: values[0]
        for number, values in suffix_candidates.items()
        if len(values) == 1
    }
    return _PageTokenLookup(literal, folded, numeric, suffix)


def resolve_page_token(
    token: str,
    page_stems: list[str],
    lookup: _PageTokenLookup | None = None,
) -> str | None:
    """Resolve a literal stem first, then only unambiguous legacy aliases."""
    index = lookup or build_page_lookup(page_stems)
    raw = str(token)
    if raw and raw in index.literal:
        return raw
    normalized = raw.strip()
    if not normalized:
        return None
    # The writer stores the image stem, which may itself contain dots or end
    # in an image extension. Resolve it before interpreting a legacy filename.
    path = Path(normalized)
    cleaned = path.name
    if cleaned in index.literal:
        return cleaned
    key = cleaned.casefold()
    if key in index.folded:
        return index.folded[key]  # A collision must not fall through.
    extension = path.suffix.casefold()
    if extension in IMAGE_EXTENSIONS or extension == ".pdic":
        cleaned = path.stem
        if cleaned in index.literal:
            return cleaned
        cleaned = cleaned.strip()
        if cleaned in index.literal:
            return cleaned
        key = cleaned.casefold()
        if key in index.folded:
            return index.folded[key]
    if cleaned.isdecimal():
        number = int(cleaned)
        if number in index.numeric:
            return index.numeric[number]
        return index.suffix.get(number)
    return None


def parse_merged_pdic_text(
    text: str,
    page_stems: list[str],
) -> tuple[dict[str, list[WordEntry]], dict[str, int]]:
    """Parse a whole-dictionary PDIC backup into independent per-page entries."""
    mapping: dict[str, list[WordEntry]] = {stem: [] for stem in page_stems}
    lookup = build_page_lookup(page_stems)
    split_stems: dict[str, list[list[str]]] = {}
    for stem in page_stems:
        if "#" in stem:
            parts = stem.split("#")
            split_stems.setdefault(parts[0], []).append(parts)
    matched = 0
    unmatched = 0
    nonblank = 0
    last_token: str | None = None
    page: str | None = None
    for line_no, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        nonblank += 1
        fields = raw.split("#")
        if len(fields) < 8:
            raise ValueError(
                f"整体 PDIC 第 {line_no} 行字段不足 8 个，不是有效 PDIC 记录"
            )
        try:
            x = int(float(fields[1]))
            y = int(float(fields[2]))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"整体 PDIC 第 {line_no} 行坐标无效") from exc
        # A merged export normally contains long runs of the same page.
        # Reuse only the preceding exact token (including a resolved miss),
        # after validating every record's coordinates and field count.
        token = fields[5]
        # The old format cannot escape a literal '#'. Only stop when the
        # current-page field can actually encode a known split stem and
        # enough fields remain for both neighbours; unrelated extended rows
        # and ordinary backups keep their established interpretation.
        if len(fields) > 8:
            for parts in split_stems.get(token, ()):
                end = 5 + len(parts)
                if len(fields) >= end + 2 and fields[5:end] == parts:
                    page_name = "#".join(parts)
                    raise ValueError(
                        f"整体 PDIC 第 {line_no} 行可能属于页面 {page_name!r}；"
                        "旧格式不能区分页名中的 #，为避免恢复到错误页面，未覆盖备份目标。"
                        "请核对原来的逐页 PDIC。"
                    )
        if token != last_token:
            page = resolve_page_token(token, page_stems, lookup)
            last_token = token
        if page is None:
            unmatched += 1
            continue
        mapping[page].append(
            WordEntry(
                word=str(fields[0]),
                x=x,
                y=y,
                current_page=page,
                previous_page=str(fields[6] or "@"),
                next_page=str(fields[7] or "@"),
            )
        )
        matched += 1
    if nonblank == 0:
        raise ValueError("整体 PDIC 文件为空，没有可用于恢复的记录。")
    if matched == 0:
        raise ValueError(
            "整体 PDIC 中没有任何记录能对应当前项目页面，请核对是否选择了正确文件。"
        )
    return mapping, {
        "records": nonblank,
        "matched": matched,
        "unmatched": unmatched,
    }


def write_pdic_atomic(
    target: Path,
    entries: list[WordEntry],
    image_width: int,
    pages: tuple[str, str, str],
) -> None:
    """Atomically replace one page PDIC without bypassing R3 ownership."""
    from .transactions import _marker_present

    target = Path(target)
    marker = target.with_name(f".{target.name}.r3-inflight.json")

    def assert_unclaimed() -> None:
        # write_pdic(temp) checks the TEMP filename's marker, not this
        # real destination. An unfinished R3 bundle owns the destination
        # and must never be replaced through the staging path.
        if _marker_present(marker):
            raise RuntimeError("Unresolved R3 recovery marker; refusing PDIC write")

    assert_unclaimed()
    temp = target.with_name(f".{target.name}.restore.tmp")
    try:
        write_pdic(temp, entries, image_width, pages)
        # The journal can be created during the staging write. Check
        # immediately before replace; this remains an optimistic guard,
        # not an OS-level multi-process compare-and-swap.
        assert_unclaimed()
        os.replace(temp, target)
        note_page_artifact_edit(target)
    finally:
        try:
            if temp.exists():
                temp.unlink()
        except OSError:
            pass
