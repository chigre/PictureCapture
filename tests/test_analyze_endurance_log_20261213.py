import importlib.util
import json
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[1] / "scripts" / "analyze_endurance_log.py"
SPEC = importlib.util.spec_from_file_location("endurance_analysis", PATH)
analysis = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(analysis)


def fixture_rows():
    phases = ("start", "large-before-review", "large-review-open",
              "large-review-navigated", "large-review-closed", "settled")
    for cycle in range(1, 5):
        for phase, delta in zip(phases, (0, 0, 20, 22, 1, 0)):
            yield dict(cycle=cycle, phase=phase, native_malloc_method="malloc_info",
                       rss_bytes=(100 + cycle * 2) * analysis.MIB,
                       native_malloc_nonfree_estimate_bytes=(40 + cycle + delta) * analysis.MIB,
                       native_malloc_free_bytes=(50 + cycle * 3) * analysis.MIB)


def lines(rows):
    return ["2026-12-13T00:00:00Z " + analysis.MARKER + json.dumps(row) for row in rows]


def test_known_slopes_and_review_net():
    report = analysis.analyze(lines(fixture_rows()), start_cycle=2)
    assert report["diagnostic_only"] is True
    assert report["complete_cycles"] == 4
    assert report["phase_samples"] == 24
    assert report["selected_first_cycle"] == 2
    assert report["settled_slope_mib_per_cycle"] == dict(zip(analysis.FIELDS, (2, 1, 3)))
    assert report["mean_review_lifecycle_native_nonfree_delta_mib"] == 1
    assert report["mean_adjacent_phase_native_nonfree_delta_mib"]["large-review-closed"] == -21


@pytest.mark.parametrize("damage", ["partial", "mixed", "missing", "duplicate", "zero_rss"])
def test_invalid_evidence_is_not_silently_accepted(damage):
    rows = list(fixture_rows())
    if damage == "partial":
        rows.pop()
    elif damage == "mixed":
        rows[-1]["native_malloc_method"] = "mallinfo2"
    elif damage == "missing":
        rows[4].pop("native_malloc_free_bytes")
    elif damage == "duplicate":
        rows.insert(2, rows[2])
    else:
        rows[-1]["rss_bytes"] = 0
    with pytest.raises(ValueError):
        analysis.analyze(lines(rows), start_cycle=1)


def test_requires_two_selected_cycles():
    with pytest.raises(ValueError, match="two complete"):
        analysis.analyze(lines(fixture_rows()), start_cycle=4)
