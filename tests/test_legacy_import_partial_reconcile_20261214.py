"""Reconcile legacy import after a confirmed or uncertain PDIC write."""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from picture_capture.io.formats import read_pdic, write_pdic, write_text_atomic
from picture_capture.models import Entry
from picture_capture.text.encoding import read_text_detected
from picture_capture.ui.lexicon_compare_workflow import import_legacy_words


@pytest.mark.parametrize("rich", [False, True])
@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize("current", [0, 1, 2])
@pytest.mark.parametrize("refuse_reload", [False, True])
def test_partial_legacy_import_preserves_confirmed_disk_and_fences_canvas(
    tmp_path, rich, late, current, refuse_reload,
):
    pages = [tmp_path / f"{i:03}.png" for i in range(1, 4)]
    def target(page):
        return page.with_suffix(".pdic")
    for page in pages:
        with Image.new("RGB", (100, 120), "white") as im:
            im.save(page)
        write_pdic(target(page), [Entry("old", 10, 20)], 100, (page.stem, "@", "@"))
    legacy = tmp_path / "_WordsOfPages.txt"
    rows = [
        f"new{i}#10#20#0.1#0.2#{page.stem}#@#@"
        if rich else f"new{i}" for i, page in enumerate(pages)
    ]
    legacy.write_text("\n".join(rows) + "\n", encoding="utf-8")

    def guarded_write(writer):
        def write(path, *args, **kwargs):
            if path.stem == "002" and not late:
                raise OSError("before write")
            result = writer(path, *args, **kwargs)
            if path.stem == "002":
                raise OSError("after write")
            return result
        return write

    deps = NS(words_of_pages_default_path=lambda _: legacy, filedialog=NS(),
        Path=Path, read_text_detected=read_text_detected, pdic_path=target,
        read_pdic=read_pdic, Image=Image,
        write_text_atomic=guarded_write(write_text_atomic),
        write_pdic=guarded_write(write_pdic))
    statuses, reloads, captured = [], [], []
    app = NS(project=NS(root=tmp_path, images=pages), _batch_active=False,
        current_index=current, current_page=pages[current],
        _batch_reload_required_page=None, status_var=NS(set=statuses.append))

    def start(title, items, worker, done, **kwargs):
        captured.extend([items, worker, done])
        return True

    def reload(index, *, skip_current_save):
        assert skip_current_save and app._batch_reload_required_page == pages[index]
        reloads.append(index)
        if refuse_reload:
            return False
        app._batch_reload_required_page = None
        return True

    app._start_batch_task = start
    app.load_page = reload
    assert import_legacy_words(app, deps)
    items, worker, done = captured
    parsed = worker(items[0], 1, len(items))
    first = worker(items[1], 2, len(items))
    with pytest.raises(OSError) as exc:
        worker(items[2], 3, len(items))
    done(2, len(items), False, [parsed, first], (exc.value, "injected failure"))
    assert [read_pdic(target(page))[0].word for page in pages] == [
        "new0", "new1" if late else "old", "old"]
    assert reloads == ([current] if current in (0, 1) else [])
    assert app._batch_reload_required_page == (
        pages[current] if current in (0, 1) and refuse_reload else None)
    if current in (0, 1) and refuse_reload:
        assert not statuses
    else:
        assert "已确认写入 1 页" in statuses[-1]

@pytest.mark.parametrize("marker_kind", ["absent", "file", "directory", "unreadable", "dangling"])
def test_rich_import_respects_unresolved_pdic_transaction(tmp_path, monkeypatch, marker_kind):
    page = tmp_path / "001.png"
    target = page.with_suffix(".pdic")
    target.write_bytes(b"previous authoritative bytes")
    legacy = tmp_path / "_WordsOfPages.txt"
    row = "new#10#20#0.1#0.2#001#@#@"
    legacy.write_text(row + "\n", encoding="utf-8")
    marker = target.with_name(f".{target.name}.r3-inflight.json")
    if marker_kind == "file":
        marker.write_bytes(b"pending")
    elif marker_kind == "directory":
        marker.mkdir()
    real_lstat = Path.lstat

    def lstat(path, *args, **kwargs):
        if path == marker:
            if marker_kind == "unreadable":
                raise PermissionError("cannot inspect journal")
            if marker_kind == "dangling":
                # Exercise lstat semantics without needing Windows symlink privileges.
                return NS(st_mode=0o120777)
        return real_lstat(path, *args, **kwargs)

    deps = NS(words_of_pages_default_path=lambda _: legacy, filedialog=NS(),
        Path=Path, read_text_detected=read_text_detected, pdic_path=lambda _: target,
        read_pdic=read_pdic, Image=Image, write_text_atomic=write_text_atomic,
        write_pdic=write_pdic)
    captured = []
    app = NS(project=NS(root=tmp_path, images=[page]), _batch_active=False)

    def start(title, items, worker, done, **kwargs):
        captured.extend([items, worker])
        return True

    app._start_batch_task = start
    assert import_legacy_words(app, deps)
    items, worker = captured
    worker(items[0], 1, len(items))
    monkeypatch.setattr(Path, "lstat", lstat)
    if marker_kind == "absent":
        assert worker(items[1], 2, len(items))["changed"]
        assert target.read_text(encoding="utf-8") == row + "\n"
    else:
        with pytest.raises((RuntimeError, PermissionError)):
            worker(items[1], 2, len(items))
        assert target.read_bytes() == b"previous authoritative bytes"
