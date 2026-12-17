from __future__ import annotations

"""Per-page merge behavior for main-window single-line crop export.

Persistence/output helpers remain here because workers consume them directly.
Settings Center presentation and integrated crop-payload ownership are static in
``ui.settings.crop``; the historical installer is retained only as a no-op
compatibility entry point.
"""

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import json
import os
import re
import tempfile
from typing import Any

from PIL import Image

from .output_ownership import stale_page_crops
from .publish import _PublishCrops, _publish_temp_path, crop_publication_scope
from .settings import SINGLE_LINE_MERGE_KEY
from ..persistence.project_storage import crop_settings_path

CROP_SETTINGS_FILENAME = "_CropSettings.json"
MERGE_KEY = SINGLE_LINE_MERGE_KEY
MERGE_LABEL = "单行切图按页合并"
# Scanned/JPEG paper that is visually white often contains tiny 251–254 level
# compression variations. Treat those as white background while preserving
# ordinary gray/black printed strokes.
WHITE_TRIM_THRESHOLD = 250
MERGE_HELP = (
    "开启后，主界面【单行切图】仍按校对界面的同一裁切规则逐行取图。"
    "合并前会先对每个小切片进行四周白边裁切，完全空白的切片直接丢弃；"
    "剩余有效切片再按阅读顺序纵向合成为一张 PNG，每页只保留一张合并图。"
    "关闭时保持一行一张小图。此选项不改变校对窗口内部的逐行显示。"
)


def _settings_path(project_root: Path) -> Path:
    return crop_settings_path(Path(project_root), CROP_SETTINGS_FILENAME)


def load_merge_by_page(project_root: Path) -> bool:
    path = _settings_path(project_root)
    if not path.exists():
        return False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return False
    if not isinstance(payload, dict):
        return False
    return bool(payload.get(MERGE_KEY, False))


def save_merge_by_page(project_root: Path, enabled: bool) -> Path:
    """Update only the merge flag while preserving every existing crop option."""
    path = _settings_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                payload = dict(loaded)
        except (OSError, ValueError, TypeError):
            payload = {}
    payload[MERGE_KEY] = bool(enabled)

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except Exception:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise
    return path


@dataclass(slots=True)
class SingleLinePageMerge:
    """One worker's publication result, independent of later directory changes."""

    has_output: bool = False


def _trim_white_border(
    image: Image.Image,
    *,
    threshold: int = WHITE_TRIM_THRESHOLD,
) -> Image.Image | None:
    """Return content-tight RGB crop, or ``None`` for an all-white slice.

    The threshold intentionally treats only near-white paper as background.
    Geometry is already fixed by the caller; this compacts one detached crop
    irrespective of whether it came from memory or a legacy row PNG.
    """
    rgb = image.convert("RGB")
    transfer = False
    try:
        with closing(rgb.convert("L")) as gray:
            with closing(gray.point(lambda value: 255 if int(value) < int(threshold) else 0)) as mask:
                bbox = mask.getbbox()
        if bbox is None:
            return None
        if bbox == (0, 0, rgb.width, rgb.height):
            transfer = True
            return rgb
        return rgb.crop(bbox)
    finally:
        if not transfer:
            rgb.close()


def _merge_row_paths(folder: Path, stem: str, records: list[Any]) -> list[Path]:
    source_pattern = re.compile(re.escape(stem) + r"_SW_[0-9]{3,}\.png")
    names = [str(record.filename) for record in records]
    if len(set(names)) != len(names) or any(not source_pattern.fullmatch(name) for name in names):
        raise ValueError("单行切图的记录不属于当前页面，或包含重复切片")
    expected = [folder / name for name in names]
    visible = {path for path in stale_page_crops(folder, stem, "_SW_")
               if source_pattern.fullmatch(path.name)}
    if not visible:
        return []
    if visible != set(expected) or any(path.is_symlink() or not path.is_file() for path in expected):
        raise OSError("当前页面的单行切图已变化或不完整，请重新切图后再合并")
    return expected


def merge_page_line_images(
    image_path: Path,
    records: list[Any],
    output_dir: Path,
    *,
    write_manifest: bool = True,
) -> Path | None:
    """Trim and stack one page's generated line crops into one lossless PNG.

    ``records`` come directly from the mature ``split_single_lines`` path, so
    crop geometry is never recalculated here. Each generated line image first
    loses its near-white outer border; fully white slices are discarded. The
    remaining content-tight slices are then composed in record/read order.
    """
    if not records:
        return None

    output_dir = Path(output_dir)
    image_path = Path(image_path)
    page_stem = image_path.stem
    with crop_publication_scope(image_path.parent, page_stem, {output_dir}) as publish:
        existing = _merge_row_paths(output_dir, page_stem, records)
        if not existing:
            return None
        return _merge_and_publish_rows(output_dir, page_stem, existing, write_manifest, publish)


def _stage_merged_rows(images: list[Image.Image], target: Path) -> Path:
    """Stage the exact RGB PNG shared by disk-based and direct page merge."""
    width = max(image.width for image in images)
    height = sum(image.height for image in images)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = _publish_temp_path(target)
    try:
        with closing(Image.new("RGB", (width, height), "white")) as merged:
            y = 0
            for image in images:
                merged.paste(image, (0, y))
                y += image.height
            merged.save(temp, format="PNG")
        return temp
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def _merge_and_publish_rows(
    output_dir: Path, page_stem: str, existing: list[Path],
    write_manifest: bool, publish: _PublishCrops,
) -> Path | None:
    merged_name = f"{page_stem}_SW_PAGE.png"
    merged_path = output_dir / merged_name
    manifest_path = output_dir / f"{page_stem}.PSWords"
    images: list[Image.Image] = []
    staged: list[tuple[Path, Path]] = []
    try:
        for path in existing:
            with Image.open(path) as opened:
                trimmed = _trim_white_border(opened)
            if trimmed is not None:
                images.append(trimmed)

        # A page with only white slices needs no merged image. The empty
        # legacy manifest and deletion-only case use the same transaction.
        if images:
            merged_temp = _stage_merged_rows(images, merged_path)
            staged.append((merged_temp, merged_path))
        if write_manifest:
            manifest_temp = _publish_temp_path(manifest_path)
            staged.append((manifest_temp, manifest_path))
            manifest_temp.write_text(merged_name + "\n" if images else "", encoding="utf-8")

        publish(staged, [*existing, merged_path, manifest_path])
        return merged_path if images else None
    finally:
        for image in images:
            image.close()
        for temp, _target in staged:
            temp.unlink(missing_ok=True)


def install_single_line_merge_settings_ui(app_module: Any) -> None:
    """Compatibility no-op; Settings crop ownership is static."""
    _ = app_module


__all__ = [
    "MERGE_KEY",
    "MERGE_LABEL",
    "WHITE_TRIM_THRESHOLD",
    "_trim_white_border",
    "load_merge_by_page",
    "merge_page_line_images",
    "save_merge_by_page",
    "install_single_line_merge_settings_ui",
]
