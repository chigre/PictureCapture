from __future__ import annotations

"""PNG-only output formatting; never changes source-space crop coordinates."""

import json
import os
from contextlib import closing
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from uuid import uuid4
from typing import Callable

from PIL import Image, ImageChops

from ..persistence.project_storage import qt_root


ENTRY_WIDTH_MODE_KEY = "entry_width_mode"
ENTRY_FIXED_WIDTH_KEY = "entry_fixed_width"
ILLUSTRATION_PAD_WIDTH_KEY = "illustration_pad_to_entry_width"
ENTRY_TRANSPARENT_KEY = "entry_transparent_background"
ILLUSTRATION_TRANSPARENT_KEY = "illustration_transparent_background"


def prepare_crop_background(crop: Image.Image, *, transparent: bool) -> Image.Image:
    """Optionally remove *exactly* pure-white pixels, respecting existing alpha.

    When disabled, polygon-mask transparency is composited onto solid white.
    In particular, this must not turn near-white scans into transparent pixels.
    """
    # RGB without a transparency key is already opaque. Return an independent
    # copy, retaining the previous white-composite result's metadata policy.
    if not transparent and crop.mode == "RGB" and "transparency" not in crop.info:
        result = crop.copy()
        result.info.clear()
        return result
    rgba = crop.convert("RGBA")
    if not transparent:
        # For an opaque white destination, RGB paste with the RGBA alpha
        # mask has the same per-channel rounding as alpha_composite.
        # Avoid a full RGBA background plus its final RGB conversion.
        try:
            background = Image.new("RGB", rgba.size, "white")
            try:
                background.paste(rgba, (0, 0), rgba)
            except BaseException:
                background.close()
                raise
            return background
        finally:
            rgba.close()

    # A pixel is pure white exactly when its minimum RGB channel is 255.
    # One lookup replaces three threshold passes, two mask products and an invert.
    try:
        with closing(rgba.getchannel("R")) as red, closing(rgba.getchannel("G")) as green:
            rgb_min = ImageChops.darker(red, green)
        with closing(rgb_min), closing(rgba.getchannel("B")) as blue:
            darkest = ImageChops.darker(rgb_min, blue)
        with closing(darkest):
            nonwhite = darkest.point([255] * 255 + [0])
        with closing(nonwhite), closing(rgba.getchannel("A")) as old_alpha:
            alpha = ImageChops.multiply(old_alpha, nonwhite)
        with closing(alpha):
            rgba.putalpha(alpha)
        return rgba
    except BaseException:
        rgba.close()
        raise


def _verified_natural_width(source: Image.Image, declared: int | None) -> int:
    """Trust a narrower width only when every discarded pixel is padding."""
    if type(declared) is not int or not 0 < declared < source.width:
        return source.width
    tail = source.crop((declared, 0, source.width, source.height))
    try:
        if tail.mode == "RGB" and "transparency" not in tail.info:
            # An opaque RGB tail needs only the three channel extrema.
            return declared if all(low == high == 255 for low, high in tail.getextrema()) else source.width
        rgba = tail if tail.mode == "RGBA" else tail.convert("RGBA")
        try:
            with rgba.getchannel("A") as alpha:
                alpha_min, alpha_max = alpha.getextrema()
                # An entirely invisible tail is padding regardless of RGB.
                # If no pixel is invisible, only exact white is padding.
                if alpha_max == 0:
                    return declared
                if alpha_min > 0:
                    return declared if all(low == high == 255 for low, high in rgba.getextrema()[:3]) else source.width
                # Mixed alpha still requires the original pixel-wise proof.
                with rgba.convert("RGB") as rgb:
                    with alpha.point(lambda value: 255 if value == 0 else 0) as invisible:
                        rgb.paste("white", mask=invisible)
                        if all(low == high == 255 for low, high in rgb.getextrema()):
                            return declared
        finally:
            if rgba is not tail:
                rgba.close()
    finally:
        tail.close()
    return source.width


def _pad_png(
    path: Path, target_width: int, *, transparent: bool,
    original_width: int | None = None,
) -> tuple[bool, int]:
    """Normalize width/alpha and return (changed, actual output width)."""
    target_width = int(target_width)
    expected_mode = "RGBA" if transparent else "RGB"
    # Image.__exit__ closes its file stream but not necessarily its
    # decoded ImagingCore. Release the full decoder before encoding a new PNG.
    with closing(Image.open(path)) as source:
        # Natural width can never exceed source.width. If the requested
        # width and mode already match, no pixel decode or padding proof is
        # needed because this branch cannot discard or rewrite any pixels.
        mode_matches = (source.mode == expected_mode
                        and not (expected_mode == "RGB" and "transparency" in source.info))
        if source.width == target_width and mode_matches:
            return False, source.width
        if mode_matches and not transparent and target_width >= source.width:
            # Opaque RGB expansion preserves every pixel. A verified white
            # tail would be replaced by identical white canvas pixels anyway.
            # Do not allocate/scan the tail or crop the retained prefix.
            original_width = source.width
        else:
            original_width = _verified_natural_width(source, original_width)
        desired_width = max(original_width, target_width)
        if source.width == desired_width and mode_matches:
            return False, source.width
        # A recorded natural width allows a previously padded file to shrink
        # safely when the desired width decreases. Never crop genuine pixels.
        fill = (0, 0, 0, 0) if transparent else "white"
        if not transparent and source.mode == "RGB" and "transparency" not in source.info:
            # Opaque RGB already has the requested pixel format. Paste it
            # into the fresh canvas without intermediate full-size copies.
            canvas = Image.new(expected_mode, (desired_width, source.height), fill)
            try:
                if original_width == source.width:
                    canvas.paste(source, (0, 0))
                else:
                    with closing(source.crop((0, 0, original_width, source.height))) as source_crop:
                        canvas.paste(source_crop, (0, 0))
            except BaseException:
                canvas.close()
                raise
        else:
            with closing(source.crop((0, 0, original_width, source.height))) as source_crop:
                with closing(prepare_crop_background(source_crop, transparent=transparent)) as original:
                    canvas = Image.new(expected_mode, (desired_width, source.height), fill)
                    try:
                        canvas.paste(original, (0, 0))
                    except BaseException:
                        canvas.close()
                        raise
    temp = path.with_name(f".{path.stem}.{uuid4().hex}.tmp.png")
    try:
        canvas.save(temp, format="PNG")
        os.replace(temp, path)
    except BaseException:
        # Preserve the primary write error if private staging cleanup fails.
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    finally:
        canvas.close()
    # Preserve the existing post-publication header read for changed files.
    with Image.open(path) as published:
        return True, published.width


def _natural_entry_widths(root: Path) -> dict[str, int]:
    """Read the original-width manifests committed with each whole-entry export."""
    saved: dict[str, int] = {}

    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate natural-width key")
            result[key] = value
        return result

    for manifest in sorted((root / "PWW").glob("*.PWWWidths.json")):
        if manifest.is_symlink():
            continue
        owner = manifest.name.removesuffix(".PWWWidths.json")
        try:
            payload = json.loads(manifest.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
            if isinstance(payload, dict):
                for name, width in payload.items():
                    if (name.endswith(".png") and name.rpartition("_WW_")[0] == owner
                            and Path(name).name == name and type(width) is int and width > 0):
                        saved[name] = width
        except (OSError, ValueError, TypeError, OverflowError):
            # Older projects have no manifests; fall back to PNG widths.
            continue
    return saved


def _run_png_jobs(jobs, work, consume, check_cancel, max_workers: int) -> None:
    """Bound read/encode work; drain started jobs before failure or cancellation."""
    workers = min(2, max(1, int(max_workers)), len(jobs))
    if workers <= 1:
        for job in jobs:
            check_cancel()
            consume(work(job))
        return

    pending_jobs = iter(jobs)
    active = set()
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="png-width") as executor:
        while True:
            check_cancel()
            while len(active) < workers:
                check_cancel()
                job = next(pending_jobs, None)
                if job is None:
                    break
                active.add(executor.submit(work, job))
            if not active:
                break
            completed, _ = wait(active, timeout=0.1, return_when=FIRST_COMPLETED)
            # Do not replenish until the coordinator has consumed every
            # finished result. Executor exit drains already-started work.
            for future in completed:
                active.remove(future)
                consume(future.result())


def normalize_project_crop_widths(
    project_root: Path, config: dict, *,
    progress: Callable[[int, int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    max_workers: int = 1,
) -> dict[str, int]:
    """Normalize PNG sizes and alpha after page publication.

    The natural-width sidecar is authoritative for exports created by current
    versions. Old projects without sidecars fall back conservatively to the
    PNG header, without discarding any potentially real pixels.
    """
    mode = str(config.get(ENTRY_WIDTH_MODE_KEY, "auto"))
    if mode not in {"off", "auto", "fixed"}:
        raise ValueError(f"Invalid entry width mode: {mode}")
    stats = {"target_width": 0, "entries_padded": 0, "illustrations_padded": 0, "oversize": 0}
    if mode == "off":
        return stats
    def check_cancel():
        if cancelled is not None and cancelled():
            raise InterruptedError("切图宽度标准化已取消")

    check_cancel()
    root = qt_root(Path(project_root))
    entries = sorted((root / "PWW").glob("*_WW_*.png"))
    check_cancel()
    original_widths = _natural_entry_widths(root)
    check_cancel()

    if mode == "fixed":
        target = int(config.get(ENTRY_FIXED_WIDTH_KEY, 0))
        if target < 1:
            raise ValueError("手动指定的词条宽度必须大于 0")
    else:
        target = 0
        def probe(path):
            if path.is_symlink():
                raise ValueError(f"切图输出路径为符号链接：{path}")
            with closing(Image.open(path)) as item:
                # Natural width is at most the physical width. If even this
                # upper bound cannot increase our established maximum, pixel
                # validation cannot affect the auto-width result. A worker
                # seeing an older (smaller) maximum only does extra work.
                if item.width <= target:
                    return item.width
                return _verified_natural_width(item, original_widths.get(path.name))

        def consume_width(width):
            nonlocal target
            target = max(target, width)

        # With manifests, the read-only phase may decode whole PNGs to
        # prove that discarded pixels are padding. Use the same bounded
        # scheduler as publication. Header-only legacy scans stay serial.
        probe_workers = max_workers if any(path.name in original_widths for path in entries) else 1
        _run_png_jobs(entries, probe, consume_width, check_cancel, probe_workers)
        if not target:
            return stats
    stats["target_width"] = target
    pictures = sorted([
        *(root / "PIC").glob("*_PIC_*.png"),
        *(root / "PIC").glob("*_WW_*.png"),
    ]) if bool(config.get(ILLUSTRATION_PAD_WIDTH_KEY, True)) else []
    # A filename may match both PIC glob patterns. Never dispatch a path
    # twice, even if two patterns or aliases refer to the same destination.
    pictures = sorted(set(pictures))
    jobs = []
    destinations = set()
    for group, paths, transparency in (
        ("entries_padded", entries, bool(config.get(ENTRY_TRANSPARENT_KEY, False))),
        ("illustrations_padded", pictures, bool(config.get(ILLUSTRATION_TRANSPARENT_KEY, False))),
    ):
        for path in paths:
            check_cancel()
            destination = path.resolve()
            if path.is_symlink() or destination in destinations:
                raise ValueError(f"切图输出路径重复或为符号链接：{path}")
            destinations.add(destination)
            source_width = original_widths.get(path.name) if group == "entries_padded" else None
            jobs.append((group, path, transparency, source_width))

    total = len(jobs)
    processed = 0

    def normalize(job):
        group, path, transparency, source_width = job
        padded, width = _pad_png(path, target, transparent=transparency, original_width=source_width)
        return group, padded, width > target

    def consume(result):
        nonlocal processed
        group, padded, oversize = result
        stats[group] += int(padded)
        stats["oversize"] += int(oversize)
        processed += 1
        if progress is not None:
            progress(processed, total)

    _run_png_jobs(jobs, normalize, consume, check_cancel, max_workers)
    return stats
