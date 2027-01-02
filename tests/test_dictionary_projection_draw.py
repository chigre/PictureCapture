"""Project Profile → ordinary drawing in original page pixels, without Paddle."""

from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from picture_capture.layout.detector_legacy import _projection_layout_estimate
from picture_capture.models import AppSettings
from picture_capture.processing import detect_entries
from picture_capture.profile.indent_ui import apply_indent_type_label
from picture_capture.profile.layout_bootstrap import detect_profile_layout_parameters


def dictionary_page(columns, rule=0, header=False, rows=30):
    page = Image.new("RGB", (460 * columns + 40, 140 + rows * 32), "white")
    draw = ImageDraw.Draw(page)
    if header:
        draw.rectangle((40, 22, 190, 37), fill="black")
        draw.line((40, 53, page.width - 40, 53), fill="black", width=2)
    for col in range(columns):
        left = 40 + col * 460
        if col and rule:
            draw.rectangle((left - 30, 86, left - 31 + rule, page.height - 70), fill="black")
        for row in range(rows):
            y = 86 + row * 32
            for x in range(left + (20 if row % 3 else 0), left + 395, 20):
                draw.rectangle((x, y, x + 15, y + 18), fill="black")
    return page


@pytest.mark.parametrize("count,rule,header", [(1, 0, False), (2, 0, False), (2, 4, False), (3, 4, True)])
def test_profile_to_ordinary_lines(count, rule, header):
    image = dictionary_page(count, rule, header)
    settings = AppSettings(detection_method="left_edge", ordinary_auto_layout=False)
    apply_indent_type_label(settings, "正文缩进")
    estimate = detect_profile_layout_parameters(image, settings)
    assert estimate.columns == count
    assert 80 <= estimate.start_y <= 86
    assert estimate.character_height == 19
    assert estimate.column_starts == pytest.approx([40 + i * 460 for i in range(count)], abs=2)
    if rule:
        assert estimate.gutter == pytest.approx(64, abs=3)
        assert estimate.separator_x == pytest.approx(472 + (count - 2) * 230, abs=2)
    else:
        assert estimate.separator_x is None
    resolved = replace(settings, columns=count, manual_x=estimate.manual_x, start_y=estimate.start_y,
                       column_width=estimate.column_width, gutter=estimate.gutter,
                       character_height=estimate.character_height, body_indent=estimate.character_height)
    entries, _ = detect_entries(image, resolved)
    expected = [(40 + col * 460, y) for col in range(count) for y in range(86, 1046, 96)]
    assert len(entries) == len(expected)
    for entry, (x, y) in zip(entries, expected, strict=True):
        assert abs(entry.x - x) <= 2
        assert y - 6 <= entry.y <= y


def test_short_page_height_needs_repeated_rows():
    assert detect_profile_layout_parameters(dictionary_page(2, rows=12), AppSettings()).character_height == 19
    sparse = detect_profile_layout_parameters(dictionary_page(1, rows=3), AppSettings())
    assert "unverified_character_height" in sparse.method


def test_fixed_count_and_blank_page():
    image = dictionary_page(2, rule=4)
    fixed = AppSettings(layout_columns_policy="fixed", columns=1)
    assert _projection_layout_estimate(image, fixed).columns == 1
    with pytest.raises(RuntimeError):
        _projection_layout_estimate(Image.new("RGB", image.size, "white"), fixed)


def test_sloped_gutter_removes_only_persistent_rule_including_partial_ends():
    import numpy as np
    from picture_capture.geometry.layout_gutter_rule import (
        exclude_crossing_divider, gutter_divider_right_edge,
    )
    ink = np.zeros((1200, 160), dtype=bool)
    for y in range(5, 1198):
        x = 72 - y // 40
        ink[y, x:x + 4] = True
    ink[::2, 95:120] = True
    assert 76 <= gutter_divider_right_edge(
        ink, body_top=0, body_bottom=1200, corridor_left=40,
        corridor_right=90, reference=20,
    ) <= 78
    short = ink.copy()
    short[450:, :90] = False
    frozen = short.copy()
    exclude_crossing_divider(short, 42, 70, 0, 20)
    assert np.array_equal(short, frozen)
    exclude_crossing_divider(ink, 42, 70, 0, 20)
    assert not ink[:, :90].any()
    assert ink[::2, 95:120].all()


def test_tilted_running_rule_and_gutter_with_no_full_height_blank():
    import numpy as np
    from picture_capture.layout.projection_rules import running_rule_bottom, ruled_gutters
    from picture_capture.layout.detector_legacy import _runs

    ink = np.zeros((1600, 1000), dtype=bool)
    for x in range(50, 950):
        y = 50 + x // 60
        ink[y:y + 3, x] = True
    assert 65 <= running_rule_bottom(ink) <= 69
    for y in range(90, len(ink)):
        x = 485 + y // 50
        ink[y, x:x + 4] = True
        if y % 22 < 13:
            ink[y, 60:x - 12] = True
            ink[y, x + 16:940] = True
    track, = ruled_gutters(ink[90:], _runs)
    assert abs(track[2] - 503) <= 3
    assert track[0] < track[2] < track[1]


def test_preview_preserves_project_and_uses_emitted_entries(tmp_path):
    from picture_capture.ui.ordinary_preview import marker_segments
    from copy import deepcopy

    from picture_capture.ui.layout_step_replay import _run_replay
    from picture_capture import processing

    image = dictionary_page(2, rule=4)
    before = image.tobytes()
    settings = AppSettings(columns=2, manual_x=40, column_width=396, gutter=64,
                           start_y=84, character_height=19, body_indent=19,
                           detection_method="left_edge", ordinary_auto_layout=False)
    apply_indent_type_label(settings, "正文缩进")
    entries, geometry = processing.detect_entries(image, settings)
    assert entries
    settings.detection_method = "combined"
    saved = deepcopy(settings)
    trace, previews = _run_replay(image, settings, 0, [], tmp_path / "page.png")
    try:
        segments = trace.stages[-1]["marker_segments"]
        assert segments == marker_segments(entries, geometry, settings)
        assert [line[1] for line in segments] == [item.y for item in entries]
        assert all(y == y1 and x1 > x for x, y, x1, y1 in segments)
        assert settings == saved and image.tobytes() == before
        assert not list(tmp_path.iterdir())
    finally:
        for preview in previews.values():
            preview.close()
        image.close()


def test_gutter_support_excludes_blank_chapter_end_but_not_printed_rows():
    import numpy as np
    from picture_capture.layout.projection_rules import ruled_gutters
    from picture_capture.layout.detector_legacy import _runs

    ink = np.zeros((1600, 1000), dtype=bool)
    ink[:920, 498:502] = True
    for y in range(10, 910, 24):
        ink[y:y + 14, 50:480] = True
        ink[y:y + 14, 520:950] = True
    ink[-50:, 42:45] = True  # debris in the otherwise empty bottom margin
    assert ruled_gutters(ink, _runs) == [(480, 520, 500)]
    ink[940::3, 60:950] = True  # a short rule within a full page
    assert ruled_gutters(ink, _runs) == []
