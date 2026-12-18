"""Private focused batch pages are retired at their final use, before resizing."""
from contextlib import closing
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from picture_capture.preprocess.page_pixels import normalize_page_rgb
from picture_capture.ui import focused_filter_workflow as owner


def setup(tmp_path, order):
    pages = []
    for i in range(3):
        path = tmp_path / f"page{i}.png"
        with closing(Image.new("RGB", (32, 24), (i*60, 25, 100))) as image:
            image.save(path)
        pages.append(path)
    targets = [dict(page_index=i,x=3,y=4,original_word="字") for i in order]
    deps = NS(Image=Image, normalize_page_rgb=normalize_page_rgb, pdic_path=lambda p:p,
              read_pdic=lambda p:[NS(x=3,y=4,word="字"),NS(x=3,y=4,word="另一")],
              read_page_sections=lambda _:[],sort_entries_reading_order=lambda rows,*_:rows,
              _review_crop_context=lambda *_:(None,None),column_index=lambda *_:0,
              _review_line_box=lambda *_:(0,0,16,10),
              review_auto_fit_zoom=lambda width,available,ratio:available*ratio/width)
    return pages, targets, deps


@pytest.mark.parametrize("order", [(0,0,1,1,2,2), (0,1,0,2,1,2), (2,0,2,1,0,1)])
@pytest.mark.parametrize("auto", [False, True])
@pytest.mark.parametrize("zoom", [0.5,1.0])
def test_native_batch_matches_legacy_and_closes_source_before_resize(tmp_path,monkeypatch,order,auto,zoom):
    pages,targets,deps=setup(tmp_path,order)
    legacy=NS(**vars(deps))
    legacy.normalize_page_rgb=lambda opened:normalize_page_rgb(opened)
    expected, expected_zoom, expected_meta=owner._prepare_filter_batch_payload(legacy,targets,pages,None,500,8,zoom,auto)
    opened=[]
    native=owner.normalize_owned_decoder_rgb
    def stage(image, converter):
        result=native(image,converter)
        opened.append(result)
        return result
    monkeypatch.setattr(owner,"normalize_owned_decoder_rgb",stage)
    resize=Image.Image.resize
    def check_resize(image,*args,**kw):
        assert len(opened)==3
        for page in opened:
            with pytest.raises(ValueError,match="closed"):
                page.getpixel((0,0))
        return resize(image,*args,**kw)
    monkeypatch.setattr(Image.Image,"resize",check_resize)
    actual,actual_zoom,actual_meta=owner._prepare_filter_batch_payload(deps,targets,pages,None,500,8,zoom,auto)
    try:
        assert actual_zoom==expected_zoom and actual_meta==expected_meta
        assert [(c.mode,c.size,c.tobytes(),c.info) for c in actual]==[(c.mode,c.size,c.tobytes(),c.info) for c in expected]
        assert len(opened)==3
        for page in opened:
            with pytest.raises(ValueError,match="closed"):
                page.getpixel((0,0))
    finally:
        for crop in actual+expected:
            crop.close()


def test_completed_page_is_closed_before_next_page_decode(tmp_path,monkeypatch):
    pages,targets,deps=setup(tmp_path,[0,0,1,1,2,2])
    native=owner.normalize_owned_decoder_rgb
    opened=[]
    def stage(image,converter):
        for prior in opened:
            with pytest.raises(ValueError,match="closed"):
                prior.getpixel((0,0))
        result=native(image,converter)
        opened.append(result)
        return result
    monkeypatch.setattr(owner,"normalize_owned_decoder_rgb",stage)
    crops,_,_=owner._prepare_filter_batch_payload(deps,targets,pages,None,500,8,1.0,False)
    for crop in crops:
        crop.close()
    assert len(opened)==3


@pytest.mark.parametrize("failure", ["context", "late_target", "crop", "resize"])
def test_failed_native_batch_closes_private_pages_and_partial_strips(tmp_path,monkeypatch,failure):
    pages,targets,deps=setup(tmp_path,[0,1,2])
    images=[]
    normal=owner.normalize_owned_decoder_rgb
    native_crop=Image.Image.crop
    native_resize=Image.Image.resize
    def stage(image,converter):
        result=normal(image,converter)
        images.append(result)
        return result
    def crop(image,box):
        if failure=="crop" and len(images)>2:
            raise RuntimeError("injected crop")
        result=native_crop(image,box)
        images.append(result)
        return result
    def resize(image,*args,**kw):
        if failure=="resize":
            raise RuntimeError("injected resize")
        return native_resize(image,*args,**kw)
    def context(image,settings,width,page_index):
        if failure=="context" and page_index==1:
            raise RuntimeError("injected context")
        return None,None
    deps._review_crop_context=context
    if failure=="late_target":
        targets[-1]["x"]="3"
    monkeypatch.setattr(owner,"normalize_owned_decoder_rgb",stage)
    monkeypatch.setattr(Image.Image,"crop",crop)
    monkeypatch.setattr(Image.Image,"resize",resize)
    with pytest.raises((RuntimeError,ValueError)):
        owner._prepare_filter_batch_payload(deps,targets,pages,None,500,8,.5,False)
    assert images
    for image in images:
        with pytest.raises(ValueError,match="closed"):
            image.getpixel((0,0))
