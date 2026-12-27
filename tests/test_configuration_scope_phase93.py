"""Cooperative lock ownership across configuration writers and recovery."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

from picture_capture.persistence.configuration_scope import (
    CONFIG_LOCK_NAME, configuration_directory_scope, configuration_write_scope,
)
from picture_capture.persistence.profile_pair_publication import (
    publish_profile_pair_coordinated, recover_profile_pair_coordinated, read_profile_pair,
)


@pytest.mark.parametrize("name", ["settings.json", "picture_capture_settings.json",
                                  "dictionary_profile.json"])
def test_live_writer_rejects_unresolved_pair(tmp_path, name):
    path = tmp_path / name
    path.write_bytes(b"old")
    journal = tmp_path / ".settings-profile-publish-unresolved.pending.json"
    journal.write_bytes(b"not safe to overwrite")
    with pytest.raises(RuntimeError, match="Unresolved"):
        with configuration_write_scope(path):
            path.write_bytes(b"new")
    assert path.read_bytes() == b"old" and journal.exists()
    with configuration_directory_scope(tmp_path, recovery=True):
        assert journal.exists()


def test_stage_bypasses_live_lock_and_lock_is_persistent(tmp_path):
    with configuration_directory_scope(tmp_path):
        with configuration_write_scope(tmp_path / ".settings.stage.tmp"):
            pass
        assert (tmp_path / CONFIG_LOCK_NAME).is_file()
        with pytest.raises(TimeoutError):
            with configuration_directory_scope(tmp_path, timeout=0):
                pytest.fail("reentrant writer entered")
    assert (tmp_path / CONFIG_LOCK_NAME).is_file()
    with configuration_write_scope(tmp_path / "settings.json"):
        pass


def test_distinct_directories_do_not_share_lock(tmp_path):
    with configuration_directory_scope(tmp_path / "a"):
        with configuration_directory_scope(tmp_path / "b", timeout=0):
            pass


def test_lock_released_by_process_exit(tmp_path):
    import picture_capture.persistence.configuration_scope as owner
    code = """
import os, sys
from picture_capture.persistence.configuration_scope import configuration_directory_scope
with configuration_directory_scope(sys.argv[1]):
    print("locked", flush=True)
    sys.stdin.readline()
    os._exit(91)
"""
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(Path(owner.__file__).resolve().parents[2]),
                                        env.get("PYTHONPATH", "")])
    with subprocess.Popen([sys.executable, "-c", code, str(tmp_path)],
                          env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as child:
        try:
            assert child.stdout.readline().strip() == "locked"
            with pytest.raises(TimeoutError):
                with configuration_directory_scope(tmp_path, timeout=0):
                    pytest.fail("other process entered")
        finally:
            child.stdin.write("\n")
            child.stdin.flush()
            assert child.wait(timeout=20) == 91
    with configuration_directory_scope(tmp_path, timeout=0):
        pass


def test_coordinated_pair_respects_lock_and_snapshot(tmp_path):
    new = (b"new settings", b"new profile")
    with configuration_directory_scope(tmp_path):
        with pytest.raises(TimeoutError):
            publish_profile_pair_coordinated(tmp_path, "settings.json",
                                             expected=(None, None), payloads=new)
    assert publish_profile_pair_coordinated(tmp_path, "settings.json",
                                             expected=(None, None), payloads=new)
    assert read_profile_pair(tmp_path, "settings.json") == new
    assert recover_profile_pair_coordinated(tmp_path, "settings.json") == 0
    assert {p.name for p in tmp_path.iterdir()} == {
        CONFIG_LOCK_NAME, "settings.json", "dictionary_profile.json"}


def test_nonregular_lock_is_rejected(tmp_path):
    (tmp_path / CONFIG_LOCK_NAME).mkdir()
    with pytest.raises(ValueError, match="Unsafe"):
        with configuration_directory_scope(tmp_path):
            pytest.fail("directory accepted as lock")
