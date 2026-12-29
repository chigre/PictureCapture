"""Fusion is explainable, bounded and never deletes existing annotations."""
from types import SimpleNamespace as NS

from PIL import Image

from picture_capture.profile.adaptive_bundle import create_bundle, make_model
from picture_capture.profile.adaptive_review import fuse_observations, review_adaptive_page
from test_ordinary_attribute_pair_layout import fixture
from test_ordinary_attribute_pair_workflow import core_fixture


def obs(model,y,column=0,safe=True):
    return dict(model_id=model,kind="attribute_pair",column=column,x=column*300,
                y=y,separator_y=y if safe else None)


def test_fusion_keeps_transitive_or_same_model_conflicts():
    groups=fuse_observations([obs("a",100),obs("b",110),obs("c",120),
                              obs("a",200),obs("a",205),
                              obs("a",300),obs("b",303,safe=False),
                              obs("b",300,column=1)],tolerance=12)
    assert [g["status"] for g in groups]==[
        "ambiguous","ambiguous","corroborated","single_witness"]
    assert len(groups[0]["members"])==3
    assert groups[0]["separator_y"] is None and groups[2]["separator_y"] is None
    assert all(not g["publication_authorized"] for g in groups)


def test_real_pair_adapter_and_existing_annotations_remain_review_only():
    page,profile=fixture()
    core,effective=core_fixture()
    effective.character_height=32
    bundle=create_bundle([make_model("attribute_pair",
        {"version":1,"enabled":False,"threshold":.90,"profile":profile})])
    existing=[NS(x=0,y=80,word="head"),NS(x=0,y=140,word="manual split")]
    with page:
        report=review_adaptive_page(page,None,bundle,existing,core=core)
        assert report["complete"] and len(report["groups"])==3
        assert len(report["comparison"]["matched"])==1
        assert len(report["comparison"]["new_candidates"])==2
        assert report["comparison"]["existing_only_preserve"][0]["word"]=="manual split"
        assert not report["publication_authorized"]
        assert [e.word for e in existing]==["head","manual split"]
        effective.layout_mask_illustrations=True
        report=review_adaptive_page(page,None,bundle,existing,core=core)
        assert not report["complete"] and report["comparison_is_partial"]
        assert report["models"][0]["status"]=="unsupported"
        assert len(report["comparison"]["existing_only_preserve"])==2
