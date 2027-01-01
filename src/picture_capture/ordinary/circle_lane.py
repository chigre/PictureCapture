"""Disambiguate circular entry starts and large headings on mixed pages."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from ..models import AppSettings, Entry
from .circle_prefix import recover_circle_prefixes
from .visual import _runs

if TYPE_CHECKING:
    from ..design.page_design import DictionaryPageLayout


def stacked_text(
    ink: np.ndarray, box: tuple[int, int, int, int], origin: int, pitch: float,
) -> bool:
    """Reject an apparent display glyph made of aligned, separate text rows.

    Require an uninterrupted gap across the semantic column, including
    the leading glyph. Ignore the extra search margin from the next lane.
    A short wrapped line may fit entirely inside the candidate box.
    """
    x, top, right, bottom = box
    if (not -.35 * pitch <= x - origin <= 1.3 * pitch or right - x < 1.5 * pitch
            or not 1.65 * pitch <= bottom - top <= 3.5 * pitch):
        return False
    band = ink[top:bottom, max(0, min(x, origin)):]
    runs = _runs(band.any(axis=1))
    if not 2 <= len(runs) <= 3:
        return False
    if any(not .13 * pitch <= b - a <= .55 * pitch or not .9 * pitch <= b - t <= 1.5 * pitch
           for (t, a), (b, _) in zip(runs, runs[1:])):
        return False
    if x - origin > pitch:
        # A candidate inset by more than a character must begin inside
        # a short continuation followed by a full line, not a second lane.
        if len(runs) != 2 or band[:runs[0][1], right - origin:].any(axis=0).sum() >= pitch:
            return False
    long_rows = 0
    for start, stop in runs:
        row = band[start:stop]
        xs = np.flatnonzero(row.any(axis=0))
        # A final wrapped syllable may be narrower than the leading
        # display box. Demand both a real word span and a long upper line.
        short_tail = (len(runs) == 2 and start == runs[-1][0] and long_rows
                      and xs.size >= pitch and xs[0] < .2 * pitch and stop - start >= .8 * pitch
                      and band[:runs[0][1]].any(axis=0).sum() >= 10 * pitch)
        if (not .55 * pitch <= stop - start <= 1.2 * pitch or xs[0] > .4 * pitch
                or (xs.size < 1.2 * pitch and not short_tail) or row[:, :round(1.5 * pitch)].mean() > .65):
            return False
        if x - origin > .35 * pitch and row[:, :x - origin].any(axis=0).sum() < .45 * pitch:
            return False
        if row[:, right - min(x, origin):].any(axis=0).sum() >= 6 * pitch:
            long_rows += 1
    return long_rows >= len(runs) - 1


def preserve_circle_rows(
    before: list[Entry], kept: list[Entry], image: Image.Image,
    layout: DictionaryPageLayout, settings: AppSettings,
) -> list[Entry]:
    """Protect a confirmed prefix when connected text elsewhere joins two rows."""
    if len(before) == len(kept):
        return kept
    retained = {id(e) for e in kept}
    pitch = layout.ordinary_line_height
    removed = [e for e in before if id(e) not in retained and not e.ocr_oversized_cjk
               and e.ocr_source == "page_understanding:ordinary_layout_role"]
    if not removed:
        return kept
    circles = recover_circle_prefixes([], image, layout, settings)
    for entry in removed:
        if not any(c.x == entry.x and abs(c.y - entry.y) <= .28 * pitch for c in circles):
            continue
        if any(other.x == entry.x and abs(other.y - entry.y) <= .75 * pitch
               for other in before if other is not entry):
            continue
        retained.add(id(entry))
    return [e for e in before if id(e) in retained]
