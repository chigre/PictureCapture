"""Current automatic preview is not a new human correction."""
from types import SimpleNamespace
import pytest
from picture_capture.proofreading import direct_review_save as direct
from picture_capture.ui import review_simplified_workflow as workflow


@pytest.mark.parametrize("manual", [False, True])
@pytest.mark.parametrize("shown,explicit", [("旧简体", False), ("人工新词", True)])
def test_current_editor_overrides_history_but_not_automatic_preview(manual, shown, explicit):
    row = SimpleNamespace(word="舊詞", x=10, y=20)
    prior = {"x": 10, "y": 20, "source_word": "舊詞", "text": "旧简体", "manual": manual}
    view = SimpleNamespace(
        simplified_vars=[SimpleNamespace(get=lambda: shown)],
        simplified_actual_values=["旧简体"], simplified_manual_flags=[manual],
        _auto_simplified_value=lambda word: "新词",
        _simplified_display_from_value=lambda word, value, manual:
            workflow._simplified_display_from_value(None, word, value, manual),
    )
    result = direct.current_record(view, 0, row, "新詞", prior, prior)
    assert result["source_word"] == "新詞"
    assert result["text"] == ("人工新词" if explicit else "新词")
    assert result["manual"] is explicit
