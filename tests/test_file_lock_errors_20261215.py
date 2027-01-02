"""Permanent lock failures must not masquerade as busy-project timeouts."""
import errno
import os

import pytest

from picture_capture.persistence import file_lock


def _backend():
    if os.name == "nt":
        import msvcrt
        return msvcrt, "locking", msvcrt.LK_NBLCK
    import fcntl
    return fcntl, "flock", fcntl.LOCK_EX | fcntl.LOCK_NB


@pytest.mark.parametrize("code", [errno.EIO, errno.EBADF, errno.ENOSPC])
def test_permanent_acquisition_error_propagates_without_wait(tmp_path, monkeypatch, code):
    module, name, acquire = _backend()
    original = getattr(module, name)
    failure = OSError(code, "injected lock I/O error")
    sleeps = []

    def lock(fd, flags, *args):
        if flags == acquire:
            raise failure
        return original(fd, flags, *args)

    monkeypatch.setattr(module, name, lock)
    monkeypatch.setattr(file_lock.time, "sleep", sleeps.append)
    with pytest.raises(OSError) as caught:
        with file_lock.exclusive_file_lock(tmp_path / "lock", busy_message="busy", timeout=0):
            pytest.fail("entered an unacquired lock")
    assert caught.value is failure
    assert not sleeps


def test_real_contention_still_times_out_and_releases(tmp_path):
    path = tmp_path / "lock"
    with file_lock.exclusive_file_lock(path, busy_message="outer"):
        with pytest.raises(TimeoutError, match="busy"):
            with file_lock.exclusive_file_lock(path, busy_message="busy", timeout=0.05):
                pytest.fail("overlapping lock was acquired")
    with file_lock.exclusive_file_lock(path, busy_message="retry", timeout=0):
        pass


@pytest.mark.parametrize("code", [errno.EACCES, errno.EAGAIN, errno.EINTR])
def test_retryable_acquisition_failure_can_recover(tmp_path, monkeypatch, code):
    module, name, acquire = _backend()
    original = getattr(module, name)
    calls = []

    def lock(fd, flags, *args):
        if flags == acquire:
            calls.append(flags)
            if len(calls) == 1:
                raise OSError(code, "transient lock error")
        return original(fd, flags, *args)

    monkeypatch.setattr(module, name, lock)
    with file_lock.exclusive_file_lock(tmp_path / "lock", busy_message="busy", timeout=2):
        assert len(calls) == 2


def test_body_exception_does_not_leave_lock_held(tmp_path):
    path = tmp_path / "lock"
    with pytest.raises(RuntimeError, match="body"):
        with file_lock.exclusive_file_lock(path, busy_message="busy"):
            raise RuntimeError("body")
    with file_lock.exclusive_file_lock(path, busy_message="retry", timeout=0):
        pass
