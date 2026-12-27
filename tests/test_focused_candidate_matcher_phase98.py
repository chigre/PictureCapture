"""Reuse page-local OCR coordinates without changing legacy candidate identity."""
import random
from types import SimpleNamespace

import pytest

from picture_capture.proofreading import text_helpers as owner


def e(x, y, cid=""):
    return SimpleNamespace(x=x, y=y, candidate_id=cid)


def fixture(n):
    return [dict(source_x=(i % 3) * 80, source_y=i // 3 * 24,
                 candidate_id=f"c{i}", position_variant="refined") for i in range(n)]


@pytest.mark.parametrize("n", [0, 63, 64, 500])
def test_matcher_random_identity(n):
    rng = random.Random(983)
    for _ in range(10):
        rows = fixture(n)
        rng.shuffle(rows)
        if n:
            rows[-1]["candidate_id"] = rows[0]["candidate_id"]
            rows[0]["position_variant"] = "original"
        for tol in [-1, 4, 15, 50]:
            match = owner.prepare_focused_candidate_matcher(rows, owner._candidate_for_entry_from_list, y_tolerance=tol)
            for _ in range(50):
                ent = e(rng.randrange(-25, 200), rng.randrange(-30, max(31, n // 3 * 24)),
                        rng.choice(["", "missing", "c1", "c0"]))
                assert match(ent) is owner._candidate_for_entry_from_list(ent, rows, y_tolerance=tol)


@pytest.mark.parametrize("bad", [None, "missing", "strcoord", "floatcoord", "boolcoord", "nonstringid"])
def test_fallback_bad_rows(bad):
    rows = fixture(70)
    if bad is None:
        rows[2] = None
    elif bad == "missing":
        rows[2].pop("source_y")
    elif bad == "strcoord":
        rows[2]["source_y"] = "10"
    elif bad == "floatcoord":
        rows[2]["source_y"] = 10.5
    elif bad == "boolcoord":
        rows[2]["source_y"] = True
    else:
        rows[2]["candidate_id"] = 123
    match = owner.prepare_focused_candidate_matcher(rows, owner._candidate_for_entry_from_list, y_tolerance=8)
    for ent in [e(160, 0, "c2"), e(160, 10), e(0, 0, "123"), e("0", "0")]:
        assert match(ent) is owner._candidate_for_entry_from_list(ent, rows, y_tolerance=8)


def test_first_id_and_original_variant_precede_geometry():
    rows = fixture(70)
    rows[0].update(candidate_id="same", position_variant="original", source_y=9999)
    rows[1].update(candidate_id="same", source_x=0, source_y=0)
    match = owner.prepare_focused_candidate_matcher(rows, owner._candidate_for_entry_from_list, y_tolerance=4)
    assert match(e(0, 0, "same")) is rows[0]
    assert match(e(0, 0)) is rows[1]


def test_injected_matcher_preserves_full_list():
    rows = fixture(100)
    ent = e(0, 0)
    def injected(entry, candidates, *, y_tolerance):
        assert entry is ent and candidates is rows and y_tolerance == 7
        return rows[-1]
    assert owner.prepare_focused_candidate_matcher(rows, injected, y_tolerance=7)(ent) is rows[-1]


def test_equal_score_original_order():
    rows = fixture(70)
    rows[0].update(source_x=10, source_y=101)
    rows[1].update(source_x=10, source_y=99)
    match = owner.prepare_focused_candidate_matcher(rows, owner._candidate_for_entry_from_list, y_tolerance=4)
    assert match(e(10, 100)) is rows[0]
