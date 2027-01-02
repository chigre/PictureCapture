from dataclasses import dataclass

import pytest

from picture_capture.profile.adaptive_learning_session import (
    ProjectLearningSession, split_confirmed_pages, _gate, _totals,
)


def test_splits_are_fixed_disjoint_and_interleaved():
    result=split_confirmed_pages(range(9),20)
    assert result==dict(discovery=[0,3,6],calibration=[1,4,7],holdout=[2,5,8])
    with pytest.raises(ValueError):
        split_confirmed_pages([0]*9,20)
    with pytest.raises(ValueError):
        split_confirmed_pages(range(8),20)


def test_gate_needs_enough_reference_and_rejects_partial():
    row=dict(tp=12,fp=0,fn=0,unresolved=12,ambiguous=0,partial=False)
    assert _gate(_totals([row]*3))
    assert not _gate(_totals([row]*2))
    assert not _gate(_totals([row,row,dict(row,partial=True)]))
    assert not _gate(_totals([row,row,dict(row,ambiguous=1)]))


@dataclass
class Settings:
    character_height:int=32


def test_freeze_before_holdout_and_no_recommendation_on_stop(tmp_path,monkeypatch):
    session=ProjectLearningSession([tmp_path/f"{i}.png" for i in range(9)],range(9),Settings())
    with pytest.raises(RuntimeError):
        session.step(("holdout",2))
    session._discover()
    report=session.report(stopped=True)
    assert not report["complete"] and report["recommended_bundle"] is None
    assert session.phase=="abstain"
    assert session.step(session.plan[0])["status"]=="skipped"
    with pytest.raises(RuntimeError):
        session.step(session.plan[0])


def _synthetic_project(tmp_path):
    from PIL import Image,ImageDraw
    from picture_capture.io.formats import serialize_pdic_text,pdic_path
    from picture_capture.models import Entry
    from test_ordinary_attribute_pair_workflow import core_fixture
    core,effective=core_fixture()
    effective.column_width=590
    effective.character_height=32
    from types import SimpleNamespace as NS
    geometry=NS(column_starts=[0,590],column_widths=[590,590],top=0,bottom=1510)
    core.derive_geometry=lambda *args:geometry
    paths=[]
    for i in range(9):
        page=tmp_path/f"page{i:02d}.png"
        entries=[]
        with Image.new("L",(1180,1530),255) as image:
            draw=ImageDraw.Draw(image)
            for left in (0,590):
                for k in range(6):
                    y=70+k*230
                    entries.append(Entry(word=f"word{k}",x=left,y=y))
                    x=left+16
                    draw.ellipse((x,y+12,x+20,y+32),outline=0,width=3)
                    draw.line((x+5,y+22,x+15,y+22),fill=0,width=3)
                    x=left+140
                    draw.rectangle((x,y+42,x+28,y+70),outline=0,width=3)
                    draw.line((x,y+52,x+28,y+52),fill=0,width=3)
                    draw.line((x+12,y+42,x+12,y+70),fill=0,width=3)
                    x=left+235
                    draw.ellipse((x,y+42,x+28,y+70),outline=0,width=3)
                    draw.line((x+6,y+63,x+14,y+46,x+23,y+63),fill=0,width=3)
                    for x in range(left+40,left+510,38):
                        draw.rectangle((x,y+110,x+20,y+128),fill=0)
            # Distinct files, outside body geometry.
            draw.point((i,1525),fill=0)
            image.save(page)
        pdic_path(page).write_text(serialize_pdic_text(entries,1180,
            (page.stem,"@","@")),encoding="utf-8")
        paths.append(page)
    return paths,core


def test_live_learning_end_to_end_recommends_only_after_holdout(tmp_path):
    from picture_capture.io.formats import pdic_path
    pages,core=_synthetic_project(tmp_path)
    original={p:p.read_bytes() for page in pages for p in (page,pdic_path(page))}
    session=ProjectLearningSession(pages,range(9),Settings())
    session.core=core
    for task in session.tasks():
        if task[0]=="holdout":
            assert session.report()["recommended_bundle"] is None
        session.step(task)
    report=session.report()
    assert report["complete"]
    assert report["discovery"]["attribute_pair"]["status"]=="candidate"
    assert report["frozen_bundle"] is not None
    assert report["recommended_bundle"] is not None
    assert report["holdout_summary"]["tp"]==36
    assert report["holdout_summary"]["fp"]==report["holdout_summary"]["fn"]==0
    assert not report["publication_authorized"]
    assert len(report["snapshots"])==9
    assert all(p.read_bytes()==raw for p,raw in original.items())


def test_changed_confirmed_pdic_stops_before_learning(tmp_path):
    from picture_capture.io.formats import pdic_path
    pages,core=_synthetic_project(tmp_path)
    session=ProjectLearningSession(pages,range(9),Settings())
    session.core=core
    for task in session.tasks()[:9]:
        session.step(task)
    target=pdic_path(pages[0])
    target.write_bytes(target.read_bytes()+b"\n")
    with pytest.raises(RuntimeError):
        session.step(("sample",0))
    report=session.report(error="changed reference")
    assert not report["complete"] and report["recommended_bundle"] is None


def test_pooled_agreement_cannot_hide_failed_page():
    good=dict(tp=100,fp=0,fn=0,unresolved=0,ambiguous=0,partial=False)
    missed=dict(tp=0,fp=0,fn=3,unresolved=0,ambiguous=0,partial=False)
    stats=_totals([good,good,missed])
    assert stats["precision"]>=.95 and stats["recall"]>=.90 and stats["f1"]>=.95
    assert stats["min_page_recall"]==0
    assert not _gate(stats)
    excess=dict(tp=1,fp=4,fn=0,unresolved=0,ambiguous=0,partial=False)
    stats=_totals([good,good,excess])
    assert stats["precision"]>=.95 and stats["recall"]>=.90 and stats["f1"]>=.95
    assert stats["min_page_precision"]==.20
    assert not _gate(stats)


def test_per_page_floor_is_inclusive():
    good=dict(tp=100,fp=0,fn=0,unresolved=0,ambiguous=0,partial=False)
    borderline=dict(tp=4,fp=1,fn=1,unresolved=0,ambiguous=0,partial=False)
    stats=_totals([good,good,borderline])
    assert stats["min_page_recall"]==stats["min_page_precision"]==.80
    assert _gate(stats)


def test_live_session_report_records_parity_and_floor(tmp_path):
    selected=[0,2,4,6,8,10,11,13,15]
    session=ProjectLearningSession([tmp_path/f"{i}.png" for i in range(16)],selected,Settings())
    report=session.report()
    assert report["split_source_parity"]=={
        stage:{"even":2,"odd":1} for stage in ("discovery","calibration","holdout")}
    assert report["minimum_page_agreement"]=={"precision":.80,"recall":.80}
    assert report["recommended_bundle"] is None


def test_live_multiframe_image_refused(tmp_path):
    import io
    from PIL import Image
    pages,core=_synthetic_project(tmp_path)
    buffer=io.BytesIO()
    with Image.open(pages[0]) as first, first.copy() as second:
        second.putpixel((0,0),0)
        first.save(buffer,format="TIFF",save_all=True,append_images=[second])
    pages[0].write_bytes(buffer.getvalue())
    session=ProjectLearningSession(pages,range(9),Settings())
    session.core=core
    for task in session.tasks()[:9]:
        session.step(task)
    with pytest.raises(ValueError,match="多个图像帧"):
        session.step(("sample",0))
    assert session.report(error="ambiguous frame")["recommended_bundle"] is None


def test_mixed_candidates_learn_per_group_and_require_coverage(tmp_path,monkeypatch):
    from copy import deepcopy
    from types import SimpleNamespace as NS
    from picture_capture.profile import adaptive_learning_session as learning
    from test_ordinary_attribute_pair_layout import fixture

    session=ProjectLearningSession([tmp_path/f"{i}.png" for i in range(18)],range(18),Settings())
    discovery=session.splits["discovery"]
    left,right=discovery[:3],discovery[3:]
    for group_no,indices in enumerate((left,right)):
        for i in indices:
            session.layout_signatures[i]={"density":.1,"x":[1.,0.] if group_no==0 else [0.,1.],"y":[1.]}
            p=[NS(page=f"{i}.png",group=group_no) for _ in range(8)]
            session.layout_samples[i]=(p,p,[])
    page,profile=fixture()
    page.close()
    calls=[]
    def learn(p,n):
        groups={x.group for x in p+n}
        calls.append(groups)
        assert len(groups)==1
        config={"version":1,"enabled":False,"threshold":.76,"profile":deepcopy(profile)}
        if groups=={1}:
            config["profile"]["anchor_offset_ratio"]*=1.1
        return {"status":"candidate","config":config}
    monkeypatch.setattr(learning,"learn_attribute_pair",learn)
    session._discover()
    assert calls==[{0},{1}]
    assert session.layout_groups==[left,right]
    assert len(session.attempts)==len(learning.THRESHOLDS)
    assert all(a["mixed_layout"] and len(a["bundle"]["models"])==2 for a in session.attempts)
    assert not session.layout_samples
    # Full pooled and per-page agreement does not replace layout coverage.
    for attempt in session.attempts:
        attempt["rows"]=[dict(tp=20,fp=0,fn=0,unresolved=0,ambiguous=0,partial=False)
                         for _ in session.splits["calibration"]]
    for i in session.splits["calibration"]:
        session.layout_assignments[i]={"status":"matched","group":0}
    assert not session._layout_covered("calibration")
    session.cursor=session.plan.index(("freeze",None))
    session.step(("freeze",None))
    assert session.best is None and session.phase=="abstain"


def test_mixed_frozen_recommendation_needs_all_holdout_layouts(tmp_path):
    from picture_capture.profile.adaptive_bundle import create_bundle,make_model

    session=ProjectLearningSession([tmp_path/f"{i}.png" for i in range(18)],range(18),Settings())
    group0,group1=session.splits["discovery"][:3],session.splits["discovery"][3:]
    session.layout_groups=[group0,group1]
    bundle=create_bundle([make_model("row_review",{"rule":[
        {"feature":"leading_height","op":"gt","threshold":1}]})])
    good=dict(tp=20,fp=0,fn=0,unresolved=0,ambiguous=0,partial=False)
    session.holdout=[good.copy() for _ in session.splits["holdout"]]
    session.best={"mixed_layout":True,"bundle":bundle,"summary":_totals(session.holdout)}
    session.phase="complete"
    session.cursor=len(session.plan)
    for i in session.splits["holdout"]:
        session.layout_assignments[i]={"status":"matched","group":0}
    assert session.report()["recommended_bundle"] is None
    session.layout_assignments[session.splits["holdout"][-1]]={"status":"matched","group":1}
    assert session.report()["recommended_bundle"] is not None
    session.layout_assignments[session.splits["holdout"][-1]]={"status":"unseen","group":None}
    assert session.report()["recommended_bundle"] is None


def test_cross_kind_union_when_groups_have_different_anchor_families(tmp_path,monkeypatch):
    from types import SimpleNamespace as NS
    from picture_capture.profile import adaptive_learning_session as learning
    from test_ordinary_attribute_pair_layout import fixture

    session=ProjectLearningSession([tmp_path/f"{i}.png" for i in range(18)],range(18),Settings())
    discovery=session.splits["discovery"]
    for group_no,indices in enumerate((discovery[:3],discovery[3:])):
        for i in indices:
            session.layout_signatures[i]={"density":.1,"x":[1.,0.] if group_no==0 else [0.,1.],"y":[1.]}
            p=[NS(page=f"{i}.png",group=group_no) for _ in range(8)]
            session.layout_samples[i]=(p,p,p)
    page,profile=fixture()
    page.close()
    single={"version":1,"threshold":.76,"sample":{"size":[8,8],
        "bitmap":(bytes([0]*32+[255]*32)).hex(),"width_ratio":.03,
        "height_ratio":.03,"column_center":.10},
        "anchor_offset_ratio":.04,"center_radius":.04}
    def pair_learner(p,n):
        return {"status":"candidate","config":{"version":1,"enabled":False,
                "threshold":.76,"profile":profile}} if p[0].group==0 else {"status":"abstain"}
    def single_learner(p,n):
        return {"status":"candidate","profile":single} if p[0].group==1 else {"status":"abstain"}
    monkeypatch.setattr(learning,"learn_attribute_pair",pair_learner)
    monkeypatch.setattr(learning,"learn_single_anchor",single_learner)
    session._discover()
    assert len(session.attempts)==1
    attempt=session.attempts[0]
    assert attempt["mixed_layout"]
    assert [m["kind"] for m in attempt["bundle"]["models"]]==["attribute_pair","single_anchor"]
    assert all(m["payload"]["threshold"]==.76 for m in attempt["bundle"]["models"])
