"""Profile-to-source-pixel geometry runtime resolver.

Historical processing_core entrypoints supply the live callbacks and preserve
serializable model identity, pixel coordinates and output file contracts.
"""
from __future__ import annotations
from typing import Any, TYPE_CHECKING
if TYPE_CHECKING:
    from PIL import Image
    from ..models import AppSettings
    from ..processing_core import Geometry


def page_geometry_context(
    image: Image.Image,
    settings: AppSettings,
    profile_page_index: int = 0,
    *, deps: dict[str, Any], private_normalized_source: bool = False,
) -> tuple[Image.Image, AppSettings, Image.Image, Geometry]:
    """Resolve one page through the single Profile -> geometry boundary.

    Persisted project geometry remains in reference-page canonical pixels.
    Physical Profile percentages are resolved against this source page, and
    page-edge exclusions are applied only to a disposable analysis copy.
    Every downstream consumer can therefore share the same runtime geometry
    while crops/PDIC/PPP continue to use untouched source pixels.
    """
    normalize_page_rgb = deps["normalize_page_rgb"]
    effective_page_settings = deps["effective_page_settings"]
    page_template_analysis_image = deps["page_template_analysis_image"]
    derive_geometry = deps["derive_geometry"]
    # The public/default geometry boundary still owns detached copies.
    # Only a file-owned crop worker with unchanged native callbacks may
    # explicitly lend its normalized source for this synchronous operation.
    borrowed = False
    if private_normalized_source:
        from ..preprocess.page_pixels import is_plain_normalized_rgb
        borrowed = is_plain_normalized_rgb(image, normalize_page_rgb)
    source = image if borrowed else normalize_page_rgb(image)
    analysis_source = source
    try:
        effective = effective_page_settings(settings, source.size, profile_page_index)
        if borrowed:
            from ..profile.semantics import geometry_analysis_image
            analysis_source = geometry_analysis_image(
                source, effective, profile_page_index,
                prepare=page_template_analysis_image, allow_borrow=True,
            )
        else:
            analysis_source = page_template_analysis_image(
                source, effective, profile_page_index,
            )
        geometry = derive_geometry(analysis_source, effective)
        return source, effective, analysis_source, geometry
    except BaseException:
        # Ownership is transferred only by a successful return. A failed
        # geometry build can retain traceback frames and large pixel buffers.
        if analysis_source is not source and analysis_source is not image:
            close = getattr(analysis_source, "close", None)
            if callable(close):
                close()
        if source is not image:
            close = getattr(source, "close", None)
            if callable(close):
                close()
        raise
