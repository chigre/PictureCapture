"""Page-index and saved word-fill status owner contracts for Issue #562."""
from __future__ import annotations

import ast
import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from picture_capture import app as shell
from picture_capture.ui import page_index_workflow as page_index
from picture_capture.ui import word_fill_status_workflow as status


ROOT = Path(__file__).resolve().parents[1] / "src/picture_capture"
GROUPS = {
    "page_index_workflow.py": [
        "_resize_sidebar_content",
        "_apply_page_list_display_columns",
        "_page_list_configured",
        "_fit_page_list_columns",
        "_hide_page_list_section_heading_hint",
        "_page_list_section_heading_motion",
        "_page_list_right_click",
        "_schedule_page_cell_overlay_refresh",
        "_page_list_scroll",
        "_page_list_hscroll",
        "_page_list_yscroll",
        "_update_page_list_sort_headings",
        "_apply_page_list_sort",
        "_schedule_page_list_resort",
        "_sort_page_list",
        "_page_list_column_at",
        "_page_section_count_text",
        "_set_page_section_count",
        "_edit_page_section_index",
        "toggle_current_page_section_editing",
        "_page_list_section_double_click",
        "_bookmark_stems",
        "_page_list_bookmark_click",
        "jump_to_bookmark",
        "_center_page_list_iid",
        "_set_page_list_selection",
        "_clear_lined_cell_overlays",
        "_visible_page_list_iids",
        "_refresh_lined_cell_overlays",
        "_page_metadata",
        "_page_illustration_count_text",
        "_update_page_row",
        "_refresh_page_metadata_step",
        "_refresh_page_quality_colors"
    ],
    "word_fill_status_workflow.py": [
        "_word_fill_status_path",
        "_load_word_fill_status",
        "_persist_word_fill_status",
        "_word_fill_status_text",
        "_record_word_fill_check",
        "_refresh_word_fill_check_from_line_count",
        "_clear_word_fill_checks_for_indices"
    ]
}
SYMBOLS = {
    "page_index_workflow.py": ("_page_index", "_page_index_deps"),
    "word_fill_status_workflow.py": ("_word_fill_status", "_word_fill_status_deps"),
}


@pytest.mark.parametrize("filename", list(GROUPS))
def test_physical_ownership_native_signature_and_explicit_dispatch(filename, main_app_adapter_ast):
    wrappers = main_app_adapter_ast
    module_ast = ast.parse((ROOT / "ui" / filename).read_text(encoding="utf-8"))
    owners = {n.name: n for n in module_ast.body if isinstance(n, ast.FunctionDef)}
    symbol, factory = SYMBOLS[filename]
    for name in GROUPS[filename]:
        assert name in wrappers and name in owners
        dispatch = [n for n in ast.walk(wrappers[name]) if isinstance(n, ast.Call)]
        assert any(isinstance(n.func, ast.Attribute) and n.func.attr == name
                   and isinstance(n.func.value, ast.Name) and n.func.value.id == symbol
                   for n in dispatch)
        assert any(isinstance(n.func, ast.Name) and n.func.id == factory
                   for n in dispatch)
        params = inspect.signature(getattr(shell.PictureCaptureApp, name)).parameters
        assert list(params)[0] == "self", name
    assert not any(isinstance(n, ast.ImportFrom) and n.module == "app"
                   for n in ast.walk(module_ast))


def test_native_keyword_only_contracts_and_callback_varargs():
    cls = shell.PictureCaptureApp
    assert inspect.signature(cls._set_page_list_selection).parameters["ensure_visible"].kind is inspect.Parameter.KEYWORD_ONLY
    assert inspect.signature(cls._apply_page_list_sort).parameters["ensure_current_visible"].default is False
    assert inspect.signature(cls._record_word_fill_check).parameters["persist"].default is False
    assert inspect.signature(cls._page_list_scroll).parameters["args"].kind is inspect.Parameter.VAR_POSITIONAL


def test_live_original_module_helpers_bound_each_event(monkeypatch):
    marker = object()
    monkeypatch.setattr(shell, "_sorted_page_list_rows", marker)
    monkeypatch.setattr(shell, "read_page_sections", marker)
    monkeypatch.setattr(shell, "word_fill_status_path", marker)
    monkeypatch.setattr(shell, "_natural_text_key", marker)
    assert shell._page_index_deps()._sorted_page_list_rows is marker
    assert shell._page_index_deps().read_page_sections is marker
    assert shell._word_fill_status_deps().word_fill_status_path is marker
    assert shell._page_index_deps()._natural_text_key is marker


def test_word_fill_status_roundtrip_and_v1_legacy_state(tmp_path):
    pages = [tmp_path / "one.png", tmp_path / "two.png"]
    sidecar = tmp_path / "word_fill_check.json"
    view = SimpleNamespace(
        project=SimpleNamespace(root=tmp_path, images=pages),
        _word_fill_check_status={},
        _word_fill_mismatch_pages=set(),
        _word_fill_status_path=lambda: sidecar,
    )
    dependencies = SimpleNamespace(json=json, os=__import__("os"))
    view._record_word_fill_check = lambda *args, **kw: status._record_word_fill_check(
        view, dependencies, *args, **kw,
    )
    view._persist_word_fill_status = lambda: status._persist_word_fill_status(view, dependencies)
    view._record_word_fill_check(0, 6, 4, source="TXT", persist=True)
    assert sidecar.exists()
    raw = json.loads(sidecar.read_text("utf-8"))
    assert raw["version"] == 2
    assert raw["pages"]["one"]["state"] == "mismatch"
    assert 0 in view._word_fill_mismatch_pages
    view._word_fill_check_status = {}
    view._word_fill_mismatch_pages.clear()
    status._load_word_fill_status(view, dependencies)
    assert view._word_fill_check_status["one"]["source"] == "TXT"
    assert 0 in view._word_fill_mismatch_pages
    sidecar.write_text(json.dumps({"version": 1, "pages": {
        "two": {"line_count": 5, "word_count": 3, "mismatch": True},
    }}), "utf-8")
    status._load_word_fill_status(view, dependencies)
    assert view._word_fill_check_status["two"]["state"] == "mismatch"
    assert view._word_fill_check_status["two"]["word_count"] == 3


def test_stale_status_only_when_line_count_changes():
    updates = []
    view = SimpleNamespace(
        project=SimpleNamespace(images=[Path("A.png")]),
        _word_fill_check_status={"A": {"state": "mismatch", "line_count": 4,
                                        "word_count": 2, "mismatch": True}},
        _word_fill_mismatch_pages={0},
        _persist_word_fill_status=lambda: updates.append("persist"),
    )
    status._refresh_word_fill_check_from_line_count(view, SimpleNamespace(), 0, 4, persist=True)
    assert view._word_fill_check_status["A"]["state"] == "mismatch" and updates == []
    status._refresh_word_fill_check_from_line_count(view, SimpleNamespace(), 0, 5, persist=True)
    assert view._word_fill_check_status["A"]["state"] == "stale"
    assert view._word_fill_check_status["A"]["mismatch"] is False
    assert 0 not in view._word_fill_mismatch_pages and updates == ["persist"]


def test_fill_status_summaries_and_unchecked_defaults():
    project = SimpleNamespace(images=[Path("one.png")])
    view = SimpleNamespace(project=project, _word_fill_check_status={})
    assert status._word_fill_status_text(view, SimpleNamespace(), 0) == "未核对"
    view._word_fill_check_status["one"] = {"state": "match", "line_count": 4, "word_count": 4}
    assert status._word_fill_status_text(view, SimpleNamespace(), 0) == "一致"
    view._word_fill_check_status["one"] = {"state": "mismatch", "line_count": 5, "word_count": 3}
    assert status._word_fill_status_text(view, SimpleNamespace(), 0) == "多 2"
    view._word_fill_check_status["one"]["state"] = "no_data"
    assert status._word_fill_status_text(view, SimpleNamespace(), 0) == "无资料"


def test_background_sort_never_autoscrolls_to_selected():
    calls = []
    rows = {"0": ("alpha",), "1": ("beta",)}
    order = list(rows)

    def set_children(parent, *iids):
        assert parent == "" and set(iids) == set(rows)
        calls.append(("reorder", iids))
        order[:] = iids

    tree = SimpleNamespace(
        item=lambda iid, key: rows[iid],
        get_children=lambda root: tuple(order),
        set_children=set_children,
        exists=lambda iid: True,
        see=lambda iid: calls.append(("see", iid)),
    )
    view = SimpleNamespace(
        page_list=tree, _page_list_sort_column="page", _page_list_sort_descending=False,
        current_index=1,
        _update_page_list_sort_headings=lambda: None,
        _schedule_page_cell_overlay_refresh=lambda: None,
        _center_page_list_iid=lambda iid: calls.append(("center", iid)),
    )
    from picture_capture.project.page_list_helpers import _sorted_page_list_rows

    deps = SimpleNamespace(_sorted_page_list_rows=_sorted_page_list_rows)
    page_index._apply_page_list_sort(view, deps)
    assert calls == []  # Unchanged order must not touch the Tk children.
    view._page_list_sort_descending = True
    page_index._apply_page_list_sort(view, deps)
    assert calls == [("reorder", ("1", "0"))] and order == ["1", "0"]
    page_index._apply_page_list_sort(view, deps)
    assert calls == [("reorder", ("1", "0"))]
    page_index._apply_page_list_sort(view, deps, ensure_current_visible=True)
    assert calls == [("reorder", ("1", "0")), ("see", "1"), ("center", "1")]
    assert rows == {"0": ("alpha",), "1": ("beta",)}


def test_bookmark_stems_ignores_empty_names():
    view = SimpleNamespace(settings=SimpleNamespace(page_bookmarks=["a", "", " ", "b"]))
    assert page_index._bookmark_stems(view, SimpleNamespace()) == {"a", "b"}


def test_section_count_unchanged_source_bounds_are_retained():
    original = [SimpleNamespace(top=10, bottom=75), SimpleNamespace(top=75, bottom=140)]
    written = []
    image = SimpleNamespace(size=(150, 160))
    geometry = SimpleNamespace(top=10, bottom=140)
    parent = SimpleNamespace(images=[Path("x.png")])
    view = SimpleNamespace(
        project=parent, current_index=0, current_page=parent.images[0], image=image,
        settings=SimpleNamespace(layout_transform="identity"),
        _get_cached_display_geometry=lambda: geometry,
        page_sections=[],
        _sort_entries_reading_order=lambda: None,
        _set_section_editing=lambda active: None,
        redraw=lambda: None,
        status_var=SimpleNamespace(set=lambda text: None),
    )
    deps = SimpleNamespace(
        read_page_sections=lambda _: original,
        Image=object(), normalize_page_rgb=object(),
        page_template_analysis_image=object(), derive_geometry=object(),
        PageSection=object(),
        effective_page_settings=lambda settings, size, index: settings,
        LayoutTransform=lambda kind: SimpleNamespace(kind=kind,
                                                       canonical_size=lambda s: s),
        write_page_sections=lambda path, sections, **kwargs: written.append((sections, kwargs)),
    )
    page_index._set_page_section_count(view, deps, 0, 2)
    assert len(written) == 1
    assert written[0][0] is original
    assert written[0][1]["canonical_width"] == 150
    assert written[0][1]["canonical_height"] == 160


def test_page_cell_visible_row_scanner_uses_injected_live_helper():
    calls = []
    tree = object()
    view = SimpleNamespace(page_list=tree)
    fake_deps = SimpleNamespace(visible_page_iids=lambda w: calls.append(w) or ["11", "12"])
    assert page_index._visible_page_list_iids(view, fake_deps) == ["11", "12"]
    assert calls == [tree]


def test_metadata_refresh_avoids_unchanged_row_writes_but_repairs_stale_mini():
    class Tree:
        def __init__(self, values):
            self.values = values
            self.writes = []
        def exists(self, iid):
            return iid == "0"
        def item(self, iid, option=None, **kwargs):
            if "values" in kwargs:
                self.values = tuple(kwargs["values"])
                self.writes.append(self.values)
            elif option == "values":
                return self.values
            else:
                raise AssertionError(option)

    main = Tree(("●", "page1", 0, 2, "一致", ""))
    mini = Tree(("●", "page1", 0, 99, "一致", ""))
    events = []
    view = SimpleNamespace(
        project=SimpleNamespace(images=[Path("page1.png")]),
        page_list=main, workspace_mini_page_list=mini,
        _page_list_sort_column="lined",
        _page_section_count_text=lambda i: "0",
        _page_metadata=lambda i: "2",
        _word_fill_status_text=lambda i: "一致",
        _page_illustration_count_text=lambda i: "",
        _bookmark_stems=lambda: {"page1"},
        _schedule_page_list_resort=lambda: events.append("resort"),
        _schedule_page_cell_overlay_refresh=lambda: events.append("paint"),
    )
    deps = SimpleNamespace(Path=Path)
    page_index._update_page_row(view, deps, 0)
    assert main.writes == []
    assert mini.writes == [("●", "page1", "0", "2", "一致", "")]
    assert events == ["paint"]
    page_index._update_page_row(view, deps, 0)
    assert main.writes == [] and len(mini.writes) == 1
    assert events == ["paint", "paint"]
    view._page_metadata = lambda i: "3"
    page_index._update_page_row(view, deps, 0)
    assert main.writes == [("●", "page1", "0", "3", "一致", "")]
    assert mini.writes[-1] == main.writes[-1] and len(mini.writes) == 2
    assert events == ["paint", "paint", "resort", "paint"]


def test_bulk_clear_preserves_first_changed_order_and_writes_once(tmp_path):
    pages = [tmp_path / f"page{i}.png" for i in range(5)]
    path = tmp_path / "fill.json"
    records = {pages[i].stem: {"state": "match", "line_count": 3, "word_count": 3}
               for i in (0, 2, 3, 4)}
    survivor = records["page3"].copy()
    events = []
    view = SimpleNamespace(
        project=SimpleNamespace(images=pages), page_list=object(),
        _word_fill_check_status=records, _word_fill_mismatch_pages={0, 1, 4},
        _word_fill_status_path=lambda: path,
        _update_page_row=lambda i: events.append(("row", i)),
        _schedule_page_cell_overlay_refresh=lambda: events.append(("paint",)),
    )
    deps = SimpleNamespace(json=json, os=__import__("os"))

    def persist():
        events.append(("persist",))
        status._persist_word_fill_status(view, deps)

    view._persist_word_fill_status = persist
    indices = [4, 1, 4, 0, -1, 99, "2"]
    status._clear_word_fill_checks_for_indices(view, deps, iter(indices), persist=True)
    assert events == [("persist",), ("row", 4), ("row", 1), ("row", 0), ("row", 2), ("paint",)]
    assert not view._word_fill_mismatch_pages
    assert view._word_fill_check_status == {"page3": survivor}
    assert json.loads(path.read_text(encoding="utf-8")) == {"version": 2, "pages": {"page3": survivor}}
    before = path.read_bytes()
    events.clear()
    status._clear_word_fill_checks_for_indices(view, deps, iter(indices), persist=True)
    assert events == [] and path.read_bytes() == before


def test_page_name_width_reuses_measurements_until_names_font_or_scaling_change():
    class Font:
        def __init__(self):
            self.size = 10
            self.calls = []
        def actual(self):
            return {"size": self.size, "family": "test"}
        def measure(self, text):
            self.calls.append(text)
            return len(text) * self.size

    body, header = Font(), Font()
    widths = {}
    scale = [1.0]
    events = []
    tree = SimpleNamespace(
        cget=lambda option: ("page", "lined") if option == "columns" else ("#all",),
        winfo_width=lambda: 500,
        column=lambda name, **kw: widths.update({name: kw}),
    )
    view = SimpleNamespace(
        project=SimpleNamespace(images=[Path("alpha.png"), Path("longer-name.png")]),
        page_list=tree,
        tk=SimpleNamespace(splitlist=lambda value: value, call=lambda *_: scale[0]),
        _page_list_heading_labels={"page": "页面", "lined": "画线"},
        _schedule_page_cell_overlay_refresh=lambda: events.append("paint"),
    )
    deps = SimpleNamespace(
        tk=SimpleNamespace(TclError=RuntimeError),
        font=SimpleNamespace(nametofont=lambda name: body if name == "TkDefaultFont" else header),
    )
    def fit():
        page_index._fit_page_list_columns(view, deps)

    fit()
    assert widths["page"]["width"] == 120
    assert body.calls == ["alpha", "longer-name"]
    fit()
    assert body.calls == ["alpha", "longer-name"]
    view.project.images[1] = Path("short.png")
    fit()
    assert widths["page"]["width"] == 60
    assert len(body.calls) == 4
    body.size = 20
    fit()
    assert widths["page"]["width"] == 110
    assert len(body.calls) == 6
    scale[0] = 2.0
    fit()
    assert len(body.calls) == 8
    header.size = 100
    fit()
    assert widths["page"]["width"] == 206
    assert len(body.calls) == 8
    view.project = None
    fit()
    assert widths["page"]["width"] == 206
    assert view._page_name_width_cache[0][0] == ()
    assert len(body.calls) == 8 and len(events) == 7


def test_sort_mirrors_complete_mini_order_without_background_scroll():
    import tkinter as tk
    from types import SimpleNamespace
    calls = []
    rows = {"0": ("alpha",), "1": ("beta",)}
    order = ["0", "1"]
    mini_order = ["0", "1"]

    def reorder(target, label, parent, *iids):
        assert parent == ""
        calls.append((label, iids))
        target[:] = iids

    tree = SimpleNamespace(get_children=lambda _root: tuple(order),
                           item=lambda iid, key: rows[iid],
                           set_children=lambda *a: reorder(order, "main", *a),
                           exists=lambda iid: iid in order,
                           see=lambda iid: calls.append(("main-see", iid)))
    mini = SimpleNamespace(get_children=lambda: tuple(mini_order),
                           set_children=lambda *a: reorder(mini_order, "mini", *a),
                           exists=lambda iid: iid in mini_order,
                           see=lambda iid: calls.append(("mini-see", iid)))
    view = SimpleNamespace(page_list=tree, workspace_mini_page_list=mini,
                           _page_list_sort_column="page", _page_list_sort_descending=True,
                           current_index=0, _update_page_list_sort_headings=lambda: None,
                           _schedule_page_cell_overlay_refresh=lambda: None,
                           _center_page_list_iid=lambda iid: calls.append(("center", iid)))
    deps = SimpleNamespace(tk=tk, _sorted_page_list_rows=lambda items, column, descending: sorted(
        items, key=lambda row: row[1][0], reverse=descending))
    page_index._apply_page_list_sort(view, deps)
    assert calls == [("main", ("1", "0")), ("mini", ("1", "0"))]
    calls.clear()
    page_index._apply_page_list_sort(view, deps)
    assert calls == []
    page_index._apply_page_list_sort(view, deps, ensure_current_visible=True)
    assert calls == [("mini-see", "0"), ("main-see", "0"), ("center", "0")]
    calls.clear()
    mini_order[:] = ["0", "stale"]
    page_index._apply_page_list_sort(view, deps)
    assert calls == [] and mini_order == ["0", "stale"]


def test_visible_status_overlay_reuses_only_current_semantic_labels():
    created, destroyed, selected, themed = [], [], [], []
    values = {str(i): {"lined": "8", "fill_status": "多 2"} for i in range(3)}
    bounds = {"0": (0, 20, 100, 20), "1": (0, 40, 100, 20)}
    visible = ["0", "1"]
    tree = SimpleNamespace(bbox=lambda iid, column: bounds.get(iid, ()),
                           set=lambda iid, column: values[iid][column])

    class Label:
        def __init__(self, master, **options):
            self.master, self.options = master, options
            self.bindings, self.placements, self.alive = {}, [], True
            created.append(self)
        def bind(self, sequence, callback):
            self.bindings[sequence] = callback
        def place(self, **kw):
            self.placements.append(kw)
        def lift(self):
            pass
        def winfo_exists(self):
            return self.alive
        def destroy(self):
            self.alive = False
            destroyed.append(self)

    app = SimpleNamespace(
        page_list=tree, project=object(), _word_fill_mismatch_pages={0, 1, 2},
        _visible_page_list_iids=lambda: list(visible),
        _select_page_from_lined_overlay=selected.append,
        _list_mousewheel=lambda event: None,
        _apply_current_appearance=themed.append,
    )
    deps = SimpleNamespace(tk=SimpleNamespace(Label=Label, TclError=RuntimeError),
                           _fill_status_cell_style=lambda text: ("red", "white") if text else None)
    app._clear_lined_cell_overlays = lambda: page_index._clear_lined_cell_overlays(app, deps)
    def refresh():
        page_index._refresh_lined_cell_overlays(app, deps)
    refresh()
    assert len(created) == 4
    first = app._page_fill_status_overlays[0]
    overlap = app._page_fill_status_overlays[1]
    for _ in range(200):
        refresh()
    assert len(created) == 4 and not destroyed
    assert len(overlap.placements) == 1
    assert len(overlap.bindings) == 2
    visible[:] = ["1", "2"]
    bounds["1"] = (0, 20, 100, 20)
    bounds["2"] = (0, 40, 100, 20)
    refresh()
    assert len(created) == 6 and len(destroyed) == 2
    assert not first.alive and app._page_fill_status_overlays[1] is overlap
    assert len(overlap.placements) == 2
    overlap.bindings["<Button-1>"](None)
    assert selected == [1]
    values["1"]["fill_status"] = "一致"
    refresh()
    assert not overlap.alive and len(created) == 7
    assert app._page_fill_status_overlays[1].options["text"] == "一致"
    # A hidden status column or externally destroyed widget must not leave
    # stale labels or route a click to another page.
    stale = app._page_fill_status_overlays[2]
    stale.destroy()
    refresh()
    assert app._page_fill_status_overlays[2] is not stale
    values["2"]["fill_status"] = ""
    refresh()
    assert set(app._page_fill_status_overlays) == {1}
    visible.clear()
    refresh()
    assert not app._page_lined_overlays and not app._page_fill_status_overlays
    assert all(not label.alive for label in created)
    assert themed and all(widget is tree for widget in themed)


@pytest.mark.parametrize("current,direction,bookmarks,expected,inspected", [
    (500, 1, {"501", "900", "499"}, 501, [501]),
    (500, -1, {"501", "499", "100"}, 499, [499]),
    (500, 1, {"500", "503"}, 503, [501, 502, 503]),
    (500, -1, {"500", "497"}, 497, [499, 498, 497]),
    (500, 0, {"501"}, 501, [501]),
    (500, 1, set(), None, []),
    (999, 1, {"0"}, None, []),
    (0, -1, {"999"}, None, []),
    (1002, -1, {"999"}, 999, [999]),
    (997, 1, {"0", "997"}, None, [998, 999]),
    (-1, 1, {"0"}, None, []),
])
def test_bookmark_jump_stops_at_nearest_project_page(current, direction, bookmarks,
                                                     expected, inspected):
    reads, loads, messages = [], [], []

    class Page:
        def __init__(self, index):
            self.index = index

        @property
        def stem(self):
            reads.append(self.index)
            return str(self.index)

    view = SimpleNamespace(
        project=SimpleNamespace(images=[Page(i) for i in range(1000)]),
        current_index=current,
        _bookmark_stems=lambda: bookmarks,
        _request_page_load=loads.append,
        status_var=SimpleNamespace(set=messages.append),
    )
    page_index.jump_to_bookmark(view, SimpleNamespace(), direction)
    assert reads == inspected
    assert loads == ([] if expected is None else [expected])
    assert messages == (
        ["当前页之前没有书签" if direction < 0 else "当前页之后没有书签"]
        if expected is None and current >= 0 else []
    )


@pytest.mark.parametrize("current", [True, False])
@pytest.mark.parametrize("count", [0, 2, 3])
def test_section_geometry_only_when_new_bounds_needed(tmp_path, current, count):
    from PIL import Image, ImageOps

    page = tmp_path / "page.png"
    exif = Image.Exif()
    exif[274] = 6
    with Image.new("RGB", (150, 160), "white") as source:
        source.save(page, exif=exif)
    original = [(10, 75), (75, 140)]
    calls, writes, effects = [], [], []

    def geometry(*args):
        calls.append("geometry")
        return SimpleNamespace(top=10, bottom=140)

    def template(image, *args):
        calls.append("template")
        return image

    with Image.open(page) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGB")
    try:
        settings = SimpleNamespace(layout_transform="rotate90")
        view = SimpleNamespace(
            project=SimpleNamespace(images=[page]), current_index=0 if current else -1,
            current_page=page if current else None, image=image, settings=settings,
            _get_cached_display_geometry=geometry,
            _sort_entries_reading_order=lambda: effects.append("sort"),
            _set_section_editing=lambda active: effects.append(("edit", active)),
            redraw=lambda: effects.append("redraw"),
            status_var=SimpleNamespace(set=effects.append),
            _request_page_load=lambda index, **kw: effects.append((index, kw)),
        )
        deps = SimpleNamespace(
            Image=Image, read_page_sections=lambda _: original,
            write_page_sections=lambda path, sections, **kw: writes.append((path, list(sections), kw)),
            PageSection=lambda top, bottom: (top, bottom),
            LayoutTransform=lambda kind: SimpleNamespace(kind=kind, canonical_size=lambda size: size[::-1]),
            normalize_page_rgb=lambda opened: ImageOps.exif_transpose(opened).convert("RGB"),
            page_template_analysis_image=template, derive_geometry=geometry,
            effective_page_settings=lambda *args: settings,
        )
        page_index._set_page_section_count(view, deps, 0, count)
        assert calls == ((["geometry"] if current else ["template", "geometry"]) if count == 3 else [])
        expected = [] if count == 0 else original if count == 2 else [(10, 53), (53, 97), (97, 140)]
        assert writes == [(page, expected, dict(canonical_width=150, canonical_height=160,
                                                layout_transform="rotate90"))]
        assert image.getpixel((0, 0)) == (255, 255, 255)
        if current:
            assert view.page_sections == expected
            assert effects[:3] == ["sort", ("edit", count > 0), "redraw"]
        else:
            assert view._pending_section_editor_index == (0 if count else None)
            assert effects == [(0, {"force": True})]
    finally:
        image.close()


@pytest.mark.parametrize("fault", [None, "settings", "template", "geometry", "write"])
@pytest.mark.parametrize("alias", [False, True])
def test_section_noncurrent_pixels_released_before_publication(tmp_path, fault, alias):
    from PIL import Image, ImageOps

    page = tmp_path / "page.png"
    with Image.new("RGB", (150, 160), "white") as source:
        source.save(page)
    owned = []
    writes = []
    loads = []
    settings = SimpleNamespace(layout_transform="identity")

    def fail(stage):
        if fault == stage:
            raise RuntimeError(stage)

    def normalize(opened):
        result = ImageOps.exif_transpose(opened).convert("RGB")
        owned.append(result)
        return result

    def effective(*args):
        fail("settings")
        return settings

    def template(image, *args):
        fail("template")
        if alias:
            return image
        result = image.copy()
        owned.append(result)
        return result

    def geometry(image, *args):
        assert image.getpixel((0, 0)) == (255, 255, 255)
        fail("geometry")
        return SimpleNamespace(top=10, bottom=140)

    def assert_closed():
        assert owned
        for image in owned:
            with pytest.raises(ValueError):
                image.getpixel((0, 0))

    def write(path, sections, **kwargs):
        assert_closed()
        fail("write")
        writes.append((path, list(sections), kwargs))

    with Image.new("RGB", (10, 10), "white") as active:
        view = SimpleNamespace(
            project=SimpleNamespace(images=[page]), current_index=-1,
            current_page=None, image=active, settings=settings,
            _request_page_load=lambda index, **kw: loads.append((index, kw)),
        )
        deps = SimpleNamespace(
            Image=Image, read_page_sections=lambda _: [],
            write_page_sections=write, PageSection=lambda a, b: (a, b),
            LayoutTransform=lambda kind: SimpleNamespace(kind=kind, canonical_size=lambda s: s),
            normalize_page_rgb=normalize, effective_page_settings=effective,
            page_template_analysis_image=template, derive_geometry=geometry,
        )
        try:
            if fault:
                with pytest.raises(RuntimeError, match=fault):
                    page_index._set_page_section_count(view, deps, 0, 3)
                assert not writes and not loads
            else:
                page_index._set_page_section_count(view, deps, 0, 3)
                assert writes == [(page, [(10, 53), (53, 97), (97, 140)],
                                   dict(canonical_width=150, canonical_height=160,
                                        layout_transform="identity"))]
                assert loads == [(0, {"force": True})]
            assert_closed()
            assert active.getpixel((0, 0)) == (255, 255, 255)
        finally:
            for image in owned:
                image.close()


def test_page_columns_are_content_sized_and_cache_tracks_actual_inputs():
    import tkinter as tk

    measurements = []
    widths = {}
    refreshes = []
    body = SimpleNamespace(size=10)
    body.actual = lambda: {"size": body.size}
    def measure(name):
        measurements.append(name)
        return len(name) * body.size
    body.measure = measure
    header = SimpleNamespace(measure=lambda text: len(text) * 8)
    font = SimpleNamespace(nametofont=lambda name: body if name == "TkDefaultFont" else header)
    tree = SimpleNamespace(
        cget=lambda key: ("page", "section") if key == "displaycolumns" else (),
        column=lambda column, **options: widths.update({column: options}),
        viewport_width=100,
    )
    interpreter = SimpleNamespace(scaling=1.0)
    interpreter.splitlist = lambda values: values
    interpreter.call = lambda *args: interpreter.scaling
    view = SimpleNamespace(
        project=SimpleNamespace(images=[Path("short.png"), Path("long-page-name.png")]),
        page_list=tree, tk=interpreter,
        _page_list_heading_labels={"page": "Page", "section": "Section"},
        _schedule_page_cell_overlay_refresh=lambda: refreshes.append(True),
    )
    deps = SimpleNamespace(tk=tk, font=font)
    page_index._fit_page_list_columns(view, deps)
    assert measurements == ["short", "long-page-name"]
    expected = {"page": {"width": 150, "anchor": "center", "stretch": False},
                "section": {"width": 62, "anchor": "center", "stretch": False}}
    assert widths == expected
    assert sum(column["width"] for column in widths.values()) > tree.viewport_width

    # A sidebar resize must neither stretch/squeeze content widths nor
    # remeasure every page name. Horizontal scrolling remains possible.
    tree.viewport_width = 1000
    page_index._fit_page_list_columns(view, deps)
    assert widths == expected
    assert len(measurements) == 2

    view.project.images = [Path("new-even-longer-page-name.png")]
    page_index._fit_page_list_columns(view, deps)
    assert measurements[-1] == "new-even-longer-page-name"
    assert widths["page"]["width"] == len("new-even-longer-page-name") * 10 + 10
    body.size = 12
    page_index._fit_page_list_columns(view, deps)
    assert widths["page"]["width"] == len("new-even-longer-page-name") * 12 + 10
    interpreter.scaling = 1.5
    page_index._fit_page_list_columns(view, deps)
    assert len(measurements) == 5
    assert len(refreshes) == 5


def test_native_offscreen_metadata_update_avoids_repaint_but_scroll_reveals_status(create_native_tk):
    import tkinter as tk
    from tkinter import ttk
    from picture_capture.ui.page_thumbnails import visible_page_iids

    root = create_native_tk()
    try:
        root.geometry("700x240")
        columns = ("bookmark", "page", "section", "lined", "fill_status", "illustrations")
        tree = ttk.Treeview(root, show="headings", columns=columns, height=5)
        for column in columns:
            tree.column(column, width=100)
        tree.pack(fill="both", expand=True)
        mini = ttk.Treeview(root, columns=columns)
        pages = [Path(f"page{i}.png") for i in range(100)]
        for i, page in enumerate(pages):
            for widget in (tree, mini):
                widget.insert("", "end", iid=str(i), values=("", page.stem, "", "", "", ""))
        _wait_for_native_page_tree(root, tree, "0")
        assert tree.winfo_ismapped() and tree.bbox("0") and not tree.bbox("99")
        paints = []
        view = SimpleNamespace(
            project=SimpleNamespace(images=pages),
            page_list=tree, workspace_mini_page_list=mini,
            _word_fill_mismatch_pages={99}, _page_list_sort_column=None,
            _page_section_count_text=lambda i: "2",
            _page_metadata=lambda i: "7",
            _word_fill_status_text=lambda i: "多 2",
            _page_illustration_count_text=lambda i: "",
            _bookmark_stems=lambda: set(),
            _schedule_page_cell_overlay_refresh=lambda: paints.append("paint"),
            _visible_page_list_iids=lambda: visible_page_iids(tree),
            _select_page_from_lined_overlay=lambda i: None,
            _list_mousewheel=lambda event: None,
            _apply_current_appearance=lambda widget: None,
        )
        deps = SimpleNamespace(Path=Path, tk=tk, ttk=ttk,
                               _fill_status_cell_style=shell._fill_status_cell_style)
        view._clear_lined_cell_overlays = lambda: page_index._clear_lined_cell_overlays(view, deps)

        # The authoritative row and its compact mirror still update.
        page_index._update_page_row(view, deps, 99)
        assert tree.set("99", "lined") == mini.set("99", "lined") == "7"
        assert tree.set("99", "fill_status") == mini.set("99", "fill_status") == "多 2"
        assert paints == []
        # Visible updates still schedule a repaint, even if row values match.
        page_index._update_page_row(view, deps, 0)
        assert paints == ["paint"]
        page_index._update_page_row(view, deps, 0)
        assert paints == ["paint", "paint"]

        # The existing scroll callback must repaint the latest status of
        # the previously offscreen row, not preserve a stale overlay.
        page_index._page_list_scroll(view, deps, "moveto", 1.0)
        root.update_idletasks()
        assert tree.bbox("99") and not tree.bbox("0")
        assert paints[-1] == "paint" and len(paints) == 3
        page_index._refresh_lined_cell_overlays(view, deps)
        assert view._page_lined_overlays[99].cget("text") == "7"
        assert view._page_fill_status_overlays[99].cget("text") == "多 2"
        assert 0 not in view._page_fill_status_overlays
    finally:
        root.destroy()


def _wait_for_native_page_tree(root, tree, iid):
    """Pump native window messages until the mapped tree has real geometry."""
    from time import monotonic, sleep

    root.deiconify()
    deadline = monotonic() + 5.0
    while True:
        root.update()
        if tree.winfo_ismapped() and tree.bbox(iid):
            return
        if monotonic() >= deadline:
            raise AssertionError("native page tree did not map and lay out within 5 seconds")
        sleep(0.005)


@pytest.mark.parametrize("rows", [0, 1, 5, 100])
@pytest.mark.parametrize("height", [90, 240, 800])
@pytest.mark.parametrize("scroll", [0.0, 0.5, 1.0])
def test_native_page_viewport_matches_dense_hit_tests(rows, height, scroll):
    """Each real Tk root gets a fresh process, as in ordinary launches.

    macOS Aqua crashed in root.update after many root create/destroy cycles
    in one long pytest process. Retain all 36 cases and every pixel oracle;
    isolate the native interpreter lifetime rather than retrying a crash.
    """
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--native-viewport",
         str(rows), str(height), str(scroll)],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode == 77 and sys.platform.startswith("linux"):
        pytest.skip(result.stderr.strip())
    assert result.returncode == 0, result.stdout + result.stderr


def _exercise_native_page_viewport(create_native_tk, rows, height, scroll):
    from tkinter import ttk
    from picture_capture.ui.page_list_grid import page_grid_segments
    from picture_capture.ui.page_thumbnails import visible_page_iids

    root = create_native_tk()
    try:
        root.geometry(f"700x{height}")
        tree = ttk.Treeview(root, columns=("page", "lined"), show="headings")
        tree.pack(fill="both", expand=True)
        for i in range(rows):
            tree.insert("", "end", iid=str(i), values=(i, i))
        if rows:
            _wait_for_native_page_tree(root, tree, "0")
        else:
            root.update()
        tree.yview_moveto(scroll)
        root.update_idletasks()
        h, w = tree.winfo_height(), tree.winfo_width()
        hits = [str(tree.identify_row(y) or "") for y in range(h)]
        expected_iids = list(dict.fromkeys(iid for iid in hits[::8] + hits[-1:] if iid))
        assert visible_page_iids(tree) == expected_iids
        expected = [(0, y - 1, w, 1) for y in range(1, h)
                    if hits[y - 1] and hits[y] != hits[y - 1]]
        if any(hits):
            top = next(y for y, iid in enumerate(hits) if iid)
            for column in ("page", "lined"):
                cell = tree.bbox(hits[top], column)
                if cell:
                    boundary = cell[0] + cell[2] - 1
                    if 0 < boundary < w:
                        expected.append((boundary, top, 1, h - top))
        assert page_grid_segments(tree) == expected
    finally:
        root.destroy()


def test_native_page_tree_waits_for_delayed_layout(create_native_tk):
    from tkinter import ttk

    root = create_native_tk()
    try:
        root.geometry("700x240")
        tree = ttk.Treeview(root, columns=("page",), show="headings")
        tree.insert("", "end", iid="0")
        root.after(40, lambda: tree.pack(fill="both", expand=True))
        root.update_idletasks()
        assert not tree.winfo_ismapped()
        _wait_for_native_page_tree(root, tree, "0")
        assert tree.winfo_ismapped() and tree.bbox("0")
    finally:
        root.destroy()


def test_native_short_page_list_avoids_blank_tail_queries(create_native_tk, monkeypatch):
    from tkinter import ttk
    from picture_capture.ui.page_list_grid import page_grid_segments
    from picture_capture.ui.page_thumbnails import visible_page_iids

    root = create_native_tk()
    try:
        root.geometry("700x800")
        tree = ttk.Treeview(root, columns=("page",), show="headings")
        tree.pack(fill="both", expand=True)
        for i in range(3):
            tree.insert("", "end", iid=str(i))
        _wait_for_native_page_tree(root, tree, "0")
        h, w = tree.winfo_height(), tree.winfo_width()
        hits = [str(tree.identify_row(y) or "") for y in range(h)]
        # Compare with actual native hit tests, not a platform-specific height.
        original = tree.identify_row
        queries = []

        def observe(y):
            queries.append(y)
            return original(y)

        monkeypatch.setattr(tree, "identify_row", observe)
        expected = [(0, y - 1, w, 1) for y in range(1, h)
                    if hits[y - 1] and hits[y] != hits[y - 1]]
        assert [segment for segment in page_grid_segments(tree) if segment[3] == 1] == expected
        tail = max(y for y, iid in enumerate(hits) if iid) + 1
        assert not any(y > tail + 8 for y in queries)
        queries.clear()
        assert visible_page_iids(tree) == list(dict.fromkeys(iid for iid in hits[::8] + hits[-1:] if iid))
        assert not any(tail + 8 < y < h - 1 for y in queries)
    finally:
        root.destroy()



if __name__ == "__main__":
    import sys
    import tkinter as tk

    assert len(sys.argv) == 5 and sys.argv[1] == "--native-viewport"

    def create():
        try:
            return tk.Tk()
        except tk.TclError as exc:
            message = str(exc).lower()
            if sys.platform.startswith("linux") and (
                "no display name and no $display environment variable" in message
                or "couldn't connect to display" in message
            ):
                print(exc, file=sys.stderr)
                raise SystemExit(77) from exc
            raise

    _exercise_native_page_viewport(create, int(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4]))
