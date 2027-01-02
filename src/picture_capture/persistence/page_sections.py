from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import os
import stat
import tempfile
import threading

from PIL import Image, ImageOps

from ..geometry.coordinate_space import SOURCE_COORDINATE_SPACE
from ..geometry.layout_transform import LayoutTransform
from .project_storage import (
    page_sections_path_for_image, page_sections_read_path_for_image,
    migrated_page_sections_path_for_image,
)


PAGE_SECTIONS_FORMAT = "picture-capture-page-sections-v2"
PAGE_SECTIONS_COORDINATE_SPACE = SOURCE_COORDINATE_SPACE

# Serialize same-process sidecar replacement *and* Section=0 removal.
# The unique staging file prevents different writers sharing a fixed .tmp.
_PAGE_SECTIONS_WRITE_LOCK = threading.Lock()


@dataclass(slots=True)
class SectionPublishRetry:
    """Preimage of the first publish, scoped to one pending UI draft."""

    path: Path | None = None
    expected: bytes | None = None
    last_intended: bytes | None = None
    expected_fallback: tuple[Path, bytes] | None = None

    def already_published(
        self, image_path: Path, path: Path, intended: bytes | None,
    ) -> bool:
        # Called under the writer lock. This detects intervening content,
        # but cannot exclude a different process writing after the read.
        try:
            actual = path.read_bytes()
        except FileNotFoundError:
            actual = None
        fallback = None
        if actual is None:
            migrated = migrated_page_sections_path_for_image(image_path)
            if migrated is not None:
                # A read error aborts before arming the retry or attempting
                # the publication. A later attempt can capture its preimage.
                fallback = (migrated, migrated.read_bytes())
        if self.path is None:
            self.path = path
            self.expected = actual
            self.expected_fallback = fallback
            self.last_intended = intended
            return False
        if path == self.path:
            if actual == intended and fallback is None:
                return True
            if fallback == self.expected_fallback and (
                actual == self.expected or actual == self.last_intended
            ):
                self.expected = actual
                self.last_intended = intended
                return False
            # A previous replace can have succeeded before reporting an
            # error, making the snapshot of the hidden fallback irrelevant.
            if actual is not None and actual == self.last_intended:
                self.expected = actual
                self.expected_fallback = None
                self.last_intended = intended
                return False
        raise SectionPublishConflict(
            "SECTION 文件已被其他写入更新；当前草稿已保留。请先备份磁盘上的新版，再处理冲突。"
        )


class SectionPublishConflict(RuntimeError):
    """Pending SECTION draft no longer matches the canonical preimage."""


@dataclass(frozen=True, slots=True)
class PageSection:
    """Runtime reading interval on temporary canonical V.

    Persisted SECTION geometry uses original-image X/Y boundary segments only.
    """

    top_v: int
    bottom_v: int


@dataclass(frozen=True, slots=True)
class ReadingLane:
    section_index: int
    column_index: int
    top_v: int
    bottom_v: int


def normalize_page_sections(
    sections: list[PageSection] | tuple[PageSection, ...] | None,
    top_v: int,
    bottom_v: int,
) -> list[PageSection]:
    top = int(top_v)
    bottom = max(top + 1, int(bottom_v))
    if not sections:
        return [PageSection(top, bottom)]

    normalized: list[PageSection] = []
    for section in sorted(sections, key=lambda item: (int(item.top_v), int(item.bottom_v))):
        start = max(top, min(bottom, int(section.top_v)))
        stop = max(top, min(bottom, int(section.bottom_v)))
        if stop <= start:
            continue
        if normalized and start < normalized[-1].bottom_v:
            start = normalized[-1].bottom_v
        if stop <= start:
            continue
        normalized.append(PageSection(start, stop))
    return normalized or [PageSection(top, bottom)]


def section_index_for_v(
    v: int,
    sections: list[PageSection] | tuple[PageSection, ...] | None,
    top_v: int,
    bottom_v: int,
) -> int:
    effective = normalize_page_sections(sections, top_v, bottom_v)
    value = int(v)
    for index, section in enumerate(effective):
        if section.top_v <= value < section.bottom_v:
            return index
    if value == effective[-1].bottom_v:
        return len(effective) - 1

    def distance(item: tuple[int, PageSection]) -> tuple[int, int]:
        index, section = item
        if value < section.top_v:
            return section.top_v - value, index
        return value - section.bottom_v, index

    return min(enumerate(effective), key=distance)[0]


def v_is_inside_sections(
    v: int,
    sections: list[PageSection] | tuple[PageSection, ...] | None,
    top_v: int,
    bottom_v: int,
) -> bool:
    if not sections:
        return int(top_v) <= int(v) < int(bottom_v)
    value = int(v)
    return any(int(section.top_v) <= value < int(section.bottom_v) for section in sections)


def build_reading_lanes(
    column_count: int,
    top_v: int,
    bottom_v: int,
    sections: list[PageSection] | tuple[PageSection, ...] | None = None,
) -> list[ReadingLane]:
    count = max(1, int(column_count))
    effective = normalize_page_sections(sections, top_v, bottom_v)
    return [
        ReadingLane(section_index, column_index, section.top_v, section.bottom_v)
        for section_index, section in enumerate(effective)
        for column_index in range(count)
    ]


def reading_lane_index(
    v: int,
    column_index: int,
    column_count: int,
    top_v: int,
    bottom_v: int,
    sections: list[PageSection] | tuple[PageSection, ...] | None = None,
) -> int:
    count = max(1, int(column_count))
    section_index = section_index_for_v(v, sections, top_v, bottom_v)
    column = max(0, min(count - 1, int(column_index)))
    return section_index * count + column


def _point(value: object) -> tuple[int, int] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    try:
        return int(value[0]), int(value[1])
    except (TypeError, ValueError, OverflowError):
        return None


def _segment_v(
    value: object,
    transform: LayoutTransform,
    source_size: tuple[int, int],
) -> int | None:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    start = _point(value[0])
    end = _point(value[1])
    if start is None or end is None:
        return None
    c0, c1 = transform.source_segment_to_canonical(start, end, source_size)
    if int(c0[1]) != int(c1[1]):
        return None
    return int(c0[1])


def read_page_sections(image_path: Path) -> list[PageSection]:
    image_path = Path(image_path)
    path = page_sections_read_path_for_image(image_path)
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return []
    return _parse_page_sections_payload(image_path, payload)


def parse_page_sections_bytes(
    image_path: Path, data: bytes | None, *, source_size: tuple[int, int],
) -> list[PageSection]:
    """Parse an observed SECTION snapshot; use its already decoded scan size."""
    if data is None:
        return []
    try:
        payload = json.loads(data.decode("utf-8"))
    except (OSError, ValueError, TypeError):
        return []
    return _parse_page_sections_payload(image_path, payload, fallback_size=source_size)


def _parse_page_sections_payload(image_path: Path, payload, *, fallback_size=None) -> list[PageSection]:
    if not isinstance(payload, dict):
        return []
    rows = payload.get("sections")
    if not isinstance(rows, list) or not rows:
        return []

    coordinate_space = str(payload.get("coordinate_space") or "")
    sections: list[PageSection] = []

    if coordinate_space != SOURCE_COORDINATE_SPACE:
        return []

    try:
        source_size = (
            int(payload.get("source_width") or 0),
            int(payload.get("source_height") or 0),
        )
        if source_size[0] <= 0 or source_size[1] <= 0:
            if fallback_size is not None:
                source_size = fallback_size
            else:
                with Image.open(image_path) as opened:
                    source_size = ImageOps.exif_transpose(opened).size
        transform = LayoutTransform(
            str(payload.get("layout_transform_internal") or "identity")
        )
    except Exception:
        return []
    for row in rows:
        if not isinstance(row, dict):
            continue
        top = _segment_v(row.get("top_source_segment_xyxy"), transform, source_size)
        bottom = _segment_v(row.get("bottom_source_segment_xyxy"), transform, source_size)
        if top is not None and bottom is not None and bottom > top:
            sections.append(PageSection(top, bottom))


    sections.sort(key=lambda item: (item.top_v, item.bottom_v))
    if any(current.top_v < previous.bottom_v for previous, current in zip(sections, sections[1:])):
        return []
    return sections


def _require_section_route(image_path: Path, path: Path) -> None:
    if page_sections_path_for_image(image_path) != path:
        raise SectionPublishConflict("SECTION 存储路径已变化；当前草稿已保留。")


def _verify_section_publication(image_path: Path, path: Path, intended: bytes | None) -> None:
    """Check the actual canonical outcome before clearing the caller's draft."""
    _require_section_route(image_path, path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        if intended is None and migrated_page_sections_path_for_image(image_path) is None:
            return
        raise RuntimeError("SECTION 保存未确认：目标文件缺失。") from None
    if intended is None or not stat.S_ISREG(info.st_mode) or path.read_bytes() != intended:
        raise RuntimeError("SECTION 保存未通过字节核验；请检查磁盘后重试。")


def write_page_sections(
    image_path: Path,
    sections: list[PageSection] | tuple[PageSection, ...],
    *,
    canonical_width: int | None = None,
    canonical_height: int | None = None,
    layout_transform: str = "identity",
    retry: SectionPublishRetry | None = None,
) -> Path:
    """Persist SECTION boundaries as original-image X/Y line segments."""
    image_path = Path(image_path)
    path = page_sections_path_for_image(image_path)
    rows = [
        PageSection(int(section.top_v), int(section.bottom_v))
        for section in sorted(sections, key=lambda item: (int(item.top_v), int(item.bottom_v)))
        if int(section.bottom_v) > int(section.top_v)
    ]
    if any(current.top_v < previous.bottom_v for previous, current in zip(rows, rows[1:])):
        raise ValueError("SECTION 区域不能互相重叠")
    if not rows:
        # Do not allow Section=0 unlink to race with a concurrent publisher.
        # Migrated projects still need an explicit empty canonical sidecar.
        with _PAGE_SECTIONS_WRITE_LOCK:
            _require_section_route(image_path, path)
            if migrated_page_sections_path_for_image(image_path) is None:
                if retry is None or not retry.already_published(image_path, path, None):
                    path.unlink(missing_ok=True)
                _verify_section_publication(image_path, path, None)
                return path

    # A migrated QT sidecar is read when the canonical file is absent. For
    # Section=0 we must write an explicit empty canonical record instead of
    # unlinking it, or the historical SECTION would reappear on the next load.
    transform = LayoutTransform(str(layout_transform or "identity"))
    try:
        with Image.open(image_path) as opened:
            source_size = ImageOps.exif_transpose(opened).size
    except Exception:
        cw = max(1, int(canonical_width or 1))
        ch = max(1, int(canonical_height or 1))
        source_size = (ch, cw) if transform.kind.startswith("rotate_") else (cw, ch)
    cw, _ch = transform.canonical_size(source_size)

    def source_segment(v: int) -> list[list[int]]:
        start, end = transform.canonical_segment_to_source(
            (0, int(v)), (max(0, cw - 1), int(v)), source_size,
        )
        return [[int(start[0]), int(start[1])], [int(end[0]), int(end[1])]]

    payload = {
        "format": PAGE_SECTIONS_FORMAT,
        "version": 2,
        "coordinate_space": SOURCE_COORDINATE_SPACE,
        "source_width": int(source_size[0]),
        "source_height": int(source_size[1]),
        "layout_transform_internal": transform.kind,
        "sections": [
            {
                "index": index + 1,
                "top_source_segment_xyxy": source_segment(section.top_v),
                "bottom_source_segment_xyxy": source_segment(section.bottom_v),
            }
            for index, section in enumerate(rows)
        ],
    }
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    published_bytes = serialized.replace("\n", os.linesep).encode("utf-8")
    with _PAGE_SECTIONS_WRITE_LOCK:
        _require_section_route(image_path, path)
        if retry is not None and retry.already_published(image_path, path, published_bytes):
            _verify_section_publication(image_path, path, published_bytes)
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        temp: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as stream:
                temp = Path(stream.name)
                stream.write(published_bytes)
                stream.flush()
                os.fsync(stream.fileno())
            if temp.read_bytes() != published_bytes:
                raise RuntimeError("SECTION 暂存文件未通过字节核验。")
            _require_section_route(image_path, path)
            os.replace(temp, path)
            if temp.exists() or temp.is_symlink():
                raise RuntimeError("SECTION 文件替换未确认；当前草稿已保留。")
            _verify_section_publication(image_path, path, published_bytes)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    return path
