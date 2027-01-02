import pytest
from PIL import Image,ImageDraw

from picture_capture.profile.adaptive_layout_groups import (
    classify_layout, discover_layout_groups, layout_distance, layout_signature,
    supported_mixture,
)


def page(kind, scale=1):
    image=Image.new("L",(600*scale,800*scale),255)
    draw=ImageDraw.Draw(image)
    spans={"left": [(40,200)],"right": [(400,560)],"both": [(40,200),(400,560)]}
    for y in range(80,740,25):
        for a,b in spans[kind]:
            draw.rectangle((a*scale,y*scale,b*scale,(y+6)*scale),fill=0)
    return image


def signature(kind, scale=1):
    with page(kind,scale) as image:
        return layout_signature(image)


def test_visual_groups_are_scale_robust_and_distinct():
    a,b,c,d=signature("left"),signature("left",2),signature("right"),signature("right",2)
    assert layout_distance(a,b)<.05 and layout_distance(c,d)<.05
    assert layout_distance(a,c)>.75
    groups=discover_layout_groups({4:d,0:a,2:c,1:b})
    assert groups==[[0,1],[2,4]] and supported_mixture(groups)


def test_frozen_assignment_does_not_fit_unknown_pages():
    known={0:signature("left"),1:signature("right")}
    groups=discover_layout_groups(known)
    assert classify_layout(signature("left",2),known,groups)["group"]==0
    assert classify_layout(signature("both"),known,groups)["status"]=="unseen"
    assert groups==[[0],[1]] and not supported_mixture(groups)


def test_complete_link_does_not_chain():
    def s(x):
        return {"density":.1,"x":[x,1-x],"y":[1.]}
    sig={0:s(0.),1:s(.2),2:s(.4)}
    assert discover_layout_groups(sig)==[[0,1],[2]]
    assert classify_layout(s(.2),sig,[[0],[2]])["status"]=="ambiguous"


@pytest.mark.parametrize("groups", [[],[[0,1]],[[0],[1,2]],[[0,1],[2,3],[4,5],[6,7]]])
def test_small_or_overly_complex_mixture_does_not_learn(groups):
    assert not supported_mixture(groups)


def test_blank_signature_is_finite():
    with Image.new("L",(50,80),255) as blank:
        sig=layout_signature(blank)
    assert sig["density"]==0 and sum(sig["x"])==sum(sig["y"])==0
    assert layout_distance(sig,signature("left"))>.25
