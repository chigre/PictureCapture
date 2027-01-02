"""Recent-project mutations report failures and reconcile partial success."""
import errno

import pytest

from picture_capture.ui import project_session_workflow as owner


@pytest.mark.parametrize("fail_at", [None, 0, 1, 2])
@pytest.mark.parametrize("kind", [OSError, ValueError, TypeError])
def test_recent_registry_change_stops_and_refreshes_confirmed_progress(fail_at, kind):
    attempts = []
    completed = []
    events = []
    failure = kind(errno.EIO, "read failed") if kind is OSError else kind("invalid record")

    def change(root):
        attempts.append(root)
        if root == fail_at:
            raise failure
        completed.append(root)

    owner._apply_recent_registry_changes(
        [0, 1, 2], change=change,
        refresh=lambda: events.append(("refresh", tuple(completed))),
        on_error=lambda exc: events.append(("error", exc)),
    )
    count = 3 if fail_at is None else fail_at
    assert completed == list(range(count))
    assert attempts == list(range(3 if fail_at is None else fail_at + 1))
    expected = [] if fail_at is None else [("error", failure)]
    if count:
        expected.append(("refresh", tuple(completed)))
    assert events == expected


def test_no_recent_registry_changes_need_no_refresh():
    def unexpected(*args):
        pytest.fail("empty batch must not touch the registry or interface")

    owner._apply_recent_registry_changes(
        [], change=unexpected, refresh=unexpected, on_error=unexpected,
    )
