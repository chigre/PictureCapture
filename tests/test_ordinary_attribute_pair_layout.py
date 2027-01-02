"""Independent layout anchors: both visual attributes required, no OCR."""
from PIL import Image, ImageDraw
import pytest

from picture_capture.ordinary.attribute_pair_layout import (
    AttributePairHit, capture_attribute_pair_profile,
    match_attribute_pair_layout, refine_attribute_pair_separators,
    validate_attribute_pair_profile,
)


def glyphs():
    a=Image.new("L",(30,30),255)
    b=Image.new("L",(30,30),255)
    d=ImageDraw.Draw(a)
    d.rectangle((3,2,26,27),outline=0,width=3)
    d.line((3,11,26,11),fill=0,width=3)
    d.line((11,3,11,27),fill=0,width=3)
    d=ImageDraw.Draw(b)
    d.ellipse((2,2,27,27),outline=0,width=3)
    d.line((8,21,15,7,22,21),fill=0,width=3)
    return a,b


def fixture():
    a,b=glyphs()
    page=Image.new("L",(900,600),255)
    for x,y in [(80,110),(380,210),(680,310)]:
        page.paste(a,(x,y))
        page.paste(b,(x+52,y))
    # One isolated first attribute; and two attributes with mismatched Y.
    page.paste(a,(80,400))
    page.paste(b,(132,460))
    profile=capture_attribute_pair_profile(page,lane_left=0,lane_width=300,
        anchor_y=80,first_box=(80,110,110,140),second_box=(132,110,162,140))
    a.close()
    b.close()
    return page,profile


def test_attribute_pair_detects_without_left_glyph_or_row_candidates():
    page,profile=fixture()
    with page:
        hits=match_attribute_pair_layout(page,[0,300,600],[300]*3,profile,threshold=.90)
        assert [(h.column,h.y) for h in hits]==[(0,80),(1,180),(2,280)]
        assert all(q.separator_y==q.hit.y for q in refine_attribute_pair_separators(page,hits,[300]*3,profile))


def test_attribute_pair_rejects_wrong_geometry_and_bottom():
    page,profile=fixture()
    with page:
        hits=match_attribute_pair_layout(page,[0,300,600],[300]*3,profile,threshold=.90,bottom=240)
        assert [h.column for h in hits]==[0,1]
        with pytest.raises(ValueError):
            match_attribute_pair_layout(page,[0],[0],profile)
        with pytest.raises(ValueError):
            match_attribute_pair_layout(page,[0],[300],profile,threshold=float("nan"))
        profile["samples"][0]["bitmap"]="00"
        with pytest.raises(ValueError):
            validate_attribute_pair_profile(profile)


def test_refinement_never_certifies_ink_crossing():
    page,profile=fixture()
    hit=AttributePairHit(0,0,80,95,125,147,125,.99,.99)
    with page:
        ImageDraw.Draw(page).rectangle((4,74,294,86),fill=0)
        result=refine_attribute_pair_separators(page,[hit],[300],profile)[0]
        assert result.coarse_ink_count>0
        assert result.separator_y is None
        ImageDraw.Draw(page).rectangle((4,74,294,86),fill=255)
        ImageDraw.Draw(page).line((4,80,294,80),fill=0)
        result=refine_attribute_pair_separators(page,[hit],[300],profile)[0]
        assert result.separator_y==78


def test_indexed_engine_matches_legacy_whole_page(monkeypatch):
    from picture_capture.ordinary import attribute_pair_layout as layout
    from test_attribute_peak_index import legacy_nms, legacy_pairs

    page,profile=fixture()
    with page:
        actual=layout.match_attribute_pair_layout(page,[0,300,600],[300]*3,profile,threshold=.90)
        actual_separators=layout.refine_attribute_pair_separators(page,actual,[300]*3,profile)
        monkeypatch.setattr(layout,"suppress_nearby_peaks",legacy_nms)
        monkeypatch.setattr(layout,"same_row_peak_pairs",legacy_pairs)
        expected=layout.match_attribute_pair_layout(page,[0,300,600],[300]*3,profile,threshold=.90)
        assert actual==expected
        assert actual_separators==layout.refine_attribute_pair_separators(page,expected,[300]*3,profile)
