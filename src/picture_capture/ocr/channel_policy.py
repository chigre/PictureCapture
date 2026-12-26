from __future__ import annotations

"""Shared OCR engine-selection policy, independent of execution and storage.

The public OCR channel retains its historical OcrChannelPlan dataclass/pickle
identity. Its engine aliases, ordering and plan factory are passed on every
call, so monkeypatches on the public channel remain observable. This module
never initializes Paddle, Lens, Tk, or project storage.
"""

from typing import Any, Callable, Iterable, Mapping
from ..models import AppSettings


LENS_MODES = frozenset({"off", "diagnostic", "conflict", "full"})


def normalized_lens_mode(value: object) -> str:
    """An unknown modern mode must never opt into remote OCR."""
    mode = str(value or "off").strip().lower()
    return mode if mode in LENS_MODES else "off"


def explicit_engine_selection(settings: AppSettings) -> tuple[bool, bool, str]:
    """Modern configuration shared by text OCR and page drawing.

    Legacy text-only fallback belongs to resolve_plan, not this helper.
    """
    paddle = bool(getattr(settings, "paddle_use_paddleocr", True))
    tesseract = bool(
        getattr(settings, "paddle_compare_tesseract", False)
        or getattr(settings, "paddle_tesseract_rescue", False)
    )
    lens = (normalized_lens_mode(getattr(settings, "paddle_lens_mode", "off"))
            if bool(getattr(settings, "paddle_enable_lens", False)) else "off")
    return paddle, tesseract, lens


def resolve_plan(
    settings: AppSettings,
    *,
    normalized_engine_name: Any,
    engine_order: tuple[str, ...],
    plan_type: Any,
) -> Any:
    """Resolve enabled and voting engines from multi-engine/legacy settings."""
    enabled: list[str] = []
    paddle, tesseract, lens_mode = explicit_engine_selection(settings)
    if paddle:
        enabled.append("paddle")
    if tesseract:
        enabled.append("tesseract")
    if lens_mode != "off":
        enabled.append("lens")

    if not enabled:
        legacy = normalized_engine_name(getattr(settings, "ocr_engine", ""))
        raw_mode = str(getattr(settings, "paddle_lens_mode", "off") or "off").strip().lower()
        # An explicitly checked but corrupt modern Lens configuration must
        # not be turned back into a network call by a stale legacy selection.
        if (legacy == "lens" and bool(getattr(settings, "paddle_enable_lens", False))
                and raw_mode not in LENS_MODES):
            legacy = ""
        enabled.append(legacy or "tesseract")
        if enabled[0] == "lens":
            # A legacy Lens-only project has no separate mode setting. Treat it
            # as a normal participating OCR rather than a diagnostic observer.
            lens_mode = "full"

    enabled = [name for name in engine_order if name in set(enabled)]
    voting = [
        name for name in enabled
        if not (name == "lens" and lens_mode == "diagnostic")
    ]
    return plan_type(
        enabled_engines=tuple(enabled),
        voting_engines=tuple(voting),
        lens_mode=lens_mode,
    )

def normalized_engine_name(value: object, *, aliases: Mapping[str, str]) -> str:
    """Normalize an OCR engine while honoring the public alias table at call time."""
    return aliases.get(str(value or "").strip().lower(), "")


def plan_enabled(plan: Any, engine: str) -> bool:
    """Keep exact historical case folding and membership behavior."""
    return str(engine or "").strip().lower() in plan.enabled_engines


def plan_votes(plan: Any, engine: str) -> bool:
    return str(engine or "").strip().lower() in plan.voting_engines


def needs_conflict_lens(
    candidates: Iterable[Any], *, text_key: Callable[[str], str],
) -> bool:
    """Request Lens on insufficient successful votes or a normalized conflict.

    Retain the historical repeated key invocation for nonempty texts to avoid
    changing a patched callback's evaluation order during this relocation.
    """
    successful = [item for item in candidates if item.ok]
    if len(successful) < 2:
        return True
    keys = {
        text_key(item.text)
        for item in successful
        if text_key(item.text)
    }
    return len(keys) > 1

def page_tesseract_psms(*, vertical: bool, auto_psm: bool, fixed_psm: int) -> tuple[int, ...]:
    """Effective Tesseract PSMs for OCR drawing, not standalone text OCR."""
    if vertical:
        return (5,)
    if auto_psm:
        return (4, 6)
    return (max(3, int(fixed_psm)),)
