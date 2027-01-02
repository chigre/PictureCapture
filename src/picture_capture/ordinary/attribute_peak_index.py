"""Order-preserving spatial indexes for ordinary visual attribute peaks."""
from collections import defaultdict


def suppress_nearby_peaks(peaks, tolerance=15):
    """Keep exactly the historical descending-score rectangular NMS order."""
    cell = tolerance + 1
    buckets = defaultdict(list)
    kept = []
    for score, x, y in sorted(peaks, reverse=True):
        cx, cy = x // cell, y // cell
        if any(abs(x - a) <= tolerance and abs(y - b) <= tolerance
               for i in range(cx - 1, cx + 2)
               for j in range(cy - 1, cy + 2)
               for a, b in buckets.get((i, j), ())):
            continue
        buckets[cx, cy].append((x, y))
        kept.append((score, x, y))
    return kept


def same_row_peak_pairs(first, second, tolerance=8):
    """Yield near-row pairs in historical nested-loop order, including ties."""
    cell = tolerance + 1
    buckets = defaultdict(list)
    for index, peak in enumerate(second):
        buckets[peak[2] // cell].append((index, peak))
    for a in first:
        cy = a[2] // cell
        candidates = (item for j in range(cy - 1, cy + 2)
                      for item in buckets.get(j, ()))
        for _, b in sorted(candidates, key=lambda item: item[0]):
            if abs(a[2] - b[2]) <= tolerance:
                yield a, b
