"""The shared peak extractor must preserve independent line-role behavior."""
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from picture_capture.detection import dictionary_patterns as patterns
from test_peak_search import legacy


def sample(role):
    pixels=np.zeros((12,12),dtype=np.uint8)
    pixels[2:10,3:9]=255
    return {"role":role,"size":[12,12],"bitmap":pixels.tobytes().hex(),
            "width_ratio":.04,"height_ratio":.04}


def score_fixture(image,template):
    h,w=template.shape
    scores=np.zeros((image.shape[0]-h+1,image.shape[1]-w+1),dtype=np.float32)
    x=scores.shape[1]//2
    for y,score in ((20,.98),(90,.85),(160,.95)):
        scores[y,x]=score
    return scores


def test_line_modes_equal_legacy_and_remain_independent(monkeypatch):
    monkeypatch.setattr(patterns,"_tiled_correlation",score_fixture)
    geometry=SimpleNamespace(column_starts=[0,120,240],column_widths=[120]*3,bottom=210)
    samples=[sample("auxiliary"),sample("section")]
    thresholds={"auxiliary":.80,"section":.92}
    with Image.new("L",(360,260),255) as page:
        actual={mode:patterns.match_dictionary_patterns(page,geometry,samples,
                mode=mode,threshold=thresholds) for mode in ("auxiliary","section","both")}
        monkeypatch.setattr(patterns,"suppressed_peaks",legacy)
        expected={mode:patterns.match_dictionary_patterns(page,geometry,samples,
                  mode=mode,threshold=thresholds) for mode in actual}
    assert actual==expected
    aux,section,warnings=actual["both"]
    assert aux and section is not None and not warnings
    assert actual["auxiliary"]==(aux,None,[])
    assert actual["section"]==([],section,[])
    assert all(h.text=="画图案" for h in aux)
    assert section.text=="部图案" and section.column_index==1


def test_line_pattern_refuses_201st_peak(monkeypatch):
    def crowded(image,template):
        # A legal map with many separated equally strong peaks.
        h,w=template.shape
        scores=np.zeros((image.shape[0]-h+1,image.shape[1]-w+1),dtype=np.float32)
        scores[::20,::20]=1.
        return scores
    monkeypatch.setattr(patterns,"_tiled_correlation",crowded)
    with Image.new("L",(400,2400),255) as page:
        with pytest.raises(ValueError,match="匹配候选过多"):
            patterns._match_band(page,sample("auxiliary"),0,400,0,.80)
