"""Marginal rules, pencil strokes and dots are not dictionary entries."""
from types import SimpleNamespace as NS

import pytest
from PIL import Image, ImageDraw

from picture_capture.models import AppSettings, Entry
from picture_capture.ordinary.row_evidence import suppress_margin_artifacts


def _page(kind):
    image = Image.new("L", (600, 720), 255)
    draw = ImageDraw.Draw(image)
    lines, entries = [], []
    left, top = 50, 25

    def row(y, x, height=20, role="entry", source="ordinary_bracket_pair"):
        lines.append(NS(y0=y-top, y1=y-top+height, first_x=x, anchor_x=x,
                        anchor_width=10, anchor_height=height, role=role))
        if role == "entry":
            entries.append(Entry("", left, y-2, ocr_source=source))
        draw.rectangle((left+x, y, left+155, y+height-1), fill=20)

    for i in range(15):
        row(30+25*i, 4)
    y = 405
    if kind == "rule":
        row(y, 24, role="body")
        y += 25
    elif kind == "pencil":
        row(y, 4, 38, source="page_understanding:ordinary_layout_role")
        entries[-1].ocr_oversized_cjk = True
        y += 41
    elif kind == "tail":
        y += 160
    if kind == "tail":
        draw.line((left+16, y, left-12, y+41), fill=110, width=5)
        lines.append(NS(y0=y-top, y1=y-top+14, role="entry", anchor_height=14,
                        anchor_width=14, anchor_x=5, first_x=5))
    else:
        row(y, 24, role="body")
        lines[-1].role = "entry"
        if kind == "pencil":
            lines[-1].anchor_x = lines[-1].first_x = 2
            lines[-1].anchor_width = 4
            draw.line((left+9, y, left+2, y+16), fill=155, width=5)
            row(y+26, 24, role="body")
        else:
            lines[-1].first_x = -5
            draw.line((left-5, y-65 if kind == "rule" else y+10, left-5, y+16),
                      fill=15, width=3)
    entries.append(Entry("", left, y, ocr_source="page_understanding:ordinary_layout_role"))
    col = NS(left=left, right=290, lines=lines, body_mode=NS(center=28, support=6),
             entry_modes=[NS(center=8, support=8)])
    layout = NS(columns=[col, NS(left=330)], indent_type="body", body_top=top,
                ordinary_line_height=20, transform=NS(kind="identity"))
    return image, AppSettings(dictionary_profile_id="cjk_visual", ocr_language="chi_sim"), layout, entries


@pytest.mark.parametrize(("kind", "reason"), [
    ("dot", "outside_mark"), ("rule", "outside_mark"),
    ("pencil", "pale_mark"), ("tail", "terminal_stroke"),
])
def test_only_unverified_margin_role_is_removed(kind, reason):
    image, settings, layout, entries = _page(kind)
    kept, events = suppress_margin_artifacts(image, settings, layout, entries)
    assert events == [{"column": 0, "y": entries[-1].y, "reason": reason}]
    assert len(kept) == len(entries) - 1
    assert all(a is b for a, b in zip(kept, entries[:-1], strict=True))


@pytest.mark.parametrize("case", [
    "bracket", "large", "single", "selected", "text", "other", "weak", "drift",
    "short_head", "rotated", "head_indent", "few_pairs", "body_shift", "intervening_gap",
])
def test_preserve_verified_or_ambiguous_rows(case):
    image, settings, layout, entries = _page("rule")
    candidate = entries[-1]
    col = layout.columns[0]
    if case == "bracket":
        candidate.ocr_source = "ordinary_bracket_pair"
    elif case == "large":
        candidate.ocr_oversized_cjk = True
    elif case == "single":
        candidate.ocr_single_cjk = True
    elif case == "selected":
        candidate.manually_selected = True
    elif case == "text":
        candidate.word = "a"
    elif case == "other":
        candidate.ocr_source = "ordinary_symbol_evidence"
    elif case == "weak":
        col.body_mode.support = 1
    elif case == "drift":
        col.lines[-3].anchor_x = 20
    elif case == "short_head":
        ImageDraw.Draw(image).line((55, candidate.y, 55, candidate.y+12), fill=140)
    elif case == "rotated":
        layout.transform.kind = "vertical-rl"
    elif case == "head_indent":
        layout.indent_type = "headword"
    elif case == "few_pairs":
        entries = entries[-4:]
    elif case == "body_shift":
        col.lines[-2].anchor_x = 2
    else:
        col.lines[-2].y1 -= 14
    assert suppress_margin_artifacts(image, settings, layout, entries) == (entries, [])


@pytest.mark.parametrize("kind", ["pencil", "tail"])
def test_protect_real_ink_next_to_pencil_or_below_whitespace(kind):
    image, settings, layout, entries = _page(kind)
    y = entries[-1].y
    draw = ImageDraw.Draw(image)
    if kind == "pencil":
        draw.line((58, y, 58, y+15), fill=60, width=3)
    else:
        draw.rectangle((82, y, 93, y+12), fill=50)
    assert suppress_margin_artifacts(image, settings, layout, entries) == (entries, [])
