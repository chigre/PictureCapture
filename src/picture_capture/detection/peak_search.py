"""Exact row-major maxima with local invalidation of score blocks."""
from __future__ import annotations

import numpy as np

BLOCK_ROWS = 64


def suppressed_peaks(scores, *, dx, dy, threshold, limit):
    """Yield up to limit peaks, mutating only each accepted suppression box.

    The first maximum in row-major order wins ties, as with np.argmax.
    Blocks outside the suppression rectangle retain their exact maximum.
    Callers may request one extra peak to detect ambiguity without truncation.
    """
    if not scores.size or limit <= 0:
        return
    rows, cols = scores.shape
    # Small score maps need no index; avoid overhead on short bands.
    if rows <= BLOCK_ROWS * 2:
        for _ in range(limit):
            y, x = divmod(int(np.argmax(scores)), cols)
            score = float(scores[y, x])
            if score < threshold:
                return
            yield score, x, y
            scores[max(0, y-dy):y+dy+1, max(0, x-dx):x+dx+1] = -1.
        return
    blocks = (rows + BLOCK_ROWS - 1) // BLOCK_ROWS
    maxima = np.empty(blocks, dtype=scores.dtype)
    offsets = np.empty(blocks, dtype=np.intp)

    def refresh(block):
        start = block * BLOCK_ROWS
        tile = scores[start:start+BLOCK_ROWS]
        offset = int(np.argmax(tile))
        y, x = divmod(offset, cols)
        offsets[block] = offset
        maxima[block] = tile[y, x]

    for block in range(blocks):
        refresh(block)
    for _ in range(limit):
        block = int(np.argmax(maxima))
        local_y, x = divmod(int(offsets[block]), cols)
        y = local_y + block * BLOCK_ROWS
        score = float(maxima[block])
        if score < threshold:
            return
        yield score, x, y
        top, bottom = max(0, y-dy), min(rows, y+dy+1)
        scores[top:bottom, max(0, x-dx):x+dx+1] = -1.
        for changed in range(top // BLOCK_ROWS, (bottom-1) // BLOCK_ROWS + 1):
            refresh(changed)
