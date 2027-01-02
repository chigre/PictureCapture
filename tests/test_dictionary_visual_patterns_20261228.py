from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageDraw
import pytest

from picture_capture.detection.dictionary_patterns import make_pattern, match_dictionary_patterns, normalized_correlation
from picture_capture.persistence.dictionary_patterns import read_patterns, save_patterns


def glyph(kind):
    image=Image.new("L",(30,32),255)
    draw=ImageDraw.Draw(image)
    if kind=="auxiliary":
        draw.rectangle((2,2,27,29),outline=0,width=3)
        draw.line((4,10,25,10),fill=0,width=3)
        draw.line((14,4,14,28),fill=0,width=3)
        draw.line((4,20,25,20),fill=0,width=3)
    else:
        draw.rectangle((2,6,15,15),outline=0,width=2)
        draw.rectangle((2,20,15,29),outline=0,width=3)
        draw.line((20,2,27,2,27,12,22,16,27,20,20,20,20,30),fill=0,width=3)
    return image


def test_correlation_finds_exact_location():
    a=np.zeros((50,60),dtype=float)
    t=np.array([[1,0,1],[0,1,1],[1,1,0]],dtype=float)
    a[17:20,29:32]=t
    result=normalized_correlation(a,t)
    assert np.unravel_index(np.argmax(result),result.shape)==(17,29)
    assert result[17,29]==pytest.approx(1.)


def test_visual_patterns_match_selected_columns_without_ocr(tmp_path):
    width=900
    a,b=glyph("auxiliary"),glyph("section")
    samples=[make_pattern(a,width,"auxiliary"),make_pattern(b,width,"section")]
    save_patterns(tmp_path,samples,.82)
    samples,threshold=read_patterns(tmp_path)
    geo=SimpleNamespace(column_starts=[0,300,600],column_widths=[300]*3)
    with Image.new("L",(width,500),255) as page:
        page.paste(a,(130,70))
        page.paste(a,(430,200))
        page.paste(a,(730,300))
        page.paste(b,(130,25)) # wrong column
        page.paste(b,(430,100))
        page.paste(b,(430,400))
        heads,section,warnings=match_dictionary_patterns(page,geo,samples,mode="both",threshold=threshold)
        assert [(h.column_index,round(h.top_v/10)*10) for h in heads]==[(0,70),(1,200),(2,300)]
        assert section.column_index==1 and abs(section.top_v-102)<=4
        assert not warnings
        with pytest.raises(ValueError):
            match_dictionary_patterns(page,geo,samples[:1],mode="both")
    a.close()
    b.close()


def test_missing_sample_and_even_columns():
    with Image.new("L",(900,500),255) as image, glyph("section") as sample:
        geo=SimpleNamespace(column_starts=[0,450],column_widths=[450,450])
        hits,section,warnings=match_dictionary_patterns(image,geo,[make_pattern(sample,900,"section")],mode="section")
        assert not hits and section is None and warnings


def test_tiled_fft_preserves_matches_across_tile_boundary(monkeypatch):
    from picture_capture.detection import dictionary_patterns as patterns
    monkeypatch.setattr(patterns, "TILE_ROWS", 12)
    rng = np.random.default_rng(42)
    a = rng.random((47, 53))
    template = a[11:19, 29:38].copy()
    full = patterns.normalized_correlation(a, template, min_std=patterns.MIN_INK_STD)
    tiled = patterns._tiled_correlation(a, template)
    np.testing.assert_allclose(tiled, full, atol=1e-6)
    assert np.unravel_index(np.argmax(tiled), tiled.shape) == (11, 29)


def test_calibrated_column_position_excludes_same_glyph_in_body():
    geo = SimpleNamespace(column_starts=[0, 300, 600], column_widths=[300]*3)
    with glyph("auxiliary") as sample, Image.new("L", (900, 500), 255) as page:
        page.paste(sample, (135, 100))
        page.paste(sample, (240, 220))  # same glyph, wrong relative position
        page.paste(sample, (435, 310))
        calibrated = make_pattern(sample, 900, "auxiliary", column_center=.5)
        hits, _, _ = match_dictionary_patterns(page, geo, [calibrated], mode="auxiliary")
        assert [(h.column_index, round(h.top_v/10)*10) for h in hits] == [(0,100),(1,310)]


def test_blank_and_nearly_flat_windows_are_not_matches():
    from picture_capture.detection import dictionary_patterns as patterns
    rng = np.random.default_rng(9)
    t = rng.random((9, 11))
    a = np.full((25, 30), .5)
    a[5:14, 6:17] += t * .001
    scores = patterns.normalized_correlation(a, t, min_std=patterns.MIN_INK_STD)
    assert float(scores.max()) == 0.


def test_visual_match_at_search_band_boundary():
    geo = SimpleNamespace(column_starts=[0,300,600],column_widths=[300]*3)
    with glyph("auxiliary") as sample, Image.new("L", (900, 500), 255) as page:
        # Center near the original 18% band edge; glyph extends beyond it.
        page.paste(sample,(42,100))
        hits,_,_=match_dictionary_patterns(page,geo,[make_pattern(sample,900,"auxiliary")],mode="auxiliary")
        assert len(hits)==1 and abs(hits[0].top_v-102)<=4


def test_pattern_settings_reject_malformed_payload_and_position(tmp_path):
    import json
    from picture_capture.persistence.dictionary_patterns import FILENAME
    path=tmp_path/FILENAME
    path.write_text("[]",encoding="utf-8")
    with pytest.raises(ValueError):
        read_patterns(tmp_path)
    with glyph("section") as sample:
        with pytest.raises(ValueError):
            make_pattern(sample,900,"section",column_center=1.1)
        valid=make_pattern(sample,900,"section",column_center=.57)
    save_patterns(tmp_path,[valid],.9)
    assert read_patterns(tmp_path)==([valid],.9)
    assert json.loads(path.read_text(encoding="utf-8"))["version"]==1


def test_header_matches_allowed_but_footer_excluded():
    geo = SimpleNamespace(column_starts=[0,300,600],column_widths=[300]*3,top=100,bottom=400)
    with glyph("section") as sample, Image.new("L",(900,500),255) as page:
        page.paste(sample,(430,440))
        patterns=[make_pattern(sample,900,"section")]
        _,sec,_=match_dictionary_patterns(page,geo,patterns,mode="section")
        assert sec is None
        page.paste(sample,(430,20))
        _,sec,_=match_dictionary_patterns(page,geo,patterns,mode="section")
        assert sec is not None and abs(sec.top_v-22)<=4


def test_refine_match_box_only_trims_internal_whitespace():
    from picture_capture.detection.dictionary_patterns import PatternHit, _refine_hit_box
    with glyph("auxiliary") as sample, Image.new("L",(100,100),255) as page:
        page.paste(sample,(20,30))
        hit=PatternHit(0,30,20,30,32,.93,"画图案")
        refined=_refine_hit_box(page,hit)
        assert (refined.x,refined.top_v,refined.width,refined.height)==(22,32,26,28)
        assert refined.score==hit.score


def test_independent_thresholds_persist_and_legacy_compatible(tmp_path):
    from picture_capture.detection.dictionary_patterns import role_thresholds
    from picture_capture.persistence.dictionary_patterns import FILENAME
    with glyph("auxiliary") as sample:
        patterns=[make_pattern(sample,900,"auxiliary")]
    save_patterns(tmp_path,patterns,.82)
    old=read_patterns(tmp_path)
    assert old==(patterns,.82)
    thresholds={"auxiliary":.82,"section":.94}
    save_patterns(tmp_path,patterns,thresholds,expected=old)
    assert read_patterns(tmp_path)==(patterns,thresholds)
    before=(tmp_path/FILENAME).read_bytes()
    with pytest.raises(RuntimeError):
        save_patterns(tmp_path,patterns,.9,expected=old)
    assert (tmp_path/FILENAME).read_bytes()==before
    with pytest.raises(ValueError):
        role_thresholds({"auxiliary":.82})
    with pytest.raises(ValueError):
        role_thresholds({"auxiliary":.82,"section":float("nan")})


def test_both_mode_uses_independent_role_thresholds(monkeypatch):
    from picture_capture.detection import dictionary_patterns as patterns
    calls=[]
    def match_band(image,sample,left,right,column,threshold,**kw):
        calls.append((sample["role"],column,threshold))
        return []
    monkeypatch.setattr(patterns,"_match_band",match_band)
    with glyph("auxiliary") as a,glyph("section") as b,Image.new("L",(900,500),255) as page:
        samples=[make_pattern(a,900,"auxiliary"),make_pattern(b,900,"section")]
        geo=SimpleNamespace(column_starts=[0,300,600],column_widths=[300]*3)
        match_dictionary_patterns(page,geo,samples,mode="both",threshold={"auxiliary":.82,"section":.94})
    assert calls==[("auxiliary",0,.82),("auxiliary",1,.82),("auxiliary",2,.82),("section",1,.94)]


def test_section_calibration_covers_wide_variant_heading_without_widening_auxiliary():
    """Real HZH0038: a variant heading moves 部 from .619 to .853 of its lane."""
    geo=SimpleNamespace(column_starts=[0,300,600],column_widths=[300]*3,bottom=500)
    with glyph("section") as section,glyph("auxiliary") as aux,Image.new("L",(900,500),255) as page:
        section_sample=make_pattern(section,900,"section",column_center=.6195)
        aux_sample=make_pattern(aux,900,"auxiliary",column_center=.6195)
        page.paste(section,(541,100))  # center .853; beyond old .8395 upper bound
        page.paste(section,(241,200))  # not the middle lane
        page.paste(aux,(241,300))      # auxiliary must retain tighter bound
        heads,sec,warnings=match_dictionary_patterns(page,geo,[section_sample,aux_sample],mode="both")
        assert sec is not None and sec.column_index==1 and abs(sec.top_v-102)<=4
        assert not heads
        assert not warnings
