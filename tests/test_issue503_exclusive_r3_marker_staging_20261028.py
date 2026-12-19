"""Issue #503: an R3 recovery journal has exactly one creating writer.

These tests exercise the filesystem no-replace ownership boundary, not a
mocked Python thread lock. A visible corrupt journal still quarantines the page
and must never be overwritten by another Undo/candidate-owned transaction.
"""
from __future__ import annotations

import errno
import os

import pytest

from picture_capture.io.formats import pdic_path
from picture_capture.proofreading import transactions as tx


OLD = b"proofread PDIC before R3"
NEW = b"proposed R3 PDIC"


def _page(tmp_path):
    page = tmp_path / "001.png"
    page.write_bytes(b"synthetic scan fixture")
    target = pdic_path(page)
    target.write_bytes(OLD)
    return page, target, tx._recovery_path(page)


def _stage(page):
    return tx._stage_recovery(page, [("pdic", OLD, NEW)])


def test_r3_journal_is_complete_and_private_before_exclusive_claim(tmp_path, monkeypatch):
    page, pdic, marker = _page(tmp_path)
    real_claim = tx._claim_marker_without_replace
    observed = []

    def record_claim(staged, target):
        assert target == marker and not marker.exists()
        assert staged.parent == marker.parent
        if os.name != "nt":
            assert staged.stat().st_mode & 0o777 == 0o600
        observed.append(staged.read_bytes())
        return real_claim(staged, target)

    monkeypatch.setattr(tx, "_claim_marker_without_replace", record_claim)
    assert _stage(page) == marker
    assert observed == [marker.read_bytes()]
    assert tx._verified_recovery(page) is not None
    assert pdic.read_bytes() == OLD
    assert tx.recover_pending_for_page(page)
    assert not tx._marker_present(marker)


def test_competitor_creates_journal_after_preflight_cannot_be_replaced(
    tmp_path, monkeypatch,
):
    page, pdic, marker = _page(tmp_path)
    competitor = b'{"foreign":"another pending R3 transaction"}'
    real_claim = tx._claim_marker_without_replace
    tries = []

    def competitor_wins(staged, target):
        tries.append(True)
        # Another writer wins exactly between preflight and exclusive claim.
        marker.write_bytes(competitor)
        return real_claim(staged, target)

    monkeypatch.setattr(tx, "_claim_marker_without_replace", competitor_wins)
    with pytest.raises(RuntimeError, match="Unresolved R3 recovery marker") as caught:
        _stage(page)
    assert isinstance(caught.value.__cause__, FileExistsError)
    assert tries == [True]
    assert marker.read_bytes() == competitor
    assert pdic.read_bytes() == OLD


def test_existing_valid_journal_is_unchanged_by_second_stage(tmp_path):
    page, pdic, marker = _page(tmp_path)
    _stage(page)
    previous = marker.read_bytes()
    with pytest.raises(RuntimeError, match="Unresolved R3 recovery marker"):
        tx._stage_recovery(page, [("pdic", OLD, b"second writer")])
    assert marker.read_bytes() == previous
    assert pdic.read_bytes() == OLD


@pytest.mark.parametrize("fallback", [False, pytest.param(True, marks=pytest.mark.skipif(
    os.name == "nt", reason="Windows uses native no-replace rename",
))])
def test_fsync_failure_never_publishes_page_data(tmp_path, monkeypatch, fallback):
    page, pdic, marker = _page(tmp_path)
    failure = OSError("journal fsync failed")
    real_fsync = tx.os.fsync
    attempts = []

    def fail_journal_fsync(fd):
        attempts.append(fd)
        if fallback and len(attempts) == 1:
            return real_fsync(fd)
        raise failure

    if fallback:
        def unavailable(*_):
            raise OSError(errno.ENOTSUP, "synthetic unsupported filesystem")
        monkeypatch.setattr(tx, "_claim_marker_without_replace", unavailable)
    monkeypatch.setattr(tx.os, "fsync", fail_journal_fsync)
    with pytest.raises(OSError) as caught:
        _stage(page)
    assert caught.value is failure
    assert len(attempts) == (2 if fallback else 1)
    assert tx._marker_present(marker) is fallback
    assert pdic.read_bytes() == OLD
    if fallback:
        with pytest.raises(RuntimeError, match="Unresolved R3 recovery marker"):
            _stage(page)
    else:
        assert tx.recover_pending_for_page(page)


def test_exclusive_creation_permission_error_cannot_mutate_owned_files(
    tmp_path, monkeypatch,
):
    page, pdic, marker = _page(tmp_path)
    error = PermissionError(errno.EACCES, "journal directory denied")

    def deny_marker(_staged, _marker):
        raise error

    monkeypatch.setattr(tx, "_claim_marker_without_replace", deny_marker)
    with pytest.raises(PermissionError) as caught:
        _stage(page)
    assert caught.value is error
    assert pdic.read_bytes() == OLD
    assert not tx._marker_present(marker)
