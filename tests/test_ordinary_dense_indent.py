"""Do not confuse repeated printed initials with detachable markers."""
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from picture_capture.models import Entry
from picture_capture.ordinary.indent_evidence import reconcile_indent_entries
from picture_capture.proofreading.classification import register_entry_classification


def _column(starts, entries, body=60):
    gray = np.full((len(starts) * 40 + 80, 650), 255, dtype=np.uint8)
    lines = []
    markers = []
    for i, x in enumerate(starts):
        y = 50 + i * 40
        for u in range(100 + x, 300 + x, 10):
            gray[y + 2:y + 25, u:u + 7] = 0
        lines.append(SimpleNamespace(
            y0=y - 30, y1=y, role="entry" if i in entries else "body",
            first_x=x, anchor_x=x + 20 if x == 0 else x, anchor_height=25,
            anchor_width=40, has_small_prefix=x == 0,
        ))
        if i in entries:
            markers.append(Entry("", 100, y - 3, ocr_source="page_understanding:ordinary_layout_role"))
    col = SimpleNamespace(left=100, right=620, lines=lines,
                          entry_modes=[SimpleNamespace(support=len(entries), center=0)],
                          body_mode=SimpleNamespace(support=18, center=body))
    layout = SimpleNamespace(columns=[col], body_top=30, ordinary_line_height=30,
                             indent_type="body", transform=SimpleNamespace(kind="identity"))
    return gray, layout, markers


@pytest.mark.parametrize("case", [
    "dense", "no_inner", "no_prefix", "normal_mode", "manual", "override", "text",
    "wrong_indent", "rotated", "unrelated", "duplicate", "touching", "single_dot",
])
def test_lost_outer_lane_requires_print_agreement_and_automatic_witnesses(case):
    starts = [34 if i % 5 == 0 else 0 for i in range(30)]
    gray, layout, markers = _column(starts, [1, 3, 6, 9, 14])
    col = layout.columns[0]
    target = 50 + 23 * 40
    if case == "no_inner":
        for r in col.lines:
            if r.first_x:
                r.first_x = 60
    elif case == "no_prefix":
        for r in col.lines:
            r.has_small_prefix = False
    elif case == "normal_mode":
        col.body_mode.center = 35
    elif case == "manual":
        markers[0].manually_selected = True
    elif case == "override":
        register_entry_classification(markers[0], manual_override=True)
    elif case == "text":
        markers[0].word = "keep"
    elif case == "wrong_indent":
        layout.indent_type = "entry"
    elif case == "rotated":
        layout.transform.kind = "vertical"
    elif case == "unrelated":
        gray[target:target + 30] = np.roll(gray[target:target + 30], 4, axis=1)
    elif case == "duplicate":
        markers.append(Entry("keep", 100, target + 2))
    elif case == "touching":
        gray[target - 1, 102] = 0
    elif case == "single_dot":
        gray[target:target + 30, 111:] = 255
    im = Image.fromarray(gray)
    result = reconcile_indent_entries(im, layout, markers)
    assert all(a is b for a, b in zip(result, markers))
    recovered = [e.y for e in result if e.ocr_source == "ordinary_bold_indent"]
    assert (target - 1 in recovered) == (case == "dense")
    if case == "dense":
        assert len(recovered) == 19
        assert all(e.x == 100 and e.y < im.height for e in result)
        assert reconcile_indent_entries(im, layout, result) == result


@pytest.mark.parametrize("foot", [True, False])
@pytest.mark.parametrize("case", [
    "dust", "visible_head", "no_context", "short", "wide", "shifted", "override", "edited", "text",
])
def test_inset_continuation_with_empty_outer_lane_protects_real_markers(foot, case):
    starts = [0] * 12 + [33, 33] + ([] if foot else [0])
    gray, layout, markers = _column(starts, set(range(len(starts))) - {12}, 33)
    col = layout.columns[0]
    row = col.lines[13]
    row.first_x, row.has_small_prefix = (15, True) if foot else (-48, False)
    row.anchor_width, row.anchor_height = 6, 29
    target = 50 + 13 * 40
    gray[target:target + 30, 133:139] = 0
    if foot:
        gray[target + 24:target + 27, 115:118] = 0
    else:
        gray[target:target + 6, 52:57] = 0
    marker = markers[12]
    if case == "visible_head":
        gray[target + 5:target + 13, 100:108] = 0
    elif case == "no_context":
        col.lines[11].role = "body"
    elif case == "short":
        gray[target:target + 10, 133:145] = 255
    elif case == "wide":
        row.anchor_width = 22
    elif case == "shifted":
        col.lines[12].first_x = 17
    elif case == "override":
        register_entry_classification(marker, manual_override=True)
    elif case == "edited":
        marker.manually_selected = True
    elif case == "text":
        marker.word = "protected"
    result = reconcile_indent_entries(Image.fromarray(gray), layout, markers)
    expected = [e for e in markers if case != "dust" or e is not marker]
    assert result == expected
