from pathlib import Path
from picture_capture.ui.settings.search import match_parameters


def test_parameter_search_ranks_names_and_keys_before_help():
    entries = [
        ("a", "其他", "页眉排除比例"),
        ("header", "页眉比例", "页面模板"),
        ("profile_header_percent", "固定排除", "页面"),
        ("b", "页尾", "排除比例"),
    ]
    assert match_parameters("页眉", entries) == [entries[1], entries[0]]
    assert match_parameters("HEADER", entries) == [entries[1], entries[2]]
    assert match_parameters("页眉 比例", entries) == [entries[1], entries[0]]
    assert match_parameters("   ", entries) == []
    assert match_parameters("not-found", entries) == []


def test_search_uses_actual_controls_and_reveals_collapsed_groups():
    root = Path(__file__).resolve().parents[1] / "src/picture_capture/ui/settings"
    search = (root / "search.py").read_text(encoding="utf-8")
    panels = (root / "interactive_panels.py").read_text(encoding="utf-8")
    init = (root / "dialog_initialization.py").read_text(encoding="utf-8")
    assert 'for page in dialog.notebook.tabs():' in search
    assert 'dialog.notebook.select(page)' in search
    assert 'canvas.yview_moveto(' in search
    assert 'widget.focus_set()' in search
    assert 'self._settings_search_expanders[str(body)] = reveal' in panels
    assert 'build_parameter_search(self, task_nav)' in init
    assert 'self.rules_text.bind("<<Modified>>", rules_modified, add="+")' in init


def test_search_includes_existing_nonvariable_rule_editor():
    from types import SimpleNamespace
    from picture_capture.ui.settings.search import collect_parameters
    root = SimpleNamespace(cget=lambda _key: "", winfo_children=lambda: [])
    editor = object()
    dialog = SimpleNamespace(vars={}, crop_vars={}, notebook=SimpleNamespace(tabs=lambda: ["rules"]),
                             nametowidget=lambda _: root,
                             _settings_search_extra=[("headword_filter_rules", "词头过滤规则",
                                                       "拒绝规则 accept regex", "rules", editor)])
    entries = collect_parameters(dialog)
    assert len(entries) == 1
    assert match_parameters("过滤规则", entries)[0][-1] is editor
