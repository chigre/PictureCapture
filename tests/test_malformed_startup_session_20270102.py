"""Corrupt convenience-session fields must not prevent opening a dictionary."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

from picture_capture.ui.controllers.session import SessionController
from picture_capture.ui.startup_page_target import startup_page_index


class Var:
    def __init__(self, value):
        self.value = value

    def set(self, value):
        self.value = value


@pytest.mark.parametrize('invalid', [[], {}, 17, None])
def test_invalid_range_keeps_current_mode_and_restores_project(tmp_path, invalid):
    path = tmp_path / 'session_state.json'
    path.write_text(json.dumps({'last_project': str(tmp_path),
                               'page_range': invalid,
                               'view_zoom_percent': 'NaN'}), encoding='utf-8')
    received = []
    app = SimpleNamespace(_session_path=path, project=None,
                          page_range_var=Var('current'), page_range_spec_var=Var(''),
                          status_var=Var(''), _load_project=lambda root, **kw: received.append((root, kw)))
    controller = SessionController(app)
    app._last_session = controller.read_state()
    controller.restore_last_session()
    assert app.page_range_var.value == 'current'
    assert received == [(tmp_path, {'requested_suffix': None, 'target_page': None,
                                    'target_index': None, 'target_view_scale': None})]


@pytest.mark.parametrize('error', [RuntimeError('unknown home'), OSError('unavailable home')])
def test_invalid_saved_project_path_restores_workspace(tmp_path, monkeypatch, error):
    saved = '~picturecapture_no_such_user/folder'
    path = tmp_path / 'session_state.json'
    path.write_text(json.dumps({'last_project': saved}), encoding='utf-8')
    calls = []
    app = SimpleNamespace(_session_path=path, project=None, status_var=Var(''),
                          _restore_workspace_layout=lambda: calls.append('layout'),
                          _load_project=lambda *a, **kw: pytest.fail('invalid project must not load'))
    controller = SessionController(app)
    app._last_session = controller.read_state()
    original = Path.expanduser

    def expanduser(value):
        if str(value) == str(Path(saved)):
            raise error
        return original(value)

    monkeypatch.setattr(Path, 'expanduser', expanduser)
    controller.restore_last_session()
    assert calls == ['layout']
    assert app.status_var.value


@pytest.mark.parametrize('zoom,expected', [(10**500, None), ('Infinity', None),
                                            ('-Infinity', None), (80, .8), (140, 1.4),
                                            ('500', 3.0), ('1', .08)])
def test_zoom_failure_keeps_valid_range_and_project_target(tmp_path, zoom, expected):
    path = tmp_path / 'session_state.json'
    path.write_text(json.dumps({'last_project': str(tmp_path), 'page_range': 'specified',
                                'page_range_spec': '2-4', 'view_zoom_percent': zoom,
                                'last_page': 'second.png', 'last_page_index': 1}), encoding='utf-8')
    received = []
    app = SimpleNamespace(_session_path=path, project=None,
                          page_range_var=Var('current'), page_range_spec_var=Var(''),
                          status_var=Var(''), _load_project=lambda root, **kw: received.append((root, kw)))
    controller = SessionController(app)
    app._last_session = controller.read_state()
    controller.restore_last_session()
    assert app.page_range_var.value == 'specified'
    assert app.page_range_spec_var.value == '2-4'
    assert received == [(tmp_path, {'requested_suffix': None, 'target_page': 'second.png',
                                   'target_index': 1, 'target_view_scale': expected})]


@pytest.mark.parametrize('value', ['1e999', '-1e999'])
def test_overflowing_saved_index_uses_page_zero_unless_name_matches(value):
    index = json.loads(value)
    pages = [Path('first.png'), Path('second.png')]
    assert startup_page_index(pages, 'missing.png', index) == 0
    assert startup_page_index(pages, 'second.png', index) == 1


def test_saved_session_malformed_workspace_still_opens_real_project(tmp_path):
    # Fresh interpreter exercises real constructor, saved session reader and
    # asynchronous native project delivery without contaminating other Tk tests.
    env = {**os.environ, **dict.fromkeys(('HOME', 'USERPROFILE', 'APPDATA',
                                        'LOCALAPPDATA', 'XDG_CONFIG_HOME',
                                        'XDG_DATA_HOME', 'XDG_CACHE_HOME'), str(tmp_path))}
    result = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path)],
                            env=env, capture_output=True, text=True, timeout=30)
    if result.returncode == 77 and sys.platform.startswith('linux'):
        pytest.skip(result.stderr.strip())
    assert result.returncode == 0, result.stdout + result.stderr


def _exercise(root):
    from PIL import Image
    from picture_capture import __version__
    from picture_capture.bootstrap.application import build_application
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path
    from picture_capture.runtime.environment import user_config_root

    project = root / 'dictionary'
    project.mkdir()
    scans = [project / 'first.png', project / 'second.png']
    for page in scans:
        with Image.new('RGB', (640, 460), 'white') as image:
            image.save(page)
    project = project.resolve()
    scans = [page.resolve() for page in scans]
    original = [page.read_bytes() for page in scans]
    ensure_project_storage(project, __version__)
    AppSettings(columns=1, column_width=500).to_json(settings_path(project))
    expected_entries = [('啁𠯩', 80, 76), ('第二', 85, 182)]
    assert write_pdic(pdic_path(scans[0]), [Entry(*entry) for entry in expected_entries],
                      640, ('first', '@', 'second'))
    config = user_config_root()
    config.mkdir(parents=True, exist_ok=True)
    # 1e999 is syntactically valid JSON; Python parses it as positive infinity.
    (config / 'session_state.json').write_text(
        json.dumps({'last_project': str(project), 'last_page': 'missing.png',
                    'workspace_mode': [], 'page_range': {},
                    'view_zoom_percent': 'NaN'})[:-1] + ', "last_page_index": 1e999}',
        encoding='utf-8',
    )
    try:
        app = build_application().PictureCaptureApp()
    except tk.TclError as error:
        if sys.platform.startswith('linux') and ('no display name' in str(error).lower()
                                                or "couldn't connect to display" in str(error).lower()):
            print(error, file=sys.stderr)
            return 77
        raise
    errors = []
    app.report_callback_exception = lambda *error: errors.append(error)
    try:
        deadline = monotonic() + 12.0
        while monotonic() < deadline and not errors:
            app.update()
            if app.project is not None and app.current_page is not None and app.image is not None:
                break
            sleep(.01)
        assert not errors, errors
        assert app.workspace_mode == '最大'
        assert app.project is not None and app.project.root == project
        assert app.current_page == scans[0]
        assert app.current_index == 0
        assert app.page_range_var.get() == 'current'
        assert [(e.word, e.x, e.y) for e in app.entries] == expected_entries
        assert [page.read_bytes() for page in scans] == original
        app.on_close()
        assert [(e.word, e.x, e.y) for e in read_pdic(pdic_path(scans[0]))] == expected_entries
        assert [page.read_bytes() for page in scans] == original
    except BaseException:
        app.destroy()
        raise
    return 0


if __name__ == '__main__':
    raise SystemExit(_exercise(Path(sys.argv[1])))
