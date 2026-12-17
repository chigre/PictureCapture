import pytest

from picture_capture.proofreading.direct_review_save import _publish_review_files
from picture_capture.ui.review_page_lifecycle import _safe_review_save_failure


def test_conflict_with_externally_edited_pdic_is_not_reported_as_disk_permission(tmp_path):
    page = tmp_path / "030328.png"
    pdic = tmp_path / "030328.pdic"
    companion = tmp_path / "030328.simplified"
    pdic.write_bytes(b"external editor revision")
    with pytest.raises(OSError) as error:
        _publish_review_files(
            page, pdic, companion, b"original revision", None,
            b"manual review revision", None, [(pdic, b"original revision", b"manual review revision")],
        )
    reason = _safe_review_save_failure(error.value)
    assert "R3-SOURCE" in reason and "权限" not in reason
    assert "030328" not in reason and "manual review" not in reason
    assert pdic.read_bytes() == b"external editor revision"
    assert not companion.exists()


def test_genuine_permission_error_does_not_expose_or_interpret_private_file_path():
    assert _safe_review_save_failure(PermissionError("private path 030328/来源")).startswith("R3-IO")
    assert "030328" not in _safe_review_save_failure(PermissionError("private path 030328"))
