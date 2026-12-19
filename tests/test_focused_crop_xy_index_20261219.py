"""Page-local crop matching must preserve duplicates, sequence and fallback."""
from contextlib import closing
from random import Random
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from picture_capture.models import Entry
from picture_capture.preprocess.page_pixels import normalize_page_rgb
from picture_capture.ui import focused_crop_batch as crop
from picture_capture.ui import focused_filter_workflow as workflow


@pytest.mark.parametrize("size", [64, 200, 1000])
def test_xy_index_matches_every_original_ordinal(size):
    rng = Random(541)
    rows = [Entry(str(i%5),rng.randrange(20),rng.randrange(20)) for i in range(size)]
    index = crop.build_focused_xy_index(rows)
    assert index is not None
    for x in range(-1,21):
        for y in range(-1,21):
            assert list(crop.matching_focused_rows(rows,x,y,index)) == crop.matching_focused_rows(rows,x,y,None)


@pytest.mark.parametrize("kind", ["small","tuple","alternate","float","bool"])
def test_alternate_rows_keep_original_coordinate_conversion(kind):
    rows = [Entry("字",i,i) for i in range(70)]
    if kind=="small":
        rows=rows[:5]
    elif kind=="tuple":
        rows=tuple(rows)
    elif kind=="alternate":
        rows[0]=NS(x="0",y="0")
    elif kind=="float":
        rows[0].x=0.9
    else:
        rows[0].x=False
    assert crop.build_focused_xy_index(rows) is None
    assert crop.matching_focused_rows(rows,0,0,None)==[0]


@pytest.mark.parametrize("duplicate", ["unique","word","ambiguous","missing"])
@pytest.mark.parametrize("auto", [False,True])
def test_integrated_crop_index_matches_legacy_pixels_and_meta(tmp_path,monkeypatch,duplicate,auto):
    path=tmp_path/"page.png"
    with closing(Image.effect_noise((180,180),40)) as image:
        image.convert("RGB").save(path)
    rows=[Entry(str(i),i%100,i//100+10) for i in range(100)]
    if duplicate in ("word","ambiguous"):
        rows.append(Entry("0" if duplicate=="ambiguous" else "other",0,10))
    target_x=999 if duplicate=="missing" else 0
    targets=[dict(page_index=0,x=target_x,y=10,original_word="0",
                  column_number=4,sequence_number=9) for _ in range(12)]
    read=lambda _:rows
    sort=lambda entries,*_:entries
    deps=NS(Image=Image,normalize_page_rgb=normalize_page_rgb,
            read_pdic=read,pdic_path=lambda p:p,read_page_sections=lambda _:[],
            sort_entries_reading_order=sort,_review_crop_context=lambda *_:(None,None),
            column_index=lambda *_:2,_review_line_box=lambda *_:(1,2,30,20),
            review_auto_fit_zoom=lambda width,area,ratio:area*ratio/width)
    old=workflow._prepare_filter_batch_payload(deps,targets,[path],None,500,60,.5,auto)
    monkeypatch.setattr(crop,"_NATIVE_READ_PDIC",read)
    monkeypatch.setattr(crop,"_NATIVE_SORT",sort)
    builds=[]
    original=crop.build_focused_xy_index
    def build(ordered):
        builds.append(ordered)
        return original(ordered)
    monkeypatch.setattr(crop,"build_focused_xy_index",build)
    new=workflow._prepare_filter_batch_payload(deps,targets,[path],None,500,60,.5,auto)
    try:
        assert builds==[rows]
        assert old[1:]==new[1:]
        assert [(i.mode,i.size,i.tobytes()) for i in old[0]]==[(i.mode,i.size,i.tobytes()) for i in new[0]]
        assert new[2]==([(4,9)]*12 if duplicate in ("ambiguous","missing") else [(3,1)]*12)
    finally:
        for image in old[0]+new[0]:
            image.close()
