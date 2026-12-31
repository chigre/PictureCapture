"""Standalone circular markers must be opted into, repeated and text-backed."""
from types import SimpleNamespace

from PIL import Image, ImageDraw
import pytest

from picture_capture.models import AppSettings, Entry
from picture_capture.ordinary.circle_prefix import recover_circle_prefixes
from picture_capture.profile.indent_ui import apply_indent_type_label
from picture_capture.processing import detect_entries


def sample():
    settings = AppSettings(
        detection_method="left_edge", ordinary_auto_layout=False,
        columns=1, manual_x=40, column_width=360, start_y=40,
        character_height=18, dictionary_profile_id="cjk_visual", ocr_language="chi_sim",
        profile_symbol_inventory_version=1, profile_allow_marker_prefix=True, profile_entry_marker_symbols="○●",
    )
    apply_indent_type_label(settings, "无明显缩进")
    image = Image.new("RGB", (450, 780), "white")
    pen = ImageDraw.Draw(image)
    for i in range(24):
        y = 47 + i * 29
        for x in range(58, 375, 19):
            pen.rectangle((x, y, x + 13, y + 17), fill="black")
        if i % 3 == 0:
            pen.ellipse((41, y + 3, 52, y + 14),
                        outline="black", fill=None if i % 2 else "black", width=1)
        else:
            pen.rectangle((41, y + 3, 52, y + 14), outline="black", width=1)
    layout = SimpleNamespace(
        ordinary_line_height=18, body_top=40, body_bottom=760,
        columns=[SimpleNamespace(left=40, right=400)],
        transform=SimpleNamespace(kind="identity"),
    )
    return settings, image, layout


def test_ordinary_circle_pipeline_requires_project_intent():
    settings, image, _ = sample()
    entries, _ = detect_entries(image, settings)
    assert [e.y for e in entries] == pytest.approx([47 + i * 87 for i in range(8)], abs=3)
    settings.profile_symbol_visual_rescue_enabled = False
    assert [e.y for e in detect_entries(image, settings)[0]] == [e.y for e in entries]
    settings.profile_allow_marker_prefix = False
    assert detect_entries(image, settings)[0] == []


@pytest.mark.parametrize("option,value", [
    ("profile_symbol_inventory_enabled", False),
    ("profile_symbol_inventory_version", 0),
    ("profile_entry_marker_symbols", "◆"),
    ("profile_allow_marker_prefix", False),
])
def test_disabled_or_different_inventory(option, value):
    settings, image, layout = sample()
    setattr(settings, option, value)
    assert not recover_circle_prefixes([], image, layout, settings)


def test_circle_kinds_duplicates_and_insufficient_support():
    settings, image, layout = sample()
    settings.profile_entry_marker_symbols = "○"
    first = Entry(word="留", x=40, y=134)
    kept = recover_circle_prefixes([first], image, layout, settings)
    assert kept[0] is first and len(kept) == 4
    assert [e.y for e in kept] == pytest.approx([134, 308, 482, 656], abs=2)
    layout.body_bottom = 410
    assert recover_circle_prefixes([first], image, layout, settings) == [first]


def test_body_circles_and_isolated_symbols_do_not_create_lines():
    settings, image, layout = sample()
    pen = ImageDraw.Draw(image)
    pen.rectangle((0, 0, 56, image.height), fill="white")
    for y in range(50, 710, 29):
        pen.ellipse((134, y, 145, y + 11), fill="black")
        pen.ellipse((41, y, 52, y + 11), fill="black")
        pen.rectangle((55, y, 101, y + 11), fill="white")
    assert not recover_circle_prefixes([], image, layout, settings)


def test_one_pixel_gap_does_not_connect_marker_to_neighbor():
    settings, image, layout = sample()
    pen = ImageDraw.Draw(image)
    for y in range(47, 740, 29):
        pen.rectangle((54, y, 57, y + 17), fill="black")
    assert len(recover_circle_prefixes([], image, layout, settings)) == 8


def test_pale_gap_on_circle_requires_full_angular_coverage():
    import numpy as np
    from picture_capture.ordinary.circle_prefix import _circle_kind

    y, x = np.indices((13, 13))
    radius = np.hypot(x - 6, y - 6)
    ring = (radius >= 4.6) & (radius < 6.5)
    ring[6, :3] = False
    assert _circle_kind(ring) == "open"
    ring[3:10, :5] = False
    assert _circle_kind(ring) is None


def _join_to_text(pen, y, *, gap=False):
    # Tiny ink bridge to the right-hand character, touching at mid-height.
    pen.rectangle((53, y + 8, 58, y + 9), fill="black")
    if gap:
        pen.rectangle((41, y + 6, 44, y + 11), fill="white")


def test_touching_ring_recovered_only_with_same_kind_in_this_column():
    settings, image, layout = sample()
    y = 47 + 3 * 29
    _join_to_text(ImageDraw.Draw(image), y)
    entries = recover_circle_prefixes([], image, layout, settings)
    assert sorted(e.y for e in entries) == pytest.approx([47 + i * 87 for i in range(8)], abs=2)
    # Two intact rings and three disks cannot certify a third touching ring.
    layout.body_bottom = 600
    assert all(abs(e.y - y) > 12 for e in recover_circle_prefixes([], image, layout, settings))
    layout.body_bottom = 760
    settings.profile_entry_marker_symbols = "●"
    assert len(recover_circle_prefixes([], image, layout, settings)) == 4


def test_threshold_retry_recovers_solid_disk_without_moving_existing_entry():
    settings, image, layout = sample()
    pen = ImageDraw.Draw(image)
    pen.rectangle((41, 50, 52, 61), fill=(145, 145, 145))
    pen.ellipse((41, 50, 52, 61), fill="black")
    settings.profile_entry_marker_symbols = "●"
    assert sorted(e.y for e in recover_circle_prefixes([], image, layout, settings)) == pytest.approx(
        [47, 221, 395, 569], abs=2,
    )
    kept = Entry(word="手校", x=42, y=49)
    entries = recover_circle_prefixes([kept], image, layout, settings)
    assert len(entries) == 4 and entries[0] is kept


@pytest.mark.parametrize("reason", ["arc", "O", "zero", "punctuation", "wide_join", "body"])
def test_lane_support_does_not_authorize_partial_or_body_shapes(reason):
    settings, image, layout = sample()
    pen = ImageDraw.Draw(image)
    y = 47 + 29
    pen.rectangle((40, y, 57, y + 17), fill="white")
    if reason in ("O", "zero", "punctuation"):
        size = {"O": (11, 16), "zero": (8, 12), "punctuation": (6, 6)}[reason]
        pen.ellipse((41, y, 40 + size[0], y + size[1]), outline="black", width=2)
    else:
        pen.ellipse((41, y + 3, 52, y + 14), outline="black")
        _join_to_text(pen, y, gap=reason == "arc")
        if reason == "wide_join":
            pen.rectangle((52, y + 3, 58, y + 14), fill="black")
        if reason == "body":
            pen.rectangle((34, y + 2, 37, y + 14), fill="black")
    assert len(recover_circle_prefixes([], image, layout, settings)) == 8


def _printed_loop(image, top, size, radius, skew):
    import numpy as np

    y, x = (np.indices((size, size)) + .5) * 2 / size - 1
    r2 = (x + skew * y) ** 2 + y ** 2
    mask = (r2 >= .65) & (r2 < radius ** 2)
    loop = Image.fromarray(np.where(mask, 0, 255).astype("uint8"))
    image.paste(loop, (41, top))
    return mask


def test_heavily_inked_circle_requires_intact_dark_ring_and_matching_lane():
    from picture_capture.ordinary.circle_prefix import _circle_kind

    settings, image, layout = sample()
    y = 47 + 29
    pen = ImageDraw.Draw(image)
    pen.rectangle((40, y, 57, y + 17), fill="white")
    mask = _printed_loop(image, y + 3, 11, 1.1, .1)
    assert _circle_kind(mask) is None
    assert len(recover_circle_prefixes([], image, layout, settings)) == 9
    layout.body_bottom = 380  # only two intact open circles
    assert len(recover_circle_prefixes([], image, layout, settings)) == 4
    layout.body_bottom = 760
    pen.rectangle((41, y + 5, 43, y + 10), fill=(148, 148, 148))
    assert len(recover_circle_prefixes([], image, layout, settings)) == 8


def test_similar_letters_do_not_vote_for_markers():
    settings, image, layout = sample()
    pen = ImageDraw.Draw(image)
    y = 47 + 29
    pen.rectangle((40, y, 57, y + 45), fill="white")
    _printed_loop(image, y + 3, 12, 1.04, .3)
    pen.ellipse((41, y + 33, 49, y + 41), outline="black")
    assert len(recover_circle_prefixes([], image, layout, settings)) == 8
    # Reject the smaller o before counting support for a lane.
    layout.body_bottom = 400
    settings.profile_entry_marker_symbols = "○"
    assert not recover_circle_prefixes([], image, layout, settings)


def test_configured_bullets_can_be_smaller_than_filled_circles():
    settings, image, layout = sample()
    settings.profile_entry_marker_symbols = "●•"
    y = 47 + 29
    pen = ImageDraw.Draw(image)
    pen.rectangle((40, y, 57, y + 17), fill="white")
    pen.ellipse((41, y + 4, 49, y + 12), fill="black")
    assert len(recover_circle_prefixes([], image, layout, settings)) == 5


@pytest.mark.parametrize("transpose", [False, True])
def test_lane_ring_can_repair_one_faded_pixel_but_not_a_white_gap(transpose):
    import numpy as np
    from picture_capture.ordinary.circle_prefix import _circle_kind, _lane_ring

    y, x = np.indices((12, 12))
    r2 = (x - 5.5) ** 2 + (y - 5.5) ** 2
    gray = np.where((r2 >= 23) & (r2 <= 33), 0, 255).astype("uint8")
    gray[6, 0] = 182
    view = gray.T if transpose else gray
    assert _circle_kind(view < 155) is None
    assert _lane_ring(view)
    gray[6, 0] = 255
    assert not _lane_ring(view)
    gray[5:7, 0] = 182
    assert not _lane_ring(view)


def test_marker_drift_rounds_outward_but_stays_near_the_lane():
    settings, image, layout = sample()
    settings.profile_entry_marker_symbols = "○"
    y = 47 + 29
    pen = ImageDraw.Draw(image)
    for offset in (4, 5):
        pen.rectangle((40, y, 57, y + 17), fill="white")
        pen.ellipse((41 + offset, y + 3, 52 + offset, y + 14), outline="black")
        assert len(recover_circle_prefixes([], image, layout, settings)) == (5 if offset == 4 else 4)


def test_gray_disk_can_be_slightly_narrower_than_the_lane_sample():
    settings, image, layout = sample()
    settings.profile_entry_marker_symbols = "●"
    pen = ImageDraw.Draw(image)
    for width, expected in ((10, 5), (9, 4)):
        pen.rectangle((40, 76, 57, 93), fill="white")
        box = (41, 79, 40 + width, 90)
        pen.rectangle(box, fill=(145, 145, 145))
        pen.ellipse(box, fill="black")
        assert len(recover_circle_prefixes([], image, layout, settings)) == expected
