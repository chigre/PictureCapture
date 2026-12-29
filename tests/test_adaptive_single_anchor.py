"""Single-prefix discovery must generalize across pages and abstain safely."""
from dataclasses import replace

from PIL import Image, ImageDraw
import pytest

from picture_capture.profile.adaptive_visual import anchor_patch
from picture_capture.profile.adaptive_single_anchor import (
    learn_single_anchor, match_single_anchor, validate_single_anchor,
)


def draw_prefix(image,x,y):
    d=ImageDraw.Draw(image)
    d.ellipse((x,y,x+20,y+20),outline=0,width=3)
    d.line((x+5,y+10,x+15,y+10),fill=0,width=3)


def patches():
    pos,neg=[],[]
    for j in range(12):
        with Image.new("L",(590,180),255) as image:
            draw_prefix(image,16+j%2,32)
            ImageDraw.Draw(image).rectangle((65,32,90,52),fill=0)
            p=anchor_patch(image,page=str(j//4),lane=0,left=0,width=590,y=20)
            pos.append(replace(p,y=20+j))
        if j<8:
            with Image.new("L",(590,180),255) as image:
                ImageDraw.Draw(image).rectangle((65,32,90,52),fill=0)
                n=anchor_patch(image,page=str(j//4),lane=1,left=0,width=590,y=20)
                neg.append(replace(n,y=20+j))
    return pos,neg


def test_discovers_prefix_and_scans_unseen_page():
    pos,neg=patches()
    result=learn_single_anchor(pos,neg)
    assert result["status"]=="candidate"
    assert result["positive_coverage"]==1 and result["comparison_firing"]==0
    profile=validate_single_anchor(result["profile"])
    with Image.new("L",(1180,500),255) as page:
        for x,y in [(16,82),(606,282),(200,350)]:
            draw_prefix(page,x,y)
        hits=match_single_anchor(page,[0,590],[590,590],profile)
        assert len(hits)==2
        assert [(h.column,h.x) for h in hits]==[(0,0),(1,590)]
        assert abs(hits[0].y-70)<=3 and abs(hits[1].y-270)<=3
        assert len(match_single_anchor(page,[0,590],[590,590],profile,bottom=200))==1
        with pytest.raises(ValueError):
            match_single_anchor(page,[0,500],[590,590],profile)


def test_abstains_for_shared_prefix_and_invalid_sample():
    pos,neg=patches()
    assert learn_single_anchor(pos,[replace(p,lane=2) for p in pos[:8]])["status"]=="abstain"
    with pytest.raises(ValueError):
        learn_single_anchor(pos[:2],neg)
    with pytest.raises(ValueError):
        learn_single_anchor(pos,[pos[0],*neg[1:]])
