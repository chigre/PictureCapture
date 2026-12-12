"""Review presentation updates must not churn unchanged native options."""
from types import SimpleNamespace

from picture_capture.ui import review_entry_actions as entry
from picture_capture.ui import review_ocr_compare_workflow as ocr
from picture_capture.ui.review_widget_options import configure_review_options


class Widget:
    def __init__(self, **options):
        self.options = options
        self.writes = []

    def cget(self, name):
        return self.options.get(name, "")

    def configure(self, **options):
        self.writes.append(options)
        self.options.update(options)


def test_membership_repair_preserves_mismatch_and_human_editor_state():
    editor = Widget(bg="#fff", disabledbackground="#fff",
                    foreground="#111", disabledforeground="#111",
                    insertbackground="#111", selectbackground="#abc",
                    selectforeground="#000", state="disabled",
                    textvariable="human_text")
    frame = Widget(bg="#fff", highlightbackground="#d32f2f",
                   highlightcolor="#d32f2f", highlightthickness=2)
    view = SimpleNamespace(
        editors=[editor], editor_frames=[frame],
        _review_membership_colors=lambda member: (
            "#fff" if member else "#eee", "#111", "#abc", "#000"),
    )
    deps = SimpleNamespace(tk=SimpleNamespace(TclError=RuntimeError))
    for _ in range(100):
        entry._set_editor_membership_color(view, deps, 0, True)
    assert not editor.writes and not frame.writes
    entry._set_editor_membership_color(view, deps, 0, False)
    assert editor.writes == [{"bg": "#eee", "disabledbackground": "#eee"}]
    assert frame.writes == [{"bg": "#eee"}]
    assert frame.cget("highlightbackground") == "#d32f2f"
    assert frame.cget("highlightthickness") == 2
    assert editor.cget("state") == "disabled"
    assert editor.cget("textvariable") == "human_text"
    # External theme edits must be repaired, not hidden by a cached signature.
    editor.options["foreground"] = "#999"
    entry._set_editor_membership_color(view, deps, 0, False)
    assert editor.writes[-1] == {"foreground": "#111"}


def test_ocr_border_changes_only_when_live_values_differ():
    frame = Widget(bg="#fff", highlightbackground="#fff",
                   highlightcolor="#fff", highlightthickness="1")
    word = ["甲"]
    candidate = {"word": "甲"}
    row = object()
    view = SimpleNamespace(
        editor_frames=[frame], vars=[SimpleNamespace(get=lambda: word[0])],
        _bound_row_entries=lambda: [row],
        _candidate_for_entry=lambda _row: candidate,
        _ocr_compare_word=lambda value: value["word"],
    )
    deps = SimpleNamespace(tk=SimpleNamespace(TclError=RuntimeError),
                           _review_similarity_key=lambda value: value)
    for _ in range(100):
        ocr._refresh_editor_ocr_compare(view, deps)
    assert not frame.writes
    word[0] = "乙"
    ocr._refresh_editor_ocr_compare(view, deps)
    assert frame.cget("highlightbackground") == "#d32f2f"
    assert frame.cget("highlightthickness") == 2
    ocr._refresh_editor_ocr_compare(view, deps)
    assert len(frame.writes) == 1
    candidate["word"] = ""
    ocr._refresh_editor_ocr_compare(view, deps)
    assert frame.cget("highlightbackground") == "#fff"
    assert frame.cget("highlightthickness") == 1


def test_ocr_choice_similarity_retains_command_and_repairs_theme():
    button = Widget(bg="#abc", activebackground="#abc", command="original")
    view = SimpleNamespace(
        vars=[SimpleNamespace(get=lambda: "甲")], active_index=0,
        ocr_result_buttons=[(button, "甲")],
    )
    deps = SimpleNamespace(
        tk=SimpleNamespace(TclError=RuntimeError),
        _review_similarity_color=lambda _score: "#abc",
        _review_text_similarity=lambda *_args: 1.0,
    )
    for _ in range(100):
        ocr._refresh_ocr_similarity_colors(view, deps)
    assert not button.writes
    button.options["activebackground"] = "#000"
    ocr._refresh_ocr_similarity_colors(view, deps)
    assert button.writes == [{"activebackground": "#abc"}]
    assert button.cget("command") == "original"


def test_legacy_configure_only_widget_keeps_previous_behaviour():
    writes = []
    configure_review_options(SimpleNamespace(configure=lambda **kw: writes.append(kw)),
                             bg="#fff")
    assert writes == [{"bg": "#fff"}]


def test_partial_readback_writes_only_unknown_or_changed_options():
    class Frame(Widget):
        def cget(self, key):
            return self.options[key]

    frame = Frame(bg="#b3fddd", highlightbackground="#b3fddd")
    configure_review_options(frame, highlightthickness=1,
                             highlightbackground="#b3fddd",
                             highlightcolor="#b3fddd")
    assert frame.writes == [{
        "highlightthickness": 1, "highlightcolor": "#b3fddd",
    }]
    configure_review_options(frame, highlightthickness=1,
                             highlightbackground="#b3fddd",
                             highlightcolor="#b3fddd")
    assert len(frame.writes) == 1
