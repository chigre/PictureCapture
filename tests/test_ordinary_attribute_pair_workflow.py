"""Project opt-in, read-only review and create-only ordinary publication."""
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from PIL import Image, ImageDraw

from picture_capture.io import formats
from picture_capture.ordinary.attribute_pair_layout import (
    AttributePairHit, refine_attribute_pair_separators,
)
from picture_capture.ordinary import attribute_pair_workflow as workflow
from test_ordinary_attribute_pair_layout import fixture


def config(profile, **kw):
    return {"version":1,"enabled":True,"threshold":.90,"profile":profile,**kw}


def core_fixture():
    effective=NS(layout_transform="identity",layout_columns_policy="fixed",
        layout_writing_mode="horizontal-tb",layout_text_direction="ltr",
        follow_column_deformation=False,layout_mask_illustrations=False,column_width=300)
    geometry=NS(column_starts=[0,300,600],column_widths=[300,300,300],
                top=0,bottom=600)
    core=NS(effective_page_settings=lambda *a:effective,
            derive_geometry=lambda *a:geometry,
            entry_allowed_by_page_template=lambda *a:True,
            v_is_inside_sections=lambda y,*a:y>=150,
            sort_entries_reading_order=lambda entries,*a:entries,
            pdic_path_for_image=lambda page:Path(page).with_suffix(".pdic"),
            read_page_sections=lambda page:[])
    return core,effective


def test_project_config_opt_in_and_validation(tmp_path):
    assert workflow.read_attribute_pair_config(tmp_path) is None
    page,profile=fixture()
    page.close()
    path=tmp_path/workflow.FILENAME
    path.write_text(json.dumps(config(profile)))
    assert workflow.read_attribute_pair_config(tmp_path)["profile"]==profile
    path.write_text(json.dumps({"version":1,"enabled":False}))
    assert workflow.read_attribute_pair_config(tmp_path) is None
    path.write_text(json.dumps(config(profile,tall_head_recovery="false")))
    with pytest.raises(ValueError):
        workflow.read_attribute_pair_config(tmp_path)


def test_live_geometry_section_gate_and_incompatible_layout():
    page,profile=fixture()
    core,effective=core_fixture()
    with page:
        entries,_,report=workflow.propose_attribute_pair_entries(
            page,None,config(profile),core=core,sections=[object()])
        assert [(e.x,e.y) for e in entries]==[(300,180),(600,280)]
        assert len(report["excluded"])==1
        assert not report["review"]
        effective.follow_column_deformation=True
        with pytest.raises(ValueError):
            workflow.propose_attribute_pair_entries(page,None,config(profile),core=core)


def test_tall_head_upper_gap_requires_front_and_short_label_witness():
    page,profile=fixture()
    hit=AttributePairHit(0,0,80,95,125,147,125,.99,.99)
    with page:
        draw=ImageDraw.Draw(page)
        draw.rectangle((20,67,45,100),fill=0)
        draw.rectangle((70,70,120,94),fill=0)
        assert refine_attribute_pair_separators(page,[hit],[300],profile)[0].separator_y is None
        found=refine_attribute_pair_separators(
            page,[hit],[300],profile,allow_tall_head_recovery=True)[0]
        assert found.separator_y==65
        # A full-width prose line must not obtain this wider upward search.
        draw.rectangle((190,67,260,100),fill=0)
        assert refine_attribute_pair_separators(
            page,[hit],[300],profile,allow_tall_head_recovery=True)[0].separator_y is None


def test_create_only_publication_cannot_overwrite_even_if_target_exists(tmp_path):
    target=tmp_path/"page.pdic"
    workflow.publish_new_pdic(target,b"original")
    with pytest.raises(FileExistsError):
        workflow.publish_new_pdic(target,b"replacement")
    assert target.read_bytes()==b"original"
    assert not list(tmp_path.glob(".attribute-pair-*"))
    journal=tmp_path/".other.pdic.r3-inflight.json"
    journal.write_text("{}")
    with pytest.raises(RuntimeError):
        workflow.publish_new_pdic(tmp_path/"other.pdic",b"data")
    assert not (tmp_path/"other.pdic").exists()


def test_worker_refuses_existing_annotations_and_unresolved_page(tmp_path):
    image,profile=fixture()
    core,_=core_fixture()
    baseline=[]
    svc=NS(processing=NS(_core=core),formats=formats,
           save_automatic_baseline=lambda *args:baseline.append(args))
    page=tmp_path/"page.png"
    with image:
        n=workflow.draw_attribute_pair_page(
            page,image,None,("page","@","next"),0,config(profile),services=svc)
        target=page.with_suffix(".pdic")
        original=target.read_bytes()
        assert n==3 and len(formats.read_pdic(target))==3 and len(baseline)==1
        with pytest.raises(RuntimeError):
            workflow.draw_attribute_pair_page(
                page,image,None,("page","@","next"),0,config(profile),services=svc)
        assert target.read_bytes()==original and len(baseline)==1
        draw=ImageDraw.Draw(image)
        draw.rectangle((4,74,294,86),fill=0)
        other=tmp_path/"other.png"
        with pytest.raises(RuntimeError):
            workflow.draw_attribute_pair_page(
                other,image,None,("other","@","next"),0,config(profile),services=svc)
        assert not other.with_suffix(".pdic").exists()
        assert len(baseline)==1


@pytest.mark.parametrize("changed", ["source","config","section","concurrent_pdic"])
def test_publish_rechecks_frozen_inputs_and_never_overwrites(tmp_path,monkeypatch,changed):
    from picture_capture.persistence.project_storage import page_sections_path_for_image
    image,profile=fixture()
    core,_=core_fixture()
    baseline=[]
    svc=NS(processing=NS(_core=core),formats=formats,
           save_automatic_baseline=lambda *args:baseline.append(args))
    page=tmp_path/"page.png"
    image.save(page)
    cfg=config(profile)
    config_path=tmp_path/workflow.FILENAME
    config_path.write_text(json.dumps(cfg))
    expected=workflow.page_input_revision(page)
    real=workflow.propose_attribute_pair_entries
    target=page.with_suffix(".pdic")
    def changed_during_detection(*args,**kwargs):
        result=real(*args,**kwargs)
        if changed=="source":
            page.write_bytes(b"replaced")
        elif changed=="config":
            config_path.write_text(json.dumps(dict(cfg,enabled=False)))
        elif changed=="section":
            section=page_sections_path_for_image(page)
            section.parent.mkdir(parents=True,exist_ok=True)
            section.write_text("{}")
        else:
            target.write_bytes(b"manual annotation")
        return result
    monkeypatch.setattr(workflow,"propose_attribute_pair_entries",changed_during_detection)
    with image,pytest.raises((RuntimeError,FileExistsError)):
        workflow.draw_attribute_pair_page(page,image,None,("page","@","next"),
            0,cfg,services=svc,expected_input=expected,verify_config=True)
    assert not baseline
    if changed=="concurrent_pdic":
        assert target.read_bytes()==b"manual annotation"
    else:
        assert not target.exists()
    # The advisory lock file must persist after release; only staged
    # payloads are removed. Deleting a lock path could split cooperating writers.
    assert {p.name for p in tmp_path.glob(".attribute-pair-*")}=={".attribute-pair-config.lock"}


def test_capture_uses_same_live_lanes_as_worker_and_rejects_mixed_columns():
    image,profile=fixture()
    core,effective=core_fixture()
    kwargs=dict(core=core,page_index=0,first_box=(80,110,110,140),
                second_box=(132,110,162,140),anchor=(5,80))
    with image:
        captured=workflow.capture_page_attribute_profile(image,None,**kwargs)
        assert captured==profile
        entries,_,report=workflow.propose_attribute_pair_entries(
            image,None,config(captured),core=core)
        assert len(entries)==3 and not report["review"]
        with pytest.raises(ValueError):
            workflow.capture_page_attribute_profile(image,None,**dict(kwargs,anchor=(305,80)))
        with pytest.raises(ValueError):
            workflow.capture_page_attribute_profile(image,None,**dict(kwargs,second_box=(432,210,462,240)))
        effective.follow_column_deformation=True
        with pytest.raises(ValueError):
            workflow.capture_page_attribute_profile(image,None,**kwargs)


def test_capture_new_dictionary_relative_separation_not_hanzi_hai_fixed():
    image,profile=fixture()
    from picture_capture.ordinary.attribute_pair_layout import capture_attribute_pair_profile
    with image:
        # Reuse real test glyph pixels, but place second glyph farther right.
        with image.crop((132,110,162,140)) as second:
            image.paste(second,(210,110))
        new=capture_attribute_pair_profile(image,lane_left=0,lane_width=300,anchor_y=80,
            first_box=(80,110,110,140),second_box=(210,110,240,140))
        lo,hi=new["separation_range"]
        assert lo<130/300<hi and hi>.255
        assert profile["separation_range"]==[.09,.255]
