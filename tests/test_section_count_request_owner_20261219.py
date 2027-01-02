"""SECTION count edits cannot acquire replacement page/navigation ownership."""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from picture_capture.ui import page_index_workflow as owner
from picture_capture.preprocess.page_pixels import normalize_page_rgb


def harness(tmp_path):
    pages=[tmp_path/"one.png",tmp_path/"two.png"]
    with Image.new("RGB",(32,24),"white") as source:
        source.save(pages[1])
    app=NS(project=NS(images=pages),current_index=0,current_page=pages[0],
           image=object(),settings=NS(layout_transform="identity"))
    writes,loads=[],[]
    app._request_page_load=lambda *a,**kw:loads.append((a,kw))
    deps=NS(Image=Image,read_page_sections=lambda _:[],write_page_sections=lambda *a,**kw:writes.append((a,kw)),
            PageSection=lambda a,b:(a,b),LayoutTransform=lambda kind:NS(kind=kind,canonical_size=lambda s:s),
            normalize_page_rgb=normalize_page_rgb,effective_page_settings=lambda settings,*_:settings,
            page_template_analysis_image=lambda image,*_:image,derive_geometry=lambda *_:NS(top=0,bottom=24))
    return app,deps,writes,loads


@pytest.mark.parametrize("stage", ["read","settings","write"])
@pytest.mark.parametrize("change", ["project","page","navigation","settings"])
def test_section_count_preserves_replacement_owner(tmp_path,stage,change):
    app,deps,writes,loads=harness(tmp_path)
    def switch():
        if change=="project":
            app.project=NS(images=list(app.project.images))
        elif change=="page":
            app.project.images[1]=Path("replacement.png")
        elif change=="navigation":
            app.current_index=1
            app.current_page=app.project.images[1]
        else:
            app.settings=NS(layout_transform="identity")
    if stage=="read":
        def read(_):
            switch()
            return []
        deps.read_page_sections=read
    elif stage=="settings":
        def settings(original,*_):
            switch()
            return original
        deps.effective_page_settings=settings
    else:
        write=deps.write_page_sections
        def publish(*a,**kw):
            write(*a,**kw)
            switch()
        deps.write_page_sections=publish
    owner._set_page_section_count(app,deps,1,0)
    assert len(writes)==(1 if stage=="write" else 0)
    assert loads==[]
    assert not hasattr(app,"_pending_section_editor_index")


@pytest.mark.parametrize("count", [0,2])
def test_native_section_decode_releases_private_pixels(tmp_path,monkeypatch,count):
    app,deps,writes,loads=harness(tmp_path)
    seen=[]
    normal=owner.normalize_owned_decoder_rgb
    def capture(opened,converter):
        image=normal(opened,converter)
        seen.append((opened,image))
        return image
    monkeypatch.setattr(owner,"normalize_owned_decoder_rgb",capture)
    owner._set_page_section_count(app,deps,1,count)
    assert len(writes)==len(loads)==len(seen)==1
    assert writes[0][1]["canonical_width"]==32
    assert writes[0][1]["canonical_height"]==24
    assert loads==[((1,),{"force":True})]
    assert app._pending_section_editor_index==(1 if count else None)
    for image in seen[0]:
        with pytest.raises(ValueError,match="closed"):
            image.getpixel((0,0))
