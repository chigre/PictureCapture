from pathlib import Path
from types import SimpleNamespace
import tkinter as tk
import pytest

from picture_capture.proofreading import main_editor_sync as sync

@pytest.fixture
def case():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    row = SimpleNamespace(word='原词', x=10, y=20)
    editor = tk.Entry(root)
    editor.insert(0, row.word)
    page = Path('001.png')
    app = SimpleNamespace(current_page=page, entries=[row], project=object(),
                          entry_editor_bindings=[(editor,row)], status_var=tk.StringVar(root))
    review = SimpleNamespace(parent=app, row_entries=[row], vars=[tk.StringVar(root,value=row.word)],
                            _rendered_page_stem=page.stem, _filter_rows_active=False,
                            _review_render_original_words={id(row):row.word})
    review._bound_row_entries = lambda: list(review.row_entries)
    app.review_window=review
    sync.bind_review_word_preview(review,0)
    try:
        yield root,app,review,row,editor
    finally:
        root.destroy()

def set_text(editor,text):
    editor.delete(0,'end'); editor.insert(0,text)

def test_rebind_proven_preview(case):
    root,app,r,row,w=case
    r.vars[0].set('第一步')
    r.vars[0]=tk.StringVar(root,value='第一步')
    sync.bind_review_word_preview(r,0)
    r.vars[0].set('第二步')
    assert w.get()=='第二步' and row.word=='原词'

def test_recreated_widget_does_not_inherit_preview_authority(case):
    root,app,r,row,w=case
    r.vars[0].set('第一步')
    other=tk.Entry(root); other.insert(0,'第一步')
    app.entry_editor_bindings=[(other,row)]
    r.vars[0].set('第二步')
    assert other.get()=='第一步'
    assert '不同' in app.status_var.get()

def test_delayed_preview_does_not_block_save(case):
    root,app,r,row,w=case
    r.vars[0].set('第一步')
    other=tk.Entry(root); other.insert(0,row.word)
    app.entry_editor_bindings.append((other,row))
    r.vars[0].set('第二步')
    assert w.get()=='第一步'
    assert sync.bridge_main_canvas_text_into_review(r)==0
    assert r.vars[0].get()=='第二步'

def test_delayed_preview_does_not_revert_review_to_old_text(case):
    root,app,r,row,w=case
    r.vars[0].set('第一步')
    app.entry_editor_bindings=[]
    r.vars[0].set(row.word)
    app.entry_editor_bindings=[(w,row)]
    assert sync.bridge_main_canvas_text_into_review(r)==0
    assert r.vars[0].get()==row.word
    sync.restore_review_word_previews(app)
    assert w.get()==row.word

def test_true_independent_conflict_preserved(case):
    root,app,r,row,w=case
    r.vars[0].set('第一步')
    set_text(w,'独立主界面输入')
    r.vars[0].set('第二步')
    with pytest.raises(RuntimeError,match='同时修改'):
        sync.bridge_main_canvas_text_into_review(r)
    assert w.get()=='独立主界面输入' and r.vars[0].get()=='第二步'

def test_pre_redraw_stages_main_input(case):
    root,app,r,row,w=case
    set_text(w,'独立修改')
    assert sync.prepare_review_canvas_redraw(app)
    assert r.vars[0].get()=='独立修改'
    assert row.word=='原词'
    w.destroy()
    other=tk.Entry(root); other.insert(0,row.word)
    app.entry_editor_bindings=[(other,row)]
    sync.restore_review_word_previews(app)
    assert other.get()=='独立修改'

def test_pre_redraw_keeps_conflicting_widgets(case):
    root,app,r,row,w=case
    r.vars[0].set('校对修改')
    set_text(w,'独立主界面输入')
    assert not sync.prepare_review_canvas_redraw(app)
    assert w.winfo_exists() and w.get()=='独立主界面输入'
    assert r.vars[0].get()=='校对修改' and r._r3_autosave_unconfirmed

def test_pre_redraw_does_not_transfer_across_page(case):
    root,app,r,row,w=case
    set_text(w,'独立修改')
    app.current_page=Path('002.png')
    assert sync.prepare_review_canvas_redraw(app)
    assert r.vars[0].get()=='原词'

def test_preview_after_confirmed_save(case):
    root,app,r,row,w=case
    r.vars[0].set('第一步')
    row.word='第一步'; r._review_render_original_words={id(row):row.word}
    r.vars[0].set('第二步')
    assert w.get()=='第二步'

@pytest.mark.parametrize("vertical", [False, True])
def test_main_edit_preview_before_focusout(case, vertical):
    from picture_capture.ui.widgets.vertical_word import VerticalWordText
    root, app, review, row, editor = case
    if vertical:
        editor = VerticalWordText(root)
        editor.insert(0, row.word)
        app.entry_editor_bindings = [(editor, row)]
    root.deiconify()
    editor.pack()
    sync.bind_main_word_preview(app, editor, row)
    editor.focus_force()
    root.update()
    for text in ("第一次", "再次", row.word):
        set_text(editor, text)
        root.update()
        assert review.vars[0].get() == text
        assert row.word == "原词"
    review.vars[0].set("校对独立修改")
    root.update()
    assert editor.get() == "校对独立修改"
    set_text(editor, "主窗独立修改")
    root.update()
    assert review.vars[0].get() == "校对独立修改"
    assert editor.get() == "主窗独立修改"


def test_editor_cannot_publish_after_rebind(case):
    root, app, review, row, editor = case
    root.deiconify()
    editor.pack()
    sync.bind_main_word_preview(app, editor, row)
    editor.focus_force()
    root.update()
    set_text(editor, "过期")
    app.entry_editor_bindings = []
    root.update()
    assert review.vars[0].get() == row.word
