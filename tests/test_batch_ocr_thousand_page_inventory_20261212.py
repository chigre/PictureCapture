"""Large legacy directory lookups: deterministic work bound, no timing gates."""
from unittest.mock import patch

from picture_capture.runtime import environment


def test_thousand_missing_sidecars_share_single_directory_inventory(tmp_path):
    for index in range(1000):
        (tmp_path / f"page-{index:04d}.png").touch()
    with patch.object(environment.os, "scandir", wraps=environment.os.scandir) as scan:
        with environment.casefold_lookup_scope({}):
            assert all(
                environment.case_insensitive_child(tmp_path, f"page-{i:04d}.PDIC") is None
                for i in range(1000)
            )
        assert scan.call_count == 1
        # The next read-only scan gets a new inventory; no cross-dialog cache.
        with environment.casefold_lookup_scope({}):
            assert environment.case_insensitive_child(tmp_path, "absent.PDIC") is None
        assert scan.call_count == 2
