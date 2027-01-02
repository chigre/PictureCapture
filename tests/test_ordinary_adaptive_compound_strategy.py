"""Automatic compound-head strategy uses repeated evidence, not dictionary identity."""
from types import SimpleNamespace as NS

import numpy as np
import pytest
from PIL import Image

from picture_capture.models import AppSettings
from picture_capture.ordinary import compound_heads as compound


def settings():
    return AppSettings(
        ordinary_compound_head_enabled=False, ordinary_compound_head_auto_enabled=True,
        profile_cjk_allow_single_headword=True, profile_cjk_allow_bracketed_headword=False,
        profile_allow_ordinary_left_edge=False, profile_allow_numbered_prefix=False,
        profile_allow_marker_prefix=False, profile_entry_marker_symbols="",
        profile_symbol_templates_json='{"version":1,"samples":[]}',
    )


def page(counts, *, ordinary_only=False):
    """Generate isolated heads with dual attributes plus ordinary definition rows."""
    width, height = 620 * len(counts), max(1, max(counts)) * 170 + 100
    ink = np.zeros((height, width), dtype=bool)
    cols = []
    for index, n in enumerate(counts):
        left = index * 620 + 25
        rows = []
        for i in range(n):
            y = 20 + i * 170
            if not ordinary_only:
                ink[y:y+28, left+2:left+43] = True
                ink[y+35:y+65, left+7:left+44] = True
                ink[y-2:y+10, left+100:left+160] = True
                ink[y+32:y+50, left+100:left+240] = True
            else:
                ink[y:y+28, left+2:left+43] = True
                ink[y:y+28, left+100:left+240] = True
                ink[y+35:y+60, left+100:left+240] = True
            for offset in (80, 120):
                ink[y+offset:y+offset+25, left+2:left+240] = True
            rows.extend(NS(y0=y+offset, y1=y+offset+24, role="body")
                        for offset in (0, 35, 80, 120))
        cols.append(NS(left=left, right=left+570, lines=rows))
    layout = NS(indent_type="none", transform=NS(kind="identity"),
                ordinary_line_height=40, body_top=0, body_bottom=height, columns=cols)
    return Image.fromarray(np.where(ink, 0, 255).astype(np.uint8)), layout


@pytest.mark.parametrize("counts", [(9, 0, 0), (8, 8, 8), (6,)])
def test_repeated_compound_page_selects_and_reuses_same_rows(counts, monkeypatch):
    image, layout = page(counts)
    with image:
        probe = compound.select_compound_head_strategy(image, layout, settings(), cjk=True)
        assert probe.selected and probe.reason == "repeated_compound_structure"
        assert probe.statistics["matched"] == sum(counts)
        monkeypatch.setattr(compound, "find_compound_heads",
                            lambda *a, **kw: pytest.fail("must reuse selector observations"))
        diagnostics = []
        assert compound.apply_compound_head_roles(image, layout, settings(),
                                                   diagnostics=diagnostics, probe=probe) == sum(counts)
    assert len(diagnostics) == sum(counts)
    assert sum(line.role == "entry" for col in layout.columns for line in col.lines) == sum(counts)


@pytest.mark.parametrize("case", ["too_few", "normal", "mixed", "brackets", "rtl",
                                  "disabled", "symbol", "indent", "non_cjk"])
def test_ambiguous_or_incompatible_page_keeps_legacy(case):
    image, layout = page((3,) if case == "too_few" else (8, 8), ordinary_only=case=="normal")
    configured = settings()
    if case == "mixed":
        layout.columns[1].lines.extend(NS(y0=10000+i*40, y1=10030+i*40, role="body")
                                       for i in range(100))
    elif case == "brackets":
        configured.profile_cjk_allow_bracketed_headword = True
    elif case == "rtl":
        configured.layout_text_direction = "rtl"
    elif case == "disabled":
        configured.ordinary_compound_head_auto_enabled = False
    elif case == "symbol":
        configured.profile_entry_marker_symbols = "◆"
    elif case == "indent":
        layout.indent_type = "body"
    with image:
        decision = compound.select_compound_head_strategy(image, layout, configured,
                                                           cjk=case!="non_cjk")
    assert not decision.selected
    assert decision.diagnostic()["selected"] == "legacy"
    assert all(line.role == "body" for col in layout.columns for line in col.lines)


def test_manual_override_and_auto_setting_round_trip(tmp_path):
    from picture_capture.profile.dictionary import write_project_profile, apply_project_profile_components
    from picture_capture.profile.indent_ui import apply_indent_type_label
    image, layout = page((1,))
    configured = settings()
    configured.ordinary_compound_head_enabled = True
    configured.ordinary_compound_head_auto_enabled = False
    apply_indent_type_label(configured, "无明显缩进")
    with image:
        result = compound.select_compound_head_strategy(image, layout, configured, cjk=True)
    assert result.selected and result.reason == "manual_override"
    path = tmp_path / "settings.json"
    configured.to_json(path)
    assert AppSettings.from_json(path).ordinary_compound_head_auto_enabled is False
    profile = tmp_path / "dictionary_profile.json"
    write_project_profile(profile, configured, force=True)
    restored = AppSettings()
    apply_project_profile_components(profile, restored)
    assert restored.ordinary_compound_head_auto_enabled is False
    assert restored.ordinary_compound_head_enabled is True

def test_short_page_additive_recovery_never_overwrites_or_duplicates_legacy_entries():
    image, layout = page((3,))
    configured = settings()
    column = layout.columns[0]
    column.lines[0].role = "entry"  # existing start of the first head
    column.lines[5].role = "entry"  # existing start inside the second head
    with image:
        probe = compound.select_compound_head_strategy(image, layout, configured, cjk=True)
        assert not probe.selected
        assert probe.reason == "local_compound_support"
        assert probe.supplemental_columns == (0,)
        diagnostics = []
        assert compound.apply_compound_head_roles(
            image, layout, configured, probe=probe, diagnostics=diagnostics,
            supplemental=True,
        ) == 1
    assert [i for i, line in enumerate(column.lines) if line.role == "entry"] == [0, 5, 8]
    assert [row["status"] for row in diagnostics] == [
        "existing_entry_conflict", "existing_entry_conflict", "accepted",
    ]


def test_local_recovery_is_column_specific_and_mixed_profile_still_blocks():
    image, layout = page((8, 8))
    layout.columns[1].lines.extend(
        NS(y0=10000+i*40, y1=10030+i*40, role="body") for i in range(100)
    )
    configured = settings()
    with image:
        probe = compound.select_compound_head_strategy(image, layout, configured, cjk=True)
        assert not probe.selected and probe.supplemental_columns == (0,)
        assert compound.apply_compound_head_roles(
            image, layout, configured, probe=probe, supplemental=True,
        ) == 8
        configured.profile_cjk_allow_bracketed_headword = True
        blocked = compound.select_compound_head_strategy(image, layout, configured, cjk=True)
        assert not blocked.selected and not blocked.supplemental_columns
    assert all(line.role == "body" for line in layout.columns[1].lines)


def test_scale_retry_requires_independent_dominant_row_evidence(monkeypatch):
    # The page fixture has true compound glyphs of 65 px and two attributes.
    # A deliberately underestimated physical scale splits the glyphs. The
    # independently repeated 35 px rows permit one alternate observation.
    image, layout = page((8,))
    configured = settings()
    layout.ordinary_line_height = 25
    for row in layout.columns[0].lines:
        row.y1 = row.y0 + 35
    with image:
        probe = compound.select_compound_head_strategy(image, layout, configured, cjk=True)
    assert probe.selected
    assert probe.reason == "repeated_compound_structure_scale_recovery"
    assert probe.reference == 35
    assert probe.statistics["matched"] == 8
    assert probe.statistics["scale_retry"]["accepted"] is True
    assert layout.ordinary_line_height == 25


def test_scale_retry_does_not_treat_large_glyph_majority_as_new_body_scale():
    image, layout = page((8,))
    with image:
        layout.ordinary_line_height = 40
        for index, row in enumerate(layout.columns[0].lines):
            row.y1 = row.y0 + (40 if index % 3 == 0 else 65)
        assert compound._independent_reference(layout) is None


def test_final_compound_audit_detects_missing_and_crossing_without_changing_entries():
    understanding = NS(
        layout=NS(transform=NS(kind="identity"), ordinary_line_height=40,
                  columns=[NS(left=25), NS(left=645)]),
        ordinary_strategy={"ordinary_reference_height": 40, "accepted_envelopes": [
            [1, 50, 50, 110], [1, 200, 200, 260],
            [2, 50, 50, 110], [2, 200, 200, 260],
        ]},
    )
    entries = [NS(x=25, y=45), NS(x=25, y=215), NS(x=645, y=50)]
    before = [(e.x, e.y) for e in entries]
    report = compound.audit_compound_output(understanding, entries)
    assert report["proven_heads"] == 4
    assert report["matched_final_lines"] == 3
    assert report["missing_or_filtered"] == 1
    assert report["separator_inside_glyph"] == 1
    assert [(e.x, e.y) for e in entries] == before
    assert [r["status"] for r in report["issues"]] == [
        "separator_inside_glyph", "missing_or_filtered",
    ]



@pytest.mark.parametrize("scale", [1, 2, 3])
@pytest.mark.parametrize("case", ["three_strokes", "four_strokes", "short_broad", "disjoint",
                                  "wide_gap", "narrow", "single_attribute", "misaligned",
                                  "ordinary_rows"])
def test_contextual_shape_recovery_requires_full_aligned_evidence(scale, case):
    r = 70
    ink = np.zeros((350, 900), dtype=bool)
    groups = [(40, 52), (73, 110), (134, 147)]
    if case == "four_strokes":
        groups = [(40, 49), (67, 78), (96, 107), (126, 150)]
    elif case == "short_broad":
        groups = [(40, 140)]
    elif case == "wide_gap":
        groups = [(40, 52), (80, 110), (134, 147)]
    elif case == "ordinary_rows":
        groups = [(40, 84), (110, 154)]
    for j, (a, b) in enumerate(groups):
        x0, x1 = (62, 183)
        if case == "disjoint" and j == 1:
            x0, x1 = 140, 210
        if case == "narrow":
            x0, x1 = 90, 131
        ink[a:b, x0:x1] = True
    offset = 20 if case == "misaligned" else 0
    ink[38+offset:78+offset, 230:350] = True
    if case != "single_attribute":
        ink[106+offset:161+offset, 230:500] = True
    scaled = ink.repeat(scale, axis=0).repeat(scale, axis=1)
    result = compound._recover_attribute_aligned_shapes(
        scaled, 58*scale, 870*scale, r*scale,
        minimum_height_ratio=1.5, lane_width_ratio=1.9, strict=[],
    )
    if case in {"three_strokes", "four_strokes", "short_broad"}:
        assert len(result) == 1
        box, reason, gap = result[0]
        assert box == (62*scale, groups[0][0]*scale, 183*scale, groups[-1][1]*scale)
        assert (gap > 0) is (case != "short_broad")
        assert reason == ("broad_glyph_aligned_attribute_extent" if case == "short_broad"
                          else "aligned_multiple_horizontal_strokes")
    else:
        assert result == []


def test_sparse_column_with_long_definition_uses_two_independent_peers():
    image, layout = page((8, 8, 8))
    # Real long definitions are represented by additional in-body physical
    # rows. The image itself is deliberately synthetic; no page identity.
    layout.columns[0].lines.extend(
        NS(y0=850+i*8, y1=858+i*8, role="body") for i in range(32))
    with image:
        configured = settings()
        probe = compound.select_compound_head_strategy(image, layout, configured, cjk=True)
        assert not probe.selected
        assert probe.supplemental_columns == (0, 1, 2)
        assert probe.statistics["sparse_compound_columns"] == [0]
        assert compound.apply_compound_head_roles(
            image, layout, configured, probe=probe, supplemental=True) == 24


def test_shape_recovery_does_not_authorize_routing_or_replace_strict_rows(monkeypatch):
    image, layout = page((8,))
    configured = settings()
    with image:
        probe = compound.select_compound_head_strategy(image, layout, configured, cjk=True)
        assert probe.selected and probe.statistics["matched"] == 8
        col = layout.columns[0]
        existing = probe.columns[0][3][0][0]
        # One hypothesis conflicts with a strict row, another has no row,
        # and one aligns with a still-unclaimed physical row.
        monkeypatch.setattr(compound, "_recover_attribute_aligned_shapes",
            lambda *a, **kw: [
                ((28, existing.y0, 68, existing.y0+60), "aligned_multiple_horizontal_strokes", 10),
                ((28, 99999, 68, 100059), "aligned_multiple_horizontal_strokes", 10),
                ((28, 100, 68, 160), "aligned_multiple_horizontal_strokes", 10),
            ])
        compound._recover_observed_shapes(probe, np.zeros((image.height,image.width), bool), configured)
        assert probe.statistics["matched"] == 8
        assert probe.statistics["shape_recovery_matched"] == 1
        assert len(probe.columns[0][3]) == 9
        assert compound.apply_compound_head_roles(image, layout, configured, probe=probe) == 9
        assert (1, 100, 99) in probe.protected_stroke_anchors
        no_authority = compound.CompoundPageProbe()
        assert compound._recover_observed_shapes(no_authority, None, configured) is no_authority
        assert not no_authority.shape_recoveries


@pytest.mark.parametrize("case", ["sparse_repeated", "unmatched", "one_peer", "missing_lane"])
def test_sparse_page_additive_gate_requires_independent_repeated_lanes(case):
    # Long definitions dilute the first lane's density. Each lane contains
    # a sparse but valid strict candidate, so old local coverage/height
    # gates do not authorize a recovery.
    counts = (7, 13, 15) if case != "one_peer" else (7, 7, 15)
    if case == "missing_lane":
        counts = (0, 13, 15)
    probe = compound.CompoundPageProbe(reference=70)
    for index, (count, total) in enumerate(zip(counts, (54, 49, 44))):
        lines = [NS(y0=i*150, y1=i*150+70, role="body") for i in range(total)]
        boxes = [(10, i*150, 120, i*150+(84 if i==0 else 120)) for i in range(count)]
        matches = list(zip(lines[:count], boxes))
        if case == "unmatched" and index == 0:
            boxes.append((10, 9000, 120, 9120))
        probe.columns.append((index, NS(lines=lines), boxes, matches))
    result = compound._evaluate_probe(probe)
    assert not result.selected
    if case == "sparse_repeated":
        assert result.supplemental_columns == (0, 1, 2)
        assert result.statistics["sparse_page_additive_recovery"] is True
    else:
        assert not result.statistics.get("sparse_page_additive_recovery")
        assert not result.supplemental_columns


@pytest.mark.parametrize("scale", [1, 2])
@pytest.mark.parametrize("case", ["attributes", "clipped_prose", "short_spacing", "tall_prose"])
def test_sparse_pair_witness_distinguishes_adjacent_prose(scale, case):
    ink = np.zeros((320, 900), dtype=bool)
    box = (45, 50, 150, 170)
    bands = [(52,94), (119,171)]
    if case == "clipped_prose":
        bands = [(26,36), (50,120)]
    elif case == "short_spacing":
        bands = [(52,76), (90,132)]
    elif case == "tall_prose":
        bands = [(25,99), (106,177)]
    for a,b in bands:
        ink[a:b, 240:430] = True
    scaled = ink.repeat(scale, axis=0).repeat(scale, axis=1)
    assert compound._coherent_attribute_pair(
        scaled, 40*scale, 850*scale, tuple(v*scale for v in box),
        70*scale, 2.0,
    ) is (case == "attributes")
