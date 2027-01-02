from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from picture_capture.ui import canvas_pointer_workflow as pointer, main_pdic_persistence as saves


def failed_drag():
    calls = []
    def persist():
        calls.append(tuple(app.page_sections))
        if len(calls) < 3:
            raise OSError("disk full")

    app = NS(current_page=Path("page.png"), page_sections=[(1, 24)], image=object(),
             project=True, _drag_section_boundary=(0, "bottom"),
             ref_box_controller=NS(pointer_active=False), _preprocess_mode_active=lambda: False,
             auxiliary_mode_var=NS(get=lambda: False), _persist_current_page_sections=persist,
             show_error=lambda *_: None, status_var=NS(set=lambda *_: None),
             _sort_entries_reading_order=lambda: None, polygon_draw_var=NS(get=lambda: True),
             _ppp_write_path=lambda _: Path("page.ppp"), _save_normalized_ppp=lambda **_: None,
             _update_page_row=lambda _: None, current_index=0, settings=NS(),
             save_pdic=lambda **_: None, guard=lambda: True)
    pointer.canvas_left_release(app, None, None)
    return app, calls


@pytest.mark.parametrize("save", [saves._save_current_page_files, saves._save_current_page_by_mode, saves.save_all])
def test_failed_drag_retries_only_until_confirmed(save):
    app, calls = failed_drag()
    kwargs = {} if save is saves.save_all else {"deps": {"pdic_path": lambda p: p}}
    with pytest.raises(OSError):
        save(app, **kwargs)
    save(app, **kwargs)
    save(app, **kwargs)
    assert calls == [((1, 24),)] * 3


def test_wrong_page_never_receives_drag():
    app, calls = failed_drag()
    app.current_page = Path("another.png")
    with pytest.raises(RuntimeError):
        saves.save_all(app)
    assert len(calls) == 1


def test_review_navigation_preserves_draft_before_saving_text():
    from picture_capture.ui.review_page_lifecycle import change_page
    app, calls = failed_drag()
    saved = []
    review = NS(parent=app, save=lambda **_: saved.append(True) or False)
    change_page(review, None, 1)
    assert not saved
    change_page(review, None, 1)
    assert saved == [True]
    assert len(calls) == 3
