"""Preserve pinned project records when recent history reaches capacity."""
import json

import pytest

from picture_capture.project import recent_projects


@pytest.mark.parametrize(
    "pin_count,touch_pinned",
    [(0, False)] + [(count, touch) for count in (1, 29, 30, 31, 40)
                   for touch in (False, True)],
)
def test_recent_history_never_evicts_pinned_records(tmp_path, pin_count, touch_pinned):
    root = tmp_path.resolve()
    registry = root / "recent_projects.json"
    count = max(30, pin_count + 2)
    initial = [
        {"path": str(root / f"project-{i}"), "pinned": i < pin_count,
         "last_page": f"{i}.png", "last_page_index": i, "custom": "retain"}
        for i in range(count)
    ]
    registry.write_text(json.dumps(initial), encoding="utf-8")
    current = root / ("project-0" if touch_pinned else "new")
    result = recent_projects.touch_recent_project(
        current, registry, last_page="new.png", last_page_index=99,
    )
    actual = json.loads(registry.read_text(encoding="utf-8"))
    assert result == actual
    assert len({row["path"] for row in actual}) == len(actual)
    assert {row["path"] for row in actual if row.get("pinned")} == {
        row["path"] for row in initial if row["pinned"]
    }
    assert len(actual) == min(count + (not touch_pinned), max(30, pin_count + 1))
    assert actual[0]["path"] == str(current.resolve())
    assert actual[0]["last_page"] == "new.png"
    assert actual[0]["last_page_index"] == 99
    for row in actual[1:]:
        assert row in initial
    assert not list(root.glob(".recent_projects.json.*.tmp"))
