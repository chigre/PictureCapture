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
