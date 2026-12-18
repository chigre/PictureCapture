"""Render-local OCR candidate range filtering preserves historical identity."""
from random import Random
from types import SimpleNamespace

import pytest

from picture_capture.proofreading import text_helpers
from picture_capture.ui import main_entry_actions as actions


def app_for(rows, height=20):
    return SimpleNamespace(ocr_review_candidates=rows,
                           _quick_geometry_value=lambda name: height)


def entry(x, y, cid=""):
    return SimpleNamespace(x=x, y=y, candidate_id=cid)


@pytest.mark.parametrize("height", [0, 12, 20, 55, 200])
def test_render_range_matches_full_scan_by_identity(height):
    rng = Random(541)
    rows = [dict(candidate_id=str(i % 127), source_x=rng.randrange(-40, 200),
                 source_y=rng.randrange(-100, 4000)) for i in range(800)]
    # Equal scores at different Y values must retain original list order.
    rows[:0] = [dict(candidate_id="tie", source_x=10, source_y=101),
                dict(candidate_id="tie", source_x=10, source_y=99)]
    fake = app_for(rows, height)
    entries = [entry(10, 100), entry(10, 100, "tie"), entry(10, 100, "missing")]
    entries += [entry(rng.randrange(-40, 200), rng.randrange(-100, 4000),
                      rng.choice(["", "", "missing", str(rng.randrange(127))]))
                for _ in range(160)]
    expected = [actions._candidate_for_entry(fake, None, e) for e in entries]
    with actions.candidate_render_scope():
        actual = [actions._candidate_for_entry(fake, None, e) for e in entries]
        assert all(a is b for a, b in zip(actual, expected))
    assert actual[1] is rows[0]


@pytest.mark.parametrize("record", [
    {"source_x": 10},
    {"source_y": 30},
    {"source_x": "10", "source_y": "30"},
    {"source_x": 10, "source_y": float("nan")},
    {"source_x": 10, "source_y": None},
    None,
])
def test_incomplete_or_noncanonical_records_retain_full_scan(record):
    rows = [dict(source_x=10, source_y=i * 100) for i in range(100)]
    rows.insert(0, record)
    fake = app_for(rows)
    e = entry(10, 30)
    expected = actions._candidate_for_entry(fake, None, e)
    assert text_helpers.candidate_y_index(rows) is None
    with actions.candidate_render_scope():
        assert actions._candidate_for_entry(fake, None, e) is expected


def test_injected_decoder_retains_full_scan(monkeypatch):
    rows = [dict(source_x=10, source_y=i * 100) for i in range(100)]
    monkeypatch.setattr(text_helpers, "candidate_source_xy",
                        lambda row, **kw: (kw["default_x"], kw["default_y"]))
    fake = app_for(rows)
    assert text_helpers.candidate_y_index(rows) is None
    with actions.candidate_render_scope():
        assert actions._candidate_for_entry(fake, None, entry(99, 31)) is rows[0]


def test_range_index_bounds_and_original_order():
    rows = [dict(source_x=0, source_y=i * 100) for i in range(1000)]
    rows.extend([dict(source_x=0, source_y=49990),
                 dict(source_x=0, source_y=50010)])
    index = text_helpers.candidate_y_index(rows)
    selected = list(text_helpers.candidates_in_y_range(index, 50000, 10))
    assert len(selected) == 3
    assert all(a is b for a, b in zip(selected, [rows[500], rows[-2], rows[-1]]))


def test_index_rebuild_after_replacement_scope_exit_and_exception():
    rows = [dict(source_x=10, source_y=i * 100) for i in range(100)]
    fake = app_for(rows)
    e = entry(10, 100)
    with pytest.raises(RuntimeError, match="interrupt"):
        with actions.candidate_render_scope():
            assert actions._candidate_for_entry(fake, None, e) is rows[1]
            fake.ocr_review_candidates = [dict(source_x=10, source_y=i * 100) for i in range(100)]
            assert actions._candidate_for_entry(fake, None, e) is fake.ocr_review_candidates[1]
            raise RuntimeError("interrupt")
    fake.ocr_review_candidates[1]["source_y"] = 99999
    with actions.candidate_render_scope():
        assert actions._candidate_for_entry(fake, None, e) is None


def test_small_list_and_mapping_subclasses_keep_legacy_path():
    assert text_helpers.candidate_y_index([dict(source_x=10, source_y=30)]) is None

    class Row(dict):
        pass

    assert text_helpers.candidate_y_index([Row(source_x=10, source_y=30)] * 64) is None


def test_local_overlay_addition_shares_render_scopes():
    rows = [dict(source_x=10, source_y=i * 100) for i in range(100)]
    first, second = entry(10, 100), entry(10, 200)
    fake = app_for(rows)
    fake.image = SimpleNamespace(width=200, height=400)
    fake.settings = object()
    fake.view_scale = 1
    fake._entry_visuals = {}
    fake.cursor_canvas_xy = None
    fake._get_cached_display_geometry = lambda: object()
    fake._ordered_entries_reading_order = lambda: [first, second]
    fake._refresh_entry_index_labels = lambda: None
    fake._apply_current_appearance = lambda canvas: None
    fake._set_idle_cursor_status = lambda: None
    fake.canvas = object()
    states = []

    def draw(e, *args, **kwargs):
        states.append(actions._candidate_render_indexes.get())
        assert actions._wordlist_render_state.get() is not None
        assert actions._candidate_for_entry(fake, None, e) is rows[e.y // 100]

    fake._draw_entry_overlay = draw
    actions._update_entry_overlays_local(fake, SimpleNamespace(parameter_scale=lambda *a: 1),
                                         added=[first, second])
    assert states[0] is states[1] and states[0] is not None
    assert actions._candidate_render_indexes.get() is None
    assert actions._wordlist_render_state.get() is None
