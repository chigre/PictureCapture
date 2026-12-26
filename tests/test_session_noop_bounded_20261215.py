"""No-op session saves compare bounded regular-file contents only."""
import json
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from picture_capture.ui.controllers.session import SessionController


def _controller(path):
    app = SimpleNamespace(
        _session_path=path, _last_session={}, project=None,
        current_page=None, current_index=4,
        settings=SimpleNamespace(image_suffix=".png"),
        view_scale=1.0, appearance_preference="dark", section_expanded={},
    )
    return SessionController(app)


@pytest.mark.parametrize("extra", [False, True])
def test_unchanged_session_comparison_reads_only_expected_length(tmp_path, monkeypatch, extra):
    path = tmp_path / "session_state.json"
    controller = _controller(path)
    controller.save_state()
    rendered = path.read_text(encoding="utf-8")
    if extra:
        path.write_text(rendered + " " * 100000, encoding="utf-8")
    reads, replacements = [], []
    original_open, original_replace = Path.open, Path.replace

    class Reader:
        def __init__(self, stream):
            self.stream = stream
        def __enter__(self):
            self.stream.__enter__()
            return self
        def __exit__(self, *args):
            return self.stream.__exit__(*args)
        def read(self, size=-1):
            reads.append(size)
            return self.stream.read(size)

    def open_path(self, *args, **kwargs):
        stream = original_open(self, *args, **kwargs)
        mode = args[0] if args else kwargs.get("mode", "r")
        if self == path and mode == "r":
            return Reader(stream)
        return stream

    def replace(source, target):
        replacements.append(target)
        return original_replace(source, target)

    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "open", open_path)
        scoped.setattr(Path, "replace", replace)
        controller.save_state()
    assert reads == [len(rendered) + 1]
    assert replacements == ([path] if extra else [])
    assert path.read_text(encoding="utf-8") == rendered


@pytest.mark.parametrize("mode", [stat.S_IFLNK, stat.S_IFIFO])
def test_nonregular_session_does_not_enter_noop_read(tmp_path, monkeypatch, mode):
    path = tmp_path / "session_state.json"
    controller = _controller(path)
    controller.save_state()
    expected = path.read_bytes()
    original_lstat, original_open, original_replace = Path.lstat, Path.open, Path.replace
    replaced = []

    def lstat(self, *args, **kwargs):
        if self == path:
            return SimpleNamespace(st_mode=mode)
        return original_lstat(self, *args, **kwargs)

    def open_path(self, *args, **kwargs):
        if self == path:
            pytest.fail("nonregular destination must not be read for a no-op")
        return original_open(self, *args, **kwargs)

    def replace(source, target):
        replaced.append(target)
        return original_replace(source, target)

    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "lstat", lstat)
        scoped.setattr(Path, "open", open_path)
        scoped.setattr(Path, "replace", replace)
        controller.save_state()
    assert replaced == [path]
    assert path.read_bytes() == expected
    assert json.loads(expected) == controller.app._last_session
