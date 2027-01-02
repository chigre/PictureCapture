"""Scoped checkbox matching retains the original first-match semantics."""
from random import Random
from types import SimpleNamespace as NS

import pytest

from picture_capture.models import Entry
from picture_capture.ui.controllers import review


def row(x, y, cid=""):
    return Entry("字", x, y, candidate_id=cid)


@pytest.mark.parametrize("height", [5, 20, 45, 100])
def test_index_preserves_identity_and_lazy_geometry_calls(height):
    rng = Random(541)
    entries = [row(i % 8 * 150 + rng.randint(-4, 4), i // 8 * 30,
                   f"c{i%100}" if i % 7 == 0 else "") for i in range(1000)]
    rng.shuffle(entries)
    calls = []
    app = NS(entries=entries, _quick_geometry_value=lambda name: calls.append(name) or height)
    controller = review.ReviewController(app)
    candidates = [{"candidate_id": f"c{rng.randrange(150)}" if i % 5 == 0 else "",
                   "source_x": rng.randrange(8)*150 + rng.randint(-20,20),
                   "source_y": rng.randrange(126)*30 + rng.randint(-8,8)}
                  for i in range(400)]
    candidates += [{"candidate_id":"c0"}, {"source_x":"bad"}, {"source_x":float("inf")}]
    expected = [controller.entry_for_candidate(c) for c in candidates]
    old_calls = list(calls)
    calls.clear()
    with review.candidate_selection_scope(app):
        actual = [controller.entry_for_candidate(c) for c in candidates]
    assert all(a is b for a, b in zip(actual, expected))
    assert calls == old_calls


def test_earlier_coordinate_match_precedes_later_duplicate_id():
    early, later, duplicate = row(100, 203), row(900,900,"id"), row(0,0,"id")
    app = NS(entries=[early,later,duplicate]+[row(10000,i) for i in range(64)],
             _quick_geometry_value=lambda _:20)
    c = review.ReviewController(app)
    with review.candidate_selection_scope(app):
        assert c.entry_for_candidate({"candidate_id":"id","source_x":100,"source_y":200}) is early
        assert c.entry_for_candidate({"candidate_id":"id","source_x":0,"source_y":0}) is later


def test_scope_rebuilds_on_replaced_list_or_length_and_resets_on_exception():
    original, newer = row(20,30,"id"), row(50,60,"id")
    app = NS(entries=[original]+[row(1000,i) for i in range(64)],
             _quick_geometry_value=lambda _:20)
    c = review.ReviewController(app)
    candidate = {"candidate_id":"id","source_x":0,"source_y":0}
    with pytest.raises(RuntimeError):
        with review.candidate_selection_scope(app):
            assert c.entry_for_candidate(candidate) is original
            app.entries = [newer]+app.entries[1:]
            assert c.entry_for_candidate(candidate) is newer
            app.entries.pop(0)
            assert c.entry_for_candidate(candidate) is None
            raise RuntimeError("synthetic render error")
    assert review._candidate_selection_state.get() is None
    original.candidate_id = "changed"
    app.entries.insert(0, original)
    assert c.entry_for_candidate(candidate) is None


@pytest.mark.parametrize("kind", ["small", "tuple", "alternate", "float_coordinate", "numeric_id"])
def test_noncanonical_rows_keep_legacy_scan(kind):
    entries = [row(1000,i) for i in range(70)]
    if kind == "small":
        entries = entries[:2]
    elif kind == "tuple":
        entries = tuple(entries)
    elif kind == "alternate":
        entries[0] = NS(x=1,y=2,candidate_id="id")
    elif kind == "float_coordinate":
        entries[0].x = 1.5
    else:
        entries[0].candidate_id = 1
    app = NS(entries=entries)
    with review.candidate_selection_scope(app):
        assert review._candidate_entry_scan(app, "id", 0) is entries


def test_nested_scopes_do_not_leak_to_other_apps():
    first = NS(entries=[row(1,2,"id")]+[row(1000,i) for i in range(64)])
    second = NS(entries=[row(3,4,"id")]+[row(1000,i) for i in range(64)])
    with review.candidate_selection_scope(first):
        assert review._candidate_entry_scan(second,"id",0) is second.entries
        with review.candidate_selection_scope(second):
            assert list(review._candidate_entry_scan(second,"id",0))[0] is second.entries[0]
        assert list(review._candidate_entry_scan(first,"id",0))[0] is first.entries[0]
    assert review._candidate_selection_state.get() is None
