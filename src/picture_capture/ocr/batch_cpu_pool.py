"""Opt-in, bounded Tesseract page workers for the existing-PDIC batch.

Keep the default serial path, native Paddle/GPU models, and custom callbacks
unchanged. The existing Tk batch coordinator owns page claims and completion;
each worker owns one distinct page's established transactional publisher.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path

from ..runtime.resource_budget import effective_cpu_count, configure_cpu_worker_threads


def _canonical_providers():
    # Imports occur only for an opted-in CPU batch or inside its spawned worker.
    from PIL import Image
    from ..io.formats import pdic_path, read_pdic, write_pdic
    from ..persistence.page_sections import read_page_sections
    from ..persistence.project_storage import qt_root
    from ..preprocess.analysis_image import normalize_page_rgb
    from ..profile.semantics import effective_page_settings, page_template_analysis_image
    from ..processing import derive_geometry, sort_entries_reading_order, ocr_entries, export_ocred
    from .batch_existing_entries import process_existing_pdic_page

    return {
        "Image": Image, "pdic_path": pdic_path, "read_pdic": read_pdic,
        "write_pdic": write_pdic, "read_page_sections": read_page_sections,
        "qt_root": qt_root, "normalize_page_rgb": normalize_page_rgb,
        "effective_page_settings": effective_page_settings,
        "page_template_analysis_image": page_template_analysis_image,
        "derive_geometry": derive_geometry,
        "sort_entries_reading_order": sort_entries_reading_order,
        "ocr_entries": ocr_entries, "export_ocred": export_ocred,
        "process_existing_pdic_page": process_existing_pdic_page,
    }


def plan_cpu_batch(images, indices, root, settings, providers, *, flag=None, cpus=None):
    """Return distinct, immutable output routes, or None for the serial path."""
    if flag is None:
        flag = os.environ.get("PICTURE_CAPTURE_BATCH_OCR_CPU_POOL", "")
    if flag not in {"1", "auto"} or str(getattr(settings, "ocr_engine", "")) != "tesseract":
        return None
    if len(indices) < 2 or (cpus if cpus is not None else effective_cpu_count()) < 2:
        return None
    if (any(type(index) is not int or not 0 <= index < len(images) for index in indices)
            or len(set(indices)) != len(indices)):
        return None
    canonical = _canonical_providers()
    if any(providers.get(name) is not fn for name, fn in canonical.items()):
        return None
    # Case-fold even on Linux: project sidecars can be moved to Windows.
    # Check the entire project, including manually editable unselected pages.
    stems = [page.stem.casefold() for page in images]
    if len(set(stems)) != len(stems):
        return None
    try:
        root = Path(root).resolve(strict=True)
        routes = {}
        seen = set()
        for index in indices:
            page = Path(images[index])
            pdic = Path(canonical["pdic_path"](page))
            ocred = Path(canonical["qt_root"](root)) / f"{page.stem}.OCRed"
            # Do not parallelize through source or sidecar symlinks.
            if any(p.is_symlink() for p in (page, pdic, ocred)):
                return None
            if any(not stat.S_ISREG(p.stat().st_mode) for p in (page, pdic)):
                return None
            try:
                if not stat.S_ISREG(ocred.lstat().st_mode):
                    return None
            except FileNotFoundError:
                pass
            resolved = (page.resolve(strict=True), pdic.resolve(strict=True),
                        ocred.resolve(strict=False))
            if resolved[0].parent != root or any(not p.is_relative_to(root) for p in resolved):
                return None
            for target in resolved:
                key = str(target).casefold()
                if key in seen:
                    return None
                seen.add(key)
            routes[index] = resolved
        return routes
    except (OSError, RuntimeError, ValueError):
        return None


def cpu_batch_ocr_page_job(routes, index, root, settings, rules, pages_info):
    """Spawn-importable job: one page, one writer, no Tk objects or GPU models."""
    if str(settings.ocr_engine) != "tesseract":
        raise RuntimeError("CPU batch OCR requires Tesseract")
    # Child-local limit; do not modify the Tk process or any GPU settings.
    configure_cpu_worker_threads(1)
    providers = _canonical_providers()
    page, expected_pdic, expected_ocred = routes

    def check_routes():
        pdic = Path(providers["pdic_path"](page))
        ocred = Path(providers["qt_root"](root)) / f"{page.stem}.OCRed"
        if (page.is_symlink() or pdic.is_symlink() or ocred.is_symlink()
                or pdic.resolve(strict=False) != expected_pdic
                or ocred.resolve(strict=False) != expected_ocred):
            raise RuntimeError("批量 OCR 页面输出路径已变化；拒绝并行发布")

    check_routes()
    # Bind writes to the confirmed page, with a route check at the existing
    # transactional publication boundaries. Other safety checks stay inside
    # the original page owner, including source/PDIC/OCRed/SECTION witnesses.
    def guarded_writer(name, expected):
        original = providers[name]
        def write(path, *args, **kwargs):
            check_routes()
            if Path(path).resolve(strict=False) != expected:
                raise RuntimeError("批量 OCR 页面输出路径与确认范围不一致")
            return original(path, *args, **kwargs)
        return write

    deps = dict(providers)
    deps["pdic_path"] = lambda _: expected_pdic
    deps["qt_root"] = lambda _: expected_ocred.parent
    deps["write_pdic"] = guarded_writer("write_pdic", expected_pdic)
    deps["export_ocred"] = guarded_writer("export_ocred", expected_ocred)
    return providers["process_existing_pdic_page"](
        page, index, root, settings, rules, pages_info, deps=deps,
    )
