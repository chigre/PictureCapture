from __future__ import annotations

import ast
import os

import pytest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

import picture_capture.ui.controllers.headword as headword_module
from picture_capture.models import AppSettings, Entry
from picture_capture.ui.controllers.headword import HeadwordController


ROOT = Path(__file__).resolve().parents[1]


class _Var:
    def __init__(self) -> None:
        self.values: list[str] = []

    def set(self, value: str) -> None:
        self.values.append(value)


class _SelectionApp:
    def __init__(self, root: Path) -> None:
        self.project = SimpleNamespace(root=root)
        self._batch_active = False
        self._word_fill_source_path: Path | None = None
        self._word_fill_source_signature = None
        self._word_fill_source_mapping = None
        self._word_fill_source_present_pages = None
        self.status_var = _Var()
        self.errors: list[tuple[str, Exception]] = []

    def show_error(self, title: str, exc: Exception) -> None:
        self.errors.append((title, exc))


def _controller(app) -> HeadwordController:
    return HeadwordController(
        app,
        parse_words_of_pages_text=lambda *_args, **_kwargs: {},
        fill_page_entries=lambda entries, words: (0, len(entries), len(words)),
    )


def test_headword_controller_has_no_reverse_dependency_on_app_module() -> None:
    path = ROOT / "src/picture_capture/ui/controllers/headword.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name != "picture_capture.app" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module not in {"app", "picture_capture.app"}


def test_select_headword_source_preserves_cached_mapping_for_unchanged_file(
    tmp_path, monkeypatch,
) -> None:
    source = tmp_path / "_WordsOfPages.txt"
    source.write_text("001\talpha\n", encoding="utf-8")
    app = _SelectionApp(tmp_path)
    controller = _controller(app)
    signature = controller._file_signature(source)
    cached_mapping = {"001": ["alpha"]}
    cached_present = {"001"}
    app._word_fill_source_path = source
    app._word_fill_source_signature = signature
    app._word_fill_source_mapping = cached_mapping
    app._word_fill_source_present_pages = cached_present
    monkeypatch.setattr(
        headword_module.filedialog, "askopenfilename", lambda **_kwargs: str(source),
    )

    controller.select_existing_headwords_file()

    assert app._word_fill_source_mapping is cached_mapping
    assert app._word_fill_source_present_pages is cached_present
    assert app._word_fill_source_signature == signature
    assert app.status_var.values[-1] == (
        "已选择词条文件：_WordsOfPages.txt（已缓存解析结果）；调整页面范围后点击[填充词条]。"
    )
    assert app.errors == []


def test_select_headword_source_invalidates_cache_when_signature_changes(
    tmp_path, monkeypatch,
) -> None:
    source = tmp_path / "new.txt"
    source.write_text("001\talpha\n", encoding="utf-8")
    app = _SelectionApp(tmp_path)
    app._word_fill_source_signature = ("old", 1, 1)
    app._word_fill_source_mapping = {"old": ["value"]}
    app._word_fill_source_present_pages = {"old"}
    monkeypatch.setattr(
        headword_module.filedialog, "askopenfilename", lambda **_kwargs: str(source),
    )

    _controller(app).select_existing_headwords_file()

    assert app._word_fill_source_path == source
    assert app._word_fill_source_mapping is None
    assert app._word_fill_source_present_pages is None
    assert app.status_var.values[-1] == (
        "已选择词条文件：new.txt；调整页面范围后点击[填充词条]。"
    )


class _FillApp:
    def __init__(self, root: Path, page: Path, source: Path) -> None:
        self.project = SimpleNamespace(root=root, images=[page])
        self.current_page = page
        self.current_index = 0
        self.image = object()
        self.settings = AppSettings()
        self._batch_active = False
        self._word_fill_source_path = source
        self._word_fill_source_signature = HeadwordController._file_signature(source)
        self._word_fill_source_mapping = None
        self._word_fill_source_present_pages = None
        self.status_var = _Var()
        self.batch_text_var = _Var()
        self.calls: list[tuple] = []
        self.errors: list[tuple[str, Exception]] = []
        self.batch = None
        self.fill_checks: list[tuple] = []

    def selected_page_indices(self) -> list[int]:
        return [0]

    def _flush_deferred_page_save(self) -> None:
        self.calls.append(("flush",))

    def _sync_entry_editor_texts(self) -> None:
        self.calls.append(("sync",))

    def save_pdic(self, *, silent: bool, sync_editors: bool) -> None:
        self.calls.append(("save_pdic", silent, sync_editors))

    def show_error(self, title: str, exc: Exception) -> None:
        self.errors.append((title, exc))

    def _start_batch_task(self, title, items, worker, done, **kwargs):
        self.batch = (title, list(items), worker, done, kwargs)
        return True

    def _record_word_fill_check(self, *args, **kwargs) -> None:
        self.fill_checks.append((args, kwargs))

    def _persist_word_fill_status(self) -> None:
        self.calls.append(("persist_fill_status",))

    def load_page(self, index: int, *, skip_current_save: bool = False) -> None:
        assert skip_current_save is True
        self.calls.append(("load_page", index))


def test_fill_headwords_keeps_parse_cache_local_until_done(tmp_path, monkeypatch) -> None:
    page = tmp_path / "001.png"
    Image.new("RGB", (80, 120), "white").save(page)
    source = tmp_path / "_WordsOfPages.txt"
    source.write_text("001\talpha\n", encoding="utf-8")
    app = _FillApp(tmp_path, page, source)
    entries = [Entry(word="", x=4, y=10)]
    writes: list[tuple] = []

    monkeypatch.setattr(headword_module, "read_pdic", lambda _path: entries)
    monkeypatch.setattr(
        headword_module,
        "sort_entries_reading_order",
        lambda rows, _geometry, _sections: rows,
    )
    monkeypatch.setattr(headword_module, "derive_nominal_geometry", lambda *_args: object())
    monkeypatch.setattr(headword_module, "read_page_sections", lambda _page: [])
    monkeypatch.setattr(
        headword_module,
        "write_pdic",
        lambda path, rows, width, pages: writes.append(
            (path, [row.word for row in rows], width, pages)
        ),
    )

    parse_calls: list[tuple[str, tuple[str, ...]]] = []

    def parse_source(text: str, stems: list[str], *, present_pages: set[str] | None = None):
        parse_calls.append((text, tuple(stems)))
        assert present_pages is not None
        present_pages.add("001")
        return {"001": ["alpha"]}

    def fill_rows(rows, words):
        rows[0].word = words[0]
        return 1, len(rows), len(words)

    controller = HeadwordController(
        app,
        parse_words_of_pages_text=parse_source,
        fill_page_entries=fill_rows,
    )
    controller.fill_existing_headwords()

    assert app.calls[:3] == [("flush",), ("sync",), ("save_pdic", True, False)]
    assert app.batch is not None
    title, items, worker, done, kwargs = app.batch
    assert title == "填充词条"
    assert items == [0]
    assert kwargs["foreground_page_edit"] is False
    assert app._word_fill_source_mapping is None
    assert app.batch_text_var.values[-1] == "填充词条：准备读取并解析词条文件 0/1"

    result = worker(0, 1, 1)

    assert result == {
        "index": 0,
        "filled": 1,
        "line_count": 1,
        "word_count": 1,
        "has_data": True,
        "mismatch": False,
    }
    assert len(parse_calls) == 1
    assert parse_calls[0][0].splitlines() == ["001\talpha"]
    assert parse_calls[0][1] == ("001",)
    assert app._word_fill_source_mapping is None
    assert writes and writes[0][1] == ["alpha"]

    done(1, 1, False, [result], None)

    assert app._word_fill_source_mapping == {"001": ["alpha"]}
    assert app._word_fill_source_present_pages == {"001"}
    assert len(app.fill_checks) == 1
    assert ("persist_fill_status",) in app.calls
    assert ("load_page", 0) in app.calls
    assert app.status_var.values[-1] == (
        "既有词条填充完成：1/1 页，填入 1 个词条；数量不一致 0 页"
        "（填充状态格淡红提示），无资料 0 页；来源：_WordsOfPages.txt"
    )
    assert app.errors == []


def test_headword_controller_wiring_preserves_app_compatibility_methods() -> None:
    app = (ROOT / "src/picture_capture/app.py").read_text(encoding="utf-8")
    controllers = (
        ROOT / "src/picture_capture/ui/controllers/__init__.py"
    ).read_text(encoding="utf-8")
    controller = (
        ROOT / "src/picture_capture/ui/controllers/headword.py"
    ).read_text(encoding="utf-8")

    imports = app[: app.index("class PictureCaptureApp")]
    assert "HeadwordController" in imports
    startup = (ROOT / "src/picture_capture/ui/main_app_initialization.py").read_text(encoding="utf-8")
    assert "_main_app_initialization.initialize_main_app(" in app
    assert "self.headword_controller = HeadwordController(" in startup
    assert startup.index("self.headword_controller = HeadwordController(") < startup.index("self._build_ui()")
    assert "def _headword_controller_for_call(" in app
    assert '"headword_controller", HeadwordController' in app
    assert "_controller_lifecycle.get_or_create_controller(" in app
    assert "def select_existing_headwords_file(self)" in app
    assert (
        "self._headword_controller_for_call().select_existing_headwords_file()" in app
    )
    assert "def fill_existing_headwords(self)" in app
    assert "self._headword_controller_for_call().fill_existing_headwords()" in app
    assert "from .headword import HeadwordController" in controllers
    assert '"HeadwordController"' in controllers
    assert "class HeadwordController" in controller

def _replace_headword_file_same_stamp(source):
    original = source.stat()
    replacement = source.with_suffix(".replacement")
    replacement.write_bytes(b"001\tbeta!\n")
    assert replacement.stat().st_size == original.st_size
    os.utime(replacement, ns=(original.st_atime_ns, original.st_mtime_ns))
    os.replace(replacement, source)
    assert source.stat().st_mtime_ns == original.st_mtime_ns


def test_reselect_same_size_and_mtime_replacement_invalidates_cached_mapping(tmp_path, monkeypatch):
    source = tmp_path / "words.txt"
    source.write_bytes(b"001\talpha\n")
    app = _SelectionApp(tmp_path)
    controller = _controller(app)
    app._word_fill_source_path = source
    app._word_fill_source_signature = controller._file_signature(source)
    app._word_fill_source_mapping = {"001": ["alpha"]}
    app._word_fill_source_present_pages = {"001"}
    _replace_headword_file_same_stamp(source)
    monkeypatch.setattr(headword_module.filedialog, "askopenfilename", lambda **_: str(source))
    controller.select_existing_headwords_file()
    assert app._word_fill_source_mapping is None
    assert app._word_fill_source_present_pages is None


@pytest.mark.parametrize("cached,change", [
    (True, "before_worker"), (False, "before_worker"), (False, "during_read"),
    (True, "removed"), (False, "removed"),
])
def test_headword_source_drift_stops_before_any_page_read_or_write(tmp_path, monkeypatch, cached, change):
    source = tmp_path / "words.txt"
    source.write_bytes(b"001\talpha\n")
    page = tmp_path / "001.png"
    app = _FillApp(tmp_path, page, source)
    if cached:
        app._word_fill_source_mapping = {"001": ["alpha"]}
        app._word_fill_source_present_pages = {"001"}

    def prohibited(*args, **kwargs):
        pytest.fail("unverified headword source must not touch the PDIC")

    monkeypatch.setattr(headword_module, "read_pdic", prohibited)
    monkeypatch.setattr(headword_module, "write_pdic", prohibited)
    real_read = headword_module.read_text_detected

    def read(path):
        result = real_read(path)
        if change == "during_read":
            _replace_headword_file_same_stamp(source)
        return result

    monkeypatch.setattr(headword_module, "read_text_detected", read)
    from picture_capture.proofreading.page_word_mapping import _parse_words_of_pages_text
    controller = HeadwordController(
        app, parse_words_of_pages_text=_parse_words_of_pages_text,
        fill_page_entries=prohibited,
    )
    controller.fill_existing_headwords()
    assert app.batch is not None
    if change == "before_worker":
        _replace_headword_file_same_stamp(source)
    elif change == "removed":
        source.unlink()
    _, _, worker, _, _ = app.batch
    if change == "removed":
        with pytest.raises(OSError):
            worker(0, 1, 1)
    else:
        with pytest.raises(RuntimeError, match="词条文件.*已变化"):
            worker(0, 1, 1)
    assert not page.with_suffix(".pdic").exists()

@pytest.mark.parametrize("current", [0, 1])
@pytest.mark.parametrize("late_write_failure", [False, True])
def test_fill_reconciles_confirmed_pages_after_later_failure(tmp_path, monkeypatch, current, late_write_failure):
    from picture_capture.proofreading.page_word_mapping import (
        _parse_words_of_pages_text, _fill_page_entries,
    )

    pages = [tmp_path / f"{i:03d}.png" for i in (1, 2)]
    source = tmp_path / "words.txt"
    source.write_text("001\talpha\n002\tbeta\n", encoding="utf-8")
    app = _FillApp(tmp_path, pages[current], source)
    app.project.images = pages
    app.current_index = current
    app.selected_page_indices = lambda: [0, 1]
    real_writer = headword_module.write_pdic
    for i, page in enumerate(pages):
        with Image.new("RGB", (80, 120), "white") as image:
            image.save(page)
        real_writer(headword_module.pdic_path(page), [Entry(word="old", x=4, y=10)],
                    80, (page.stem, "@", "@"))
    monkeypatch.setattr(headword_module, "derive_nominal_geometry", lambda *_: object())
    monkeypatch.setattr(headword_module, "read_page_sections", lambda _: [])
    monkeypatch.setattr(headword_module, "sort_entries_reading_order", lambda rows, *_: rows)

    def writer(path, entries, width, meta):
        if path.stem == "002" and not late_write_failure:
            raise OSError("before publication")
        real_writer(path, entries, width, meta)
        if path.stem == "002":
            raise OSError("after publication")

    monkeypatch.setattr(headword_module, "write_pdic", writer)
    reloaded = []

    def reload(index, *, skip_current_save):
        assert skip_current_save
        assert app._batch_reload_required_page == pages[index]
        reloaded.append(headword_module.read_pdic(headword_module.pdic_path(pages[index]))[0].word)
        app._batch_reload_required_page = None

    app.load_page = reload
    controller = HeadwordController(
        app, parse_words_of_pages_text=_parse_words_of_pages_text, fill_page_entries=_fill_page_entries,
    )
    controller.fill_existing_headwords()
    _, _, worker, done, _ = app.batch
    first = worker(0, 1, 2)
    with pytest.raises(OSError) as failure:
        worker(1, 2, 2)
    done(1, 2, True, [first], (failure.value, "worker failure"))
    assert app._word_fill_source_mapping is None
    assert len(app.fill_checks) == 1 and app.fill_checks[0][0][0] == 0
    assert ("persist_fill_status",) in app.calls
    expected = ["alpha", "beta" if late_write_failure else "old"]
    assert reloaded == [expected[current]]
    assert [headword_module.read_pdic(headword_module.pdic_path(p))[0].word for p in pages] == expected
    assert "已确认完成 1/2 页" in app.status_var.values[-1]
    assert app._batch_reload_required_page is None
