"""Atomic single-line word image export with manifest and stale-file cleanup.

Algorithm owner invoked by the stable processing-core facade. Runtime helpers,
models and transaction writers come from the current caller each invocation.
"""
from __future__ import annotations
from contextlib import closing
from pathlib import Path
from typing import Any, TYPE_CHECKING
from .output_ownership import stale_page_crops
from .single_line_merge_settings import SingleLinePageMerge, _stage_merged_rows, _trim_white_border
if TYPE_CHECKING:
    from PIL.Image import Image as ImageType
    from ..models import AppSettings, Entry
    from ..processing_core import CropRecord
    from ..persistence.page_sections import PageSection


def split_single_lines_impl(
    image_path: Path, entries: list[Entry], settings: AppSettings, output_dir: Path,
    *, profile_page_index: int = 0, page_sections: list[PageSection] | None = None,
    write_manifest: bool = True,
    deps: dict[str, Any], merge: SingleLinePageMerge | None = None,
) -> list[CropRecord]:
    if merge is not None and write_manifest:
        raise ValueError("Direct Postproduction merge must not write a row manifest")
    from PIL import Image as PillowImage
    Image = deps["Image"]
    normalize_page_rgb = deps["normalize_page_rgb"]
    _page_geometry_context = deps["_page_geometry_context"]
    read_page_sections = deps["read_page_sections"]
    sort_entries_reading_order = deps["sort_entries_reading_order"]
    _stage_crop = deps["_stage_crop"]
    line_box = deps["line_box"]
    CropRecord = deps["CropRecord"]
    _stage_text_file = deps["_stage_text_file"]
    _publish_file_transaction = deps["_publish_file_transaction"]
    # All decoded buffers belong to this export; only CropRecords leave it.
    # In particular Pillow's context manager closes the file, not the
    # decoded pixel allocation. Exception frames may outlive a worker.
    image = source = analysis_source = masked = None
    trimmed_rows: list[ImageType] = []
    def release_page_buffers():
        nonlocal image, source, analysis_source, masked
        for owned in {id(im): im for im in (image, source, analysis_source, masked)
                      if isinstance(im, PillowImage.Image)}.values():
            owned.close()
        image = source = analysis_source = masked = None

    try:
        with Image.open(image_path) as opened:
            try:
                image = normalize_page_rgb(opened)
            finally:
                if opened is not image and isinstance(opened, PillowImage.Image):
                    opened.close()
        source, effective, analysis_source, geometry = _page_geometry_context(
            image, settings, profile_page_index,
        )
        if (analysis_source is not source and analysis_source is not image
                and isinstance(analysis_source, PillowImage.Image)):
            analysis_source.close()
            analysis_source = None
        from ..refinement.analysis import whiten_illustrations_for_export as whiten
        masked = whiten(source, effective, profile_page_index, source_image_path=image_path)
        if masked is not source and source is not image and isinstance(source, PillowImage.Image):
            source.close()
            source = None
        source = masked
        if page_sections is None:
            page_sections = read_page_sections(image_path)
        records: list[CropRecord] = []
        manifest: list[str] = []
        replacements: list[tuple[Path, Path]] = []
        staged: list[Path] = []
        try:
            for index, entry in enumerate(sort_entries_reading_order(entries, geometry, page_sections)):
                filename = f"{image_path.stem}_SW_{index:03d}.png"
                target = output_dir / filename
                candidate = line_box(entry, geometry, source, effective)
                if merge is None:
                    box, temp = _stage_crop(source, target, candidate)
                    staged.append(temp)
                    replacements.append((temp, target))
                else:
                    box = deps["clamp_box"](candidate, source)
                    with closing(source.crop(box)) as row:
                        trimmed = _trim_white_border(row)
                    if trimmed is not None:
                        trimmed_rows.append(trimmed)
                records.append(CropRecord(image_path.name, index, entry.word, filename, box))
                manifest.append(filename)
            if trimmed_rows:
                # Match the disk workflow's resource lifetime: the full-page
                # buffers must not overlap allocation of the merged canvas.
                release_page_buffers()
                merged_target = output_dir / f"{image_path.stem}_SW_PAGE.png"
                merged_temp = _stage_merged_rows(trimmed_rows, merged_target)
                staged.append(merged_temp)
                replacements.append((merged_temp, merged_target))
            manifest_target = output_dir / f"{image_path.stem}.PSWords"
            if write_manifest:
                manifest_temp = _stage_text_file(
                    manifest_target, "\n".join(manifest) + ("\n" if manifest else ""),
                )
                staged.append(manifest_temp)
                replacements.append((manifest_temp, manifest_target))
            def stale():
                paths = stale_page_crops(output_dir, image_path.stem, "_SW_")
                if not write_manifest and (manifest_target.exists() or manifest_target.is_symlink()):
                    paths.append(manifest_target)
                return paths

            _publish_file_transaction(
                replacements, stale_paths=stale, project_root=image_path.parent,
                page_stem=image_path.stem, cleanup_directory=output_dir,
            )
        except BaseException:
            for temp in staged:
                temp.unlink(missing_ok=True)
            raise
        if merge is not None:
            merge.has_output = bool(trimmed_rows)
        return records
    finally:
        for row in trimmed_rows:
            row.close()
        release_page_buffers()
