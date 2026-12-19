"""Proven gray focused crops retain exact RGB display pixels and metadata."""
from contextlib import closing
from types import SimpleNamespace as NS

import pytest
from PIL import Image, PngImagePlugin

from picture_capture.preprocess.page_pixels import normalize_page_rgb
from picture_capture.ui import focused_crop_batch as batch
from picture_capture.ui import focused_filter_workflow as workflow


@pytest.mark.parametrize("mode", ["1", "L", "LA", "RGB"])
@pytest.mark.parametrize("zoom,auto,width", [(.4,False,80),(1.,False,80),(1.,True,65),(1.,True,600)])
def test_focused_gray_compaction_pixel_parity(tmp_path, monkeypatch, mode, zoom, auto, width):
    page=tmp_path/"scan.png"
    with closing(Image.effect_noise((240,180),50)) as noise:
        with closing(noise.convert(mode)) as image:
            if mode=="RGB":
                image.putpixel((19,23),(20,40,80))
            metadata=PngImagePlugin.PngInfo()
            metadata.add_text("description","synthetic page")
            image.save(page,pnginfo=metadata)
    rows=[NS(x=3,y=4,word="字")]
    targets=[dict(page_index=0,x=3,y=4,original_word="字"),
             dict(page_index=0,x=99,y=99,original_word="missing")]
    deps=NS(Image=Image,normalize_page_rgb=normalize_page_rgb,
            read_pdic=lambda _:rows,pdic_path=lambda p:p,
            read_page_sections=lambda _:[],sort_entries_reading_order=lambda entries,*_:entries,
            _review_crop_context=lambda *_:(None,None),column_index=lambda *_:1,
            _review_line_box=lambda *_:(-3,2,210,100),
            review_auto_fit_zoom=lambda widest,area,ratio:area*ratio/widest)
    legacy=NS(**vars(deps))
    legacy.normalize_page_rgb=lambda opened:normalize_page_rgb(opened)
    old=workflow._prepare_filter_batch_payload(legacy,targets,[page],None,500,width,zoom,auto)
    compacted=[]
    original=batch.compact_review_crop
    def observe(crop,**kw):
        result=original(crop,**kw)
        if result is not crop:
            compacted.append(result)
        return result
    monkeypatch.setattr(batch,"compact_review_crop",observe)
    new=workflow._prepare_filter_batch_payload(deps,targets,[page],None,500,width,zoom,auto)
    try:
        assert old[1:]==new[1:]
        assert [(i.mode,i.size,i.tobytes(),i.info) for i in old[0]]==[
            (i.mode,i.size,i.tobytes(),i.info) for i in new[0]]
        assert bool(compacted)==(mode!="RGB" and (zoom<1 or (auto and width<213)))
        for image in compacted:
            with pytest.raises(ValueError,match="closed"):
                image.getpixel((0,0))
    finally:
        for image in old[0]+new[0]:
            image.close()
