from types import SimpleNamespace

import pytest
from PIL import Image

from picture_capture.geometry.layout_transform import LayoutTransform
from picture_capture.persistence import page_sections
from picture_capture.persistence.page_sections import PageSection, write_page_sections
from picture_capture.persistence.project_storage import migrate_legacy_project
from picture_capture.ui.main_pdic_persistence import _persist_current_page_sections
from picture_capture.ui.section_draft import persist_sections, ready_for_transition


@pytest.mark.parametrize("after_replace", [False, True])
@pytest.mark.parametrize("diverged", [False, True])
@pytest.mark.parametrize("delete", [False, True])
def test_failed_section_publish_retry(tmp_path, monkeypatch, after_replace, diverged, delete):
    page = tmp_path / "page.png"
    image = Image.new("RGB", (30, 30))
    image.save(page)
    path = write_page_sections(page, [PageSection(1, 2)])
    draft = [] if delete else [PageSection(3, 4)]
    deps = {"LayoutTransform": LayoutTransform, "write_page_sections": write_page_sections}
    statuses = []
    app = SimpleNamespace(
        current_page=page, image=image, page_sections=draft, settings=SimpleNamespace(),
        _sort_entries_reading_order=lambda: None, status_var=SimpleNamespace(set=statuses.append),
    )
    app._persist_current_page_sections = lambda: _persist_current_page_sections(app, deps=deps)
    operation = type(path).unlink if delete else page_sections.os.replace

    def failed(*args, **kwargs):
        if after_replace:
            operation(*args, **kwargs)
        raise OSError("injected publication error")

    target, name = (type(path), "unlink") if delete else (page_sections.os, "replace")
    # Only fault the canonical unlink, not staging cleanup.
    def fail_unlink(candidate, *args, **kwargs):
        if candidate == path:
            return failed(candidate, *args, **kwargs)
        return operation(candidate, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(target, name, fail_unlink if delete else failed)
        with pytest.raises(OSError, match="injected publication error"):
            persist_sections(app)
    assert app._pending_section_page == page
    if diverged:
        write_page_sections(page, [PageSection(7, 8)])
        newer = path.read_bytes()
        assert not ready_for_transition(app)
        assert "其他写入" in statuses[-1]
        assert app._pending_section_page == page and app.page_sections is draft
        assert path.read_bytes() == newer
    else:
        if after_replace:
            # An already-published target must not call replace or unlink again.
            monkeypatch.setattr(target, name, fail_unlink if delete else failed)
        assert ready_for_transition(app)
        assert app._pending_section_page is None
        assert not hasattr(app, "_section_publish_retry")
        assert page_sections.read_page_sections(page) == draft


def test_migrated_empty_retry_creates_canonical_record(tmp_path, monkeypatch):
    page = tmp_path / "page.png"
    Image.new("RGB", (30, 30)).save(page)
    old = [PageSection(1, 2)]
    write_page_sections(page, old)
    migrate_legacy_project(tmp_path, "test")
    canonical = page_sections.page_sections_path_for_image(page)
    assert page_sections.read_page_sections(page) == old
    retry = page_sections.SectionPublishRetry()
    with monkeypatch.context() as patch:
        def fail(*args):
            raise OSError("before canonical replace")
        patch.setattr(page_sections.os, "replace", fail)
        with pytest.raises(OSError, match="before canonical replace"):
            write_page_sections(page, [], retry=retry)
    assert not canonical.exists()
    write_page_sections(page, [], retry=retry)
    content = canonical.read_bytes()
    assert b'"sections": []' in content
    assert page_sections.read_page_sections(page) == []


def test_retry_does_not_mask_newer_migrated_fallback(tmp_path, monkeypatch):
    page = tmp_path / "page.png"
    Image.new("RGB", (30, 30)).save(page)
    write_page_sections(page, [PageSection(1, 2)])
    migrate_legacy_project(tmp_path, "test")
    canonical = page_sections.page_sections_path_for_image(page)
    fallback = page_sections.migrated_page_sections_path_for_image(page)
    assert fallback is not None and not canonical.exists()
    retry = page_sections.SectionPublishRetry()
    with monkeypatch.context() as patch:
        def fail(*args):
            raise OSError("before canonical replace")
        patch.setattr(page_sections.os, "replace", fail)
        with pytest.raises(OSError, match="before canonical replace"):
            write_page_sections(page, [], retry=retry)
    replacement = tmp_path / "new.png"
    Image.new("RGB", (30, 30)).save(replacement)
    latest = write_page_sections(replacement, [PageSection(7, 8)]).read_bytes()
    fallback.write_bytes(latest)
    with pytest.raises(page_sections.SectionPublishConflict):
        write_page_sections(page, [], retry=retry)
    assert fallback.read_bytes() == latest
    assert not canonical.exists()
    assert page_sections.read_page_sections(page) == [PageSection(7, 8)]


def test_preimage_read_error_does_not_attempt_publication(tmp_path, monkeypatch):
    page = tmp_path / "page.png"
    Image.new("RGB", (30, 30)).save(page)
    canonical = write_page_sections(page, [PageSection(1, 2)])
    original = canonical.read_bytes()
    retry = page_sections.SectionPublishRetry()
    with monkeypatch.context() as patch:
        def fail_read(_path):
            raise PermissionError("cannot read preimage")

        def unexpected_replace(*args):
            pytest.fail("replace attempted without a preimage")

        patch.setattr(type(canonical), "read_bytes", fail_read)
        patch.setattr(page_sections.os, "replace", unexpected_replace)
        with pytest.raises(PermissionError, match="cannot read preimage"):
            write_page_sections(
                page, [PageSection(3, 4)], retry=retry,
            )
    assert retry.path is None
    assert canonical.read_bytes() == original
    write_page_sections(page, [PageSection(5, 6)])
    write_page_sections(page, [PageSection(3, 4)], retry=retry)
    assert page_sections.read_page_sections(page) == [PageSection(3, 4)]
