"""Learn same-row visual pairs from labels, not dictionary identity."""
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image, ImageDraw

from picture_capture.profile.adaptive_visual import anchor_patch, learn_attribute_pair
from picture_capture.ordinary.attribute_pair_layout import validate_attribute_pair_profile


def patches():
    pos,neg=[],[]
    for j in range(12):
        with Image.new("L",(590,180),255) as im:
            d=ImageDraw.Draw(im)
            x=140+j%3
            d.rectangle((x,55,x+28,83),outline=0,width=3)
            d.line((x,65,x+28,65),fill=0,width=3)
            d.line((x+12,55,x+12,83),fill=0,width=3)
            x+=95
            d.ellipse((x,55,x+28,83),outline=0,width=3)
            d.line((x+6,76,x+14,59,x+23,76),fill=0,width=3)
            p=anchor_patch(im,page=str(j//6),lane=0,left=0,width=590,y=20)
            pos.append(replace(p,y=20+j))
        if j<8:
            with Image.new("L",(590,180),255) as im:
                d=ImageDraw.Draw(im)
                d.rectangle((140,55,168,83),outline=0,width=3)
                d.line((140,65,168,65),fill=0,width=3)
                d.line((152,55,152,83),fill=0,width=3)
                n=anchor_patch(im,page=str(j//4),lane=1,left=0,width=590,y=20)
                neg.append(replace(n,y=20+j))
    return pos,neg


def test_learns_pair_rejecting_single_witness_and_is_disabled():
    pos,neg=patches()
    r=learn_attribute_pair(pos,neg)
    assert r["status"]=="candidate" and r["positive_coverage"]==1
    assert r["negative_firing"]==0 and not r["config"]["enabled"]
    validate_attribute_pair_profile(r["config"]["profile"])
    assert r==learn_attribute_pair(pos,neg)


def test_abstains_when_comparison_windows_share_the_same_pair():
    pos,neg=patches()
    neg=[replace(p,lane=2) for p in pos[:8]]
    assert learn_attribute_pair(pos,neg)["status"]=="abstain"


def test_requires_multiple_pages_distinct_samples_and_valid_pixels():
    pos,neg=patches()
    with pytest.raises(ValueError):
        learn_attribute_pair(pos[:2],neg)
    with pytest.raises(ValueError):
        learn_attribute_pair(pos,[replace(p,page="one") for p in neg])
    with pytest.raises(ValueError):
        learn_attribute_pair(pos,[pos[0],*neg[1:]])
    with pytest.raises(ValueError):
        learn_attribute_pair([replace(pos[0],pixels=np.zeros((1,1))),*pos[1:]],neg)
