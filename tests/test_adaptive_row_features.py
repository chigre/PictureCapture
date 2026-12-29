"""A learned row rule is advisory, conservative and page-separated."""
import pytest
from PIL import Image, ImageDraw

from picture_capture.profile.adaptive_row_features import (
    FEATURE_NAMES, learn_conservative_veto, row_witnesses, rule_matches, score_veto,
)


def row(page,matched,value):
    features={name:1. for name in FEATURE_NAMES}
    features["leading_height"]=value
    return {"page":page,"matched_reference":matched,"features":features}


def test_conservative_rule_preserves_known_matches_and_missing_witnesses():
    a=[row("a",True,1.) for _ in range(100)]+[row("a",False,3.) for _ in range(20)]
    b=[row("b",True,1.) for _ in range(50)]+[row("b",False,3.) for _ in range(5)]
    # A small spread creates candidate thresholds between the classes.
    for i,r in enumerate(a[-20:]):
        r["features"]["leading_height"]=2+i/20
    result=learn_conservative_veto(a,b)
    assert result["status"]=="candidate"
    assert result["discovery"]["lost_reference"]==0
    assert result["calibration"]["lost_reference"]==0
    assert result["calibration"]["removed_unmatched"]==5
    assert not rule_matches(None,result["rule"])
    assert score_veto([{"features":None,"matched_reference":True}],result["rule"])["lost_reference"]==0


def test_abstains_when_visual_evidence_is_not_discriminative():
    a=[row("a",True,1.) for _ in range(100)]+[row("a",False,1.) for _ in range(20)]
    b=[row("b",True,1.) for _ in range(50)]+[row("b",False,1.) for _ in range(5)]
    assert learn_conservative_veto(a,b)["status"]=="abstain"
    assert learn_conservative_veto(a[:3],b)["status"]=="insufficient_evidence"
    with pytest.raises(ValueError):
        learn_conservative_veto(a,[dict(r,page="a") for r in b])


def test_row_witnesses_never_uses_boundary_padding_as_evidence():
    with Image.new("L",(320,240),255) as image:
        draw=ImageDraw.Draw(image)
        for x in (10,35,60,130,160,190):
            draw.rectangle((x,70,x+14,90),fill=0)
            draw.rectangle((x,108,x+14,128),fill=0)
        out=row_witnesses(image,left=0,width=320,y=65,reference=32)
        assert out is not None and set(out)==set(FEATURE_NAMES)
        assert out["row_height"]>0 and out["following_gap"]>0
        assert row_witnesses(image,left=0,width=320,y=3,reference=32) is None
        assert row_witnesses(image,left=0,width=320,y=238,reference=32) is None
