"""Deterministic selection and page-disjoint splits using source-page parity."""
from __future__ import annotations

STAGES = ("discovery", "calibration", "holdout")


def _evenly_spaced(values, count):
    if count == 0:
        return []
    if count == 1:
        return [values[len(values) // 2]]
    return [values[round(i * (len(values) - 1) / (count - 1))] for i in range(count)]


def representative_page_indices(eligible, *, target=18):
    """Spread suggestions along the book, with both parities where available.

    Eligibility is supplied by the caller; this never certifies human review.
    With six or more slots, reserve up to three per available parity, then
    allocate remaining slots proportionally. No pixels or labels are read.
    """
    values = list(eligible)
    if (type(target) is not int or target < 1
            or any(type(i) is not int or i < 0 for i in values)
            or len(values) != len(set(values))):
        raise ValueError("invalid representative page selection")
    values.sort()
    target = min(target, len(values))
    if target < 6:
        return _evenly_spaced(values, target)
    even = [i for i in values if i % 2 == 0]
    odd = [i for i in values if i % 2 == 1]
    lower = max(min(3, len(even)), target - len(odd))
    upper = min(len(even), target - min(3, len(odd)))
    n_even = min(upper, max(lower, round(target * len(even) / len(values))))
    return sorted(_evenly_spaced(even, n_even) + _evenly_spaced(odd, target - n_even))


def parity_counts(splits, source_indices):
    return {stage: {"even": sum(source_indices[i] % 2 == 0 for i in splits[stage]),
                    "odd": sum(source_indices[i] % 2 == 1 for i in splits[stage])}
            for stage in STAGES}


def partition_selected_pages(selected, source_indices):
    """Keep the original interleaving unless it leaves a coverable parity out.

    Source indices (not ZIP positions or filenames) determine page ordering
    and parity. A stratum of >=3 pages is represented in all three stages.
    No labels, scores, or image features participate in the split.
    """
    values = list(selected)
    original = [source_indices[i] for i in values]
    if (any(type(i) is not int or i < 0 for i in original)
            or len(original) != len(set(original))):
        raise ValueError("invalid or duplicate original page index")
    ordered = sorted(values, key=source_indices.__getitem__)
    splits = {stage: ordered[offset::3] for offset, stage in enumerate(STAGES)}
    counts = parity_counts(splits, source_indices)
    if all(sum(row[p] for row in counts.values()) < 3
           or all(row[p] for row in counts.values()) for p in ("even", "odd")):
        return splits
    # Continue one round-robin cursor across strata to keep stage sizes equal
    # to within one page, even when either stratum is not divisible by three.
    cursor = 0
    splits = {stage: [] for stage in STAGES}
    for parity in (0, 1):
        for i in ordered:
            if source_indices[i] % 2 == parity:
                splits[STAGES[cursor % 3]].append(i)
                cursor += 1
    return {stage: sorted(values, key=source_indices.__getitem__)
            for stage, values in splits.items()}
