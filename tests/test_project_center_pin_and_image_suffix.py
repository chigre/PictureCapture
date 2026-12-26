"""Project Center count is selected image format and pin order persists."""
import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from picture_capture.persistence.project_storage import settings_path
from picture_capture.project.recent_projects import (
    load_recent_projects, recent_project_details, set_recent_project_pinned,
)


def test_existing_project_card_counts_only_selected_image_suffix(tmp_path):
    root = tmp_path / "dictionary"
    root.mkdir()
    for name in ("1.png", "2.png", "3.jpg", "4.tif"):
        (root / name).touch()
    settings = settings_path(root)
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({
        "image_suffix": ".png", "dictionary_full_name": "Series volume",
    }), encoding="utf-8")
    detail = recent_project_details({
        "path": str(root), "last_page_index": 1,
    })
    assert detail["image_count"] == 2
    assert detail["position_text"] == "第 2 / 2 页"
    assert Path(detail["preview_path"]).name == "1.png"
    assert detail["full_name"] == "Series volume"


def test_pin_unpin_changes_recent_order_and_survives_reload(tmp_path):
    path = tmp_path / "recent_projects.json"
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    path.write_text(json.dumps([
        {"path": str(first), "name": "first"},
        {"path": str(second), "name": "second"},
    ]), encoding="utf-8")
    pinned = set_recent_project_pinned(second, True, path)
    assert [row["path"] for row in pinned] == [str(second), str(first)]
    assert load_recent_projects(path)[0]["pinned"] is True
    unpinned = set_recent_project_pinned(second, False, path)
    assert load_recent_projects(path)[0]["pinned"] is False
    assert unpinned[0]["path"] == str(second)


@pytest.mark.parametrize("pinned", [False, True])
@pytest.mark.parametrize("fails", [False, True])
def test_project_center_ui_exposes_pin_context_action(pinned, fails):
    src = (Path(__file__).resolve().parents[1]
           / "src" / "picture_capture" / "ui/project_session_workflow.py").read_text(encoding="utf-8")
    start = src.index("def open_recent_project(")
    end = src.index("\ndef _attach_tooltip(", start)
    part = src[start:end]
    assert '("📌 " if row.get("pinned") else "")' in part

    # Exercise the actual menu callback and shared mutation handler without
    # opening a desktop window or relying on the callback's parameter names.
    tree = ast.parse(src)
    outer = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                 and node.name == "open_recent_project")
    owners = [next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                   and node.name == "_apply_recent_registry_changes")]
    owners.extend(next(node for node in outer.body if isinstance(node, ast.FunctionDef)
                       and node.name == name) for name in ("change_recent", "card_menu"))
    commands = {}
    events = []
    root = Path("dictionary")
    dialog = object()

    class Menu:
        def __init__(self, parent, *, tearoff):
            assert parent is dialog and not tearoff

        def add_command(self, *, label, command):
            commands[label] = command

        def add_separator(self):
            pass

        def tk_popup(self, *args):
            pass

    def pin(path, value):
        events.append(("pin", path, value))
        if fails:
            raise OSError("registry unavailable")

    def showerror(title, detail, *, parent):
        assert parent is dialog
        events.append(("error", title, detail))

    namespace = {
        "__package__": "picture_capture.ui", "Path": Path,
        "ttk": SimpleNamespace(Button=object), "tk": SimpleNamespace(Menu=Menu),
        "state": {"rows": [{"path": str(root), "pinned": pinned}]},
        "dialog": dialog, "self": SimpleNamespace(_apply_current_appearance=lambda menu: None),
        "set_recent_project_pinned": pin,
        "refresh_recent_data": lambda: events.append(("refresh",)),
        "messagebox": SimpleNamespace(showerror=showerror),
    }
    exec(compile(ast.Module(body=owners, type_ignores=[]), "<project-center-callbacks>", "exec"), namespace)
    button = SimpleNamespace(winfo_rootx=lambda: 0, winfo_rooty=lambda: 0, winfo_height=lambda: 0)
    namespace["card_menu"](button, root)
    label = "取消置顶" if pinned else "置顶项目"
    assert label in commands
    assert ("置顶项目" if pinned else "取消置顶") not in commands
    assert events == []
    commands[label]()
    expected = [("pin", root, not pinned)]
    if fails:
        expected.append(("error", "最近项目记录未能保存", "registry unavailable"))
    else:
        expected.append(("refresh",))
    assert events == expected
