"""SECTION drafts must survive unconfirmed writes and route changes."""
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
import pytest

from picture_capture.persistence import page_sections as owner
from picture_capture.ui import section_draft


def fixture(root):
    image = root / "scan.png"
    with Image.new("RGB", (120, 200), "white") as scan:
        scan.save(image)
    old = [owner.PageSection(0, 70)]
    new = [owner.PageSection(10, 100)]
    target = owner.write_page_sections(image, old)
    return image, target, new


@pytest.mark.parametrize("fault", ["noop", "changed", "missing"])
def test_unconfirmed_replace_is_not_success(tmp_path, monkeypatch, fault):
    image, target, new = fixture(tmp_path)
    original = target.read_bytes()
    native = owner.os.replace
    def replace(source, destination):
        if fault == "noop":
            return
        native(source, destination)
        if fault == "changed":
            target.write_bytes(b"foreign version")
        else:
            target.unlink()
    monkeypatch.setattr(owner.os, "replace", replace)
    with pytest.raises(RuntimeError, match="SECTION"):
        owner.write_page_sections(image, new)
    if fault == "noop":
        assert target.read_bytes() == original
    elif fault == "changed":
        assert target.read_bytes() == b"foreign version"
    else:
        assert not target.exists()
    assert not list(target.parent.glob(f".{target.name}.*.tmp"))


def test_noop_unlink_keeps_existing_section_and_reports_failure(tmp_path, monkeypatch):
    image, target, _ = fixture(tmp_path)
    before = target.read_bytes()
    native = Path.unlink
    def unlink(path, *args, **kwargs):
        if path != target:
            native(path, *args, **kwargs)
    monkeypatch.setattr(Path, "unlink", unlink)
    with pytest.raises(RuntimeError, match="SECTION"):
        owner.write_page_sections(image, [])
    assert target.read_bytes() == before


def test_unverified_stage_never_replaces_original(tmp_path, monkeypatch):
    image, target, new = fixture(tmp_path)
    before = target.read_bytes()
    native = owner.os.fsync
    def fsync(fd):
        native(fd)
        stage, = target.parent.glob(f".{target.name}.*.tmp")
        stage.write_bytes(b"damaged staging bytes")
    monkeypatch.setattr(owner.os, "fsync", fsync)
    with pytest.raises(RuntimeError, match="SECTION"):
        owner.write_page_sections(image, new)
    assert target.read_bytes() == before
    assert not list(target.parent.glob(f".{target.name}.*.tmp"))


def test_route_change_during_stage_preserves_original(tmp_path, monkeypatch):
    image, target, new = fixture(tmp_path)
    before = target.read_bytes()
    other = tmp_path / "other" / target.name
    native = owner.os.fsync
    def fsync(fd):
        native(fd)
        monkeypatch.setattr(owner, "page_sections_path_for_image", lambda _: other)
    monkeypatch.setattr(owner.os, "fsync", fsync)
    with pytest.raises(owner.SectionPublishConflict, match="SECTION"):
        owner.write_page_sections(image, new)
    assert target.read_bytes() == before and not other.exists()
    assert not list(target.parent.glob(f".{target.name}.*.tmp"))


@pytest.mark.parametrize("foreign", [False, True])
def test_failed_draft_blocks_transition_until_verified_retry(tmp_path, monkeypatch, foreign):
    image, target, new = fixture(tmp_path)
    before = target.read_bytes()
    calls, messages = [], []
    app = SimpleNamespace(current_page=image, image=object(),
                          _sort_entries_reading_order=lambda: calls.append("sort"),
                          status_var=SimpleNamespace(set=messages.append))
    app._persist_current_page_sections = lambda: owner.write_page_sections(
        image, new, retry=app._section_publish_retry)
    with monkeypatch.context() as patch:
        patch.setattr(owner.os, "replace", lambda *args: None)
        with pytest.raises(RuntimeError, match="SECTION"):
            section_draft.persist_sections(app)
        assert not section_draft.ready_for_transition(app)
    assert app._pending_section_page == image and not calls and messages
    assert target.read_bytes() == before
    if foreign:
        target.write_bytes(b"external change")
        assert not section_draft.ready_for_transition(app)
        assert target.read_bytes() == b"external change"
        assert app._pending_section_page == image and not calls
    else:
        assert section_draft.ready_for_transition(app)
        assert app._pending_section_page is None and calls == ["sort"]
        assert target.read_bytes() != before


def test_migrated_zero_preserves_fallback_and_publishes_empty_record(tmp_path, monkeypatch):
    image, target, _ = fixture(tmp_path)
    historical = tmp_path / "historical.json"
    historical.write_bytes(target.read_bytes())
    target.unlink()
    before = historical.read_bytes()
    monkeypatch.setattr(owner, "migrated_page_sections_path_for_image", lambda _: historical)
    with monkeypatch.context() as patch:
        patch.setattr(owner.os, "replace", lambda *args: None)
        with pytest.raises(RuntimeError, match="SECTION"):
            owner.write_page_sections(image, [])
    assert not target.exists() and historical.read_bytes() == before
    owner.write_page_sections(image, [])
    assert b'"sections": []' in target.read_bytes()
    assert historical.read_bytes() == before
