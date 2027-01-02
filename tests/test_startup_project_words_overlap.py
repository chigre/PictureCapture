"""Native startup word reads overlap page preparation without partial adoption."""
from threading import Event
from types import SimpleNamespace

import pytest
from PIL import Image

from picture_capture import models
from picture_capture.models import ProjectState, AppSettings
from picture_capture.ui.startup_project_words import prepare_restore_words
from picture_capture.persistence.project_storage import settings_path


@pytest.fixture
def allow_small_overlap(monkeypatch):
    from picture_capture.project import state_opening
    monkeypatch.setattr(state_opening, "_MIN_OVERLAP_WORD_BYTES", 0)


def fixture(root):
    with Image.new("RGB", (32, 48), "white") as image:
        image.save(root / "001.png")
    (root / "wordslist.txt").write_text("甲\n乙\n甲\n'comment\n", encoding="utf-8")
    path = settings_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    AppSettings().to_json(path)


def test_native_words_overlap_and_adopt_exact_list(tmp_path, monkeypatch, allow_small_overlap):
    fixture(tmp_path)
    expected = ProjectState.open(tmp_path)
    started, release = Event(), Event()
    original = models.read_noncomment_lines

    def blocked(path):
        started.set()
        assert release.wait(5), "page preparation never released the independent reader"
        return original(path)

    monkeypatch.setattr(models, "read_noncomment_lines", blocked)
    with prepare_restore_words(ProjectState, tmp_path, overlap=True) as (project, finish):
        try:
            assert started.wait(5)
            assert project.images == expected.images
            assert project.settings == expected.settings
            assert project.words == []
            with Image.open(project.images[0]) as image:
                assert image.getpixel((0, 0)) == (255, 255, 255)
        finally:
            release.set()
        assert finish() == set(expected.words)
        assert project.words == expected.words


def test_reference_error_cannot_become_a_successful_restore(tmp_path, monkeypatch, allow_small_overlap):
    fixture(tmp_path)
    def failed(_path):
        raise OSError("reference read failed")
    monkeypatch.setattr(models, "read_noncomment_lines", failed)
    with pytest.raises(OSError, match="reference read failed"):
        with prepare_restore_words(ProjectState, tmp_path, overlap=True) as (project, finish):
            assert project.words == []
            finish()


def test_injected_opener_keeps_original_api_and_serial_result(tmp_path, monkeypatch):
    result = SimpleNamespace(words=["甲", "甲", "乙"])
    calls = []
    monkeypatch.setattr(ProjectState, "open", lambda root: calls.append(root) or result)
    with prepare_restore_words(ProjectState, tmp_path, overlap=True) as (project, finish):
        assert project is result
        assert finish() == {"甲", "乙"}
    assert calls == [tmp_path]


def test_serial_template_can_change_words_before_completion(tmp_path):
    fixture(tmp_path)
    with prepare_restore_words(ProjectState, tmp_path, overlap=False) as (project, finish):
        project.words = ["replacement"]
        assert finish() == {"replacement"}


def test_small_reference_list_keeps_serial_restore(tmp_path, monkeypatch):
    fixture(tmp_path)
    from concurrent.futures import ThreadPoolExecutor
    def unexpected(*args, **kwargs):
        pytest.fail("small wordlist must not start an additional worker")
    monkeypatch.setattr(ThreadPoolExecutor, "__init__", unexpected)
    with prepare_restore_words(ProjectState, tmp_path, overlap=True) as (project, finish):
        assert project.words == ["甲", "乙", "甲"]
        assert finish() == {"甲", "乙"}
