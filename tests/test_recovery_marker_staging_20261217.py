import errno
import subprocess
import sys

import pytest

from picture_capture.proofreading import transactions as owner
from picture_capture.persistence.project_storage import simplified_review_path_for_image


def _files(tmp_path):
    page = tmp_path / "p.png"
    pdic = owner.pdic_path(page)
    simplified = simplified_review_path_for_image(page)
    for path, data in ((pdic, b"old PDIC"), (simplified, b"{}")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return page, pdic, simplified


def test_process_exit_during_staging_never_exposes_partial_final_marker(tmp_path):
    page, pdic, simplified = _files(tmp_path)
    child = """
import os, sys
from pathlib import Path
from picture_capture.proofreading import transactions as owner

def interrupt(descriptor, data):
    os.write(descriptor, data[:1])
    os.fsync(descriptor)
    os._exit(73)

owner._write_marker_bytes = interrupt
owner._stage_recovery(Path(sys.argv[1]), [('pdic',b'old PDIC',b'new PDIC'),('simplified',b'{}',b'{ }')])
"""
    assert subprocess.run([sys.executable, "-c", child, str(page)], check=False).returncode == 73
    marker = owner._recovery_path(page)
    assert not marker.exists()
    assert pdic.read_bytes() == b"old PDIC" and simplified.read_bytes() == b"{}"
    assert owner.recover_pending_for_page(page)
    assert [p.read_bytes() for p in marker.parent.glob(f".{marker.name}.*.stage")] == [b"{"]


def test_complete_marker_does_not_replace_peer(tmp_path):
    page, _, _ = _files(tmp_path)
    marker = owner._recovery_path(page)
    marker.write_bytes(b"peer intent")
    with pytest.raises(RuntimeError, match="Unresolved"):
        owner._create_exclusive_recovery_marker(marker, b"new intent")
    assert marker.read_bytes() == b"peer intent"
    assert not list(marker.parent.glob(f".{marker.name}.*.stage"))


@pytest.mark.skipif(sys.platform == "win32", reason="Windows uses native no-replace rename")
def test_unsupported_link_uses_the_existing_exclusive_fallback(tmp_path, monkeypatch):
    page, _, _ = _files(tmp_path)
    marker = owner._recovery_path(page)

    def unavailable(*_):
        raise OSError(errno.ENOTSUP, "synthetic no-hard-link volume")

    monkeypatch.setattr(owner.os, "link", unavailable)
    owner._create_exclusive_recovery_marker(marker, b"first intent")
    with pytest.raises(RuntimeError, match="Unresolved"):
        owner._create_exclusive_recovery_marker(marker, b"second intent")
    assert marker.read_bytes() == b"first intent"
    assert not list(marker.parent.glob(f".{marker.name}.*.stage"))

def test_process_exit_immediately_after_claim_leaves_recoverable_full_intent(tmp_path):
    page, pdic, simplified = _files(tmp_path)
    child = """
import os, sys
from pathlib import Path
from picture_capture.proofreading import transactions as owner
claim = owner._claim_marker_without_replace

def interrupt(staged, marker):
    claim(staged, marker)
    os._exit(74)

owner._claim_marker_without_replace = interrupt
owner._stage_recovery(Path(sys.argv[1]), [('pdic',b'old PDIC',b'new PDIC'),('simplified',b'{}',b'{ }')])
"""
    assert subprocess.run([sys.executable, "-c", child, str(page)], check=False).returncode == 74
    assert owner._recovery_path(page).is_file()
    assert owner.recover_pending_for_page(page)
    assert not owner._recovery_path(page).exists()
    assert pdic.read_bytes() == b"old PDIC" and simplified.read_bytes() == b"{}"
