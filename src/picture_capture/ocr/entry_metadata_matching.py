"""Match optional OCR diagnostics to existing PDIC rows, never changing them."""
from __future__ import annotations

from itertools import chain
from math import isfinite


def optional_ocr_number(value) -> float | None:
    """A display-only OCR score is unknown if it cannot be represented finitely.

    Coordinates, source identity and manual publication keep their stricter
    owners. Do not repair or mutate the source OCR cache here.
    """
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if isfinite(number) else None


def match_entry_metadata(entries, metadata):
    """Yield the historical greedy, one-to-one matches using bounded neighbors.

    The original rule accepts |dx| <= 12 and |dy| + spelling penalty <= 18.
    Keep its input order for entries and original metadata index for ties.
    Missing coordinates historically default to the current entry; retain
    those rows as a separate fallback rather than assigning guessed positions.
    """
    buckets = {}
    fallback = []
    for i, item in enumerate(metadata):
        try:
            x = int(item["x"]) if "x" in item else None
            y = int(item["y"]) if "y" in item else None
        except (TypeError, ValueError, OverflowError):
            # Optional JSON may contain nonfinite or otherwise invalid numbers.
            # They cannot describe a position, and must not stop page loading.
            continue
        candidate = (i, x, y)
        if x is None or y is None:
            fallback.append(candidate)
        else:
            buckets.setdefault((x // 13, y // 19), []).append(candidate)

    used = set()
    for entry in entries:
        # Only cells intersecting the original acceptance rectangle can win.
        # Floor division retains correct cell ownership for negative values.
        nearby = (
            buckets.get((col, row), ())
            for col in range(int((entry.x - 12) // 13), int((entry.x + 12) // 13) + 1)
            for row in range(int((entry.y - 18) // 19), int((entry.y + 18) // 19) + 1)
        )
        best = None
        for i, x, y in chain(fallback, chain.from_iterable(nearby)):
            if i in used:
                continue
            if x is None:
                x = int(entry.x)
            if y is None:
                y = int(entry.y)
            if abs(x - entry.x) > 12:
                continue
            word = str(metadata[i].get("word", ""))
            penalty = 0 if not entry.word or not word or entry.word.casefold() == word.casefold() else 12
            distance = abs(y - entry.y) + penalty
            order = (distance, i)
            if distance <= 18 and (best is None or order < best):
                best = order
        if best is not None:
            i = best[1]
            used.add(i)
            yield entry, metadata[i]
