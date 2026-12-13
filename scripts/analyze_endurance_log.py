"""Offline trends for one complete mixed/endurance phase log (not a gate)."""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

MARKER = "[production-endurance-phase] "
FIELDS = ("rss_bytes", "native_malloc_nonfree_estimate_bytes",
          "native_malloc_free_bytes")
MIB = 1024 ** 2


def analyze(lines, *, start_cycle: int = 10) -> dict:
    """Reject incomplete cycles or mixed allocator methods; do not infer leaks."""
    if type(start_cycle) is not int or start_cycle < 1:
        raise ValueError("start_cycle must be a positive integer")
    cycles = []
    for line in lines:
        if MARKER not in line:
            continue
        row = json.loads(line.split(MARKER, 1)[1])
        cycle = row["cycle"]
        if type(cycle) is not int or cycle < 1:
            raise ValueError("invalid cycle number")
        if not cycles or cycles[-1][0]["cycle"] != cycle:
            if cycle != len(cycles) + 1:
                raise ValueError("cycles must be contiguous, starting at one")
            cycles.append([])
        if any(type(row.get(field)) is not int or row[field] < 0 for field in FIELDS):
            raise ValueError("missing or invalid allocator/RSS measurements")
        if row["rss_bytes"] == 0:
            raise ValueError("invalid zero RSS measurement")
        cycles[-1].append(row)
    if not cycles:
        raise ValueError("no phase samples found")
    sequence = [r["phase"] for r in cycles[0]]
    required = {"large-before-review", "large-review-open",
                "large-review-navigated", "large-review-closed"}
    if (sequence[0] != "start" or sequence[-1] != "settled"
            or len(set(sequence)) != len(sequence) or not required <= set(sequence)):
        raise ValueError("expected complete mixed workload phase sequence")
    if any([r["phase"] for r in group] != sequence for group in cycles):
        raise ValueError("incomplete or inconsistent phase sequence")
    methods = {r.get("native_malloc_method") for group in cycles for r in group}
    if len(methods) != 1 or not methods <= {"malloc_info", "mallinfo2"}:
        raise ValueError("missing or mixed allocator measurement methods")
    selected = cycles[start_cycle - 1:]
    if len(selected) < 2:
        raise ValueError("at least two complete selected cycles required")
    settled = [group[-1] for group in selected]
    x = [r["cycle"] for r in settled]
    slopes = {field: statistics.linear_regression(x, [r[field] for r in settled]).slope / MIB
              for field in FIELDS}
    native = FIELDS[1]
    phase_means = {
        phase: statistics.fmean((group[i][native] - group[i - 1][native]) / MIB
                                for group in selected)
        for i, phase in enumerate(sequence) if i > 0
    }
    before = sequence.index("large-before-review")
    after = sequence.index("large-review-closed")
    return {
        "diagnostic_only": True,
        "allocator_method": next(iter(methods)),
        "complete_cycles": len(cycles),
        "phase_samples": sum(map(len, cycles)),
        "selected_first_cycle": x[0],
        "selected_last_cycle": x[-1],
        "settled_slope_mib_per_cycle": slopes,
        "mean_adjacent_phase_native_nonfree_delta_mib": phase_means,
        "mean_review_lifecycle_native_nonfree_delta_mib": statistics.fmean(
            (group[after][native] - group[before][native]) / MIB for group in selected),
        "caution": "Process-wide phase differences are not allocation ownership or acceptance.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--start-cycle", type=int, default=10)
    args = parser.parse_args()
    with args.log.open(encoding="utf-8") as stream:
        report = analyze(stream, start_cycle=args.start_cycle)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
