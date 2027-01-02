"""Import learning reports without trusting inconsistent summary numbers."""
import json

import pytest

from picture_capture.profile.adaptive_import import import_models, merge_imports
from test_ordinary_attribute_pair_layout import fixture


def pair_report():
    image,profile=fixture()
    image.close()
    cfg={"version":1,"enabled":False,"threshold":.76,"profile":profile}
    def page(n):
        return dict(page=f"{n}.png",image_sha256=f"{n:064x}",tp=8,fp=0,fn=0,
                    safe=8,unresolved=0,excluded=0)
    def summary(n):
        return dict(tp=8*n,fp=0,fn=0,safe=8*n,unresolved=0,excluded=0,pages=n,f1=1.)
    return dict(format="picture-capture-adaptive-profile-study-v1",archive_sha256="a"*64,
                discovery=[0,1],calibration=[2,3],holdout=[4,5],complete=True,
                learning={"status":"candidate","config":cfg},
                calibration_attempts=[dict(threshold=t,pages=[page(2),page(3)],summary=summary(2))
                                      for t in (.72,.76,.80)],
                frozen_config=dict(cfg,tall_head_recovery=True),
                holdout_pages=[page(4),page(5)],holdout_summary=summary(2))


def test_import_frozen_pair_and_refuse_split_or_payload_tampering():
    report=pair_report()
    raw=json.dumps(report).encode()
    model=import_models(raw)[0]
    assert model["kind"]=="attribute_pair" and not model["payload"]["enabled"]
    assert model["origin"]["evaluation"]["tp"]==16
    assert len(merge_imports([raw,raw])["models"])==1
    for key,value in (("holdout",[3,4]),("complete",False),
                      ("holdout_summary",dict(report["holdout_summary"],tp=17)),
                      ("frozen_config",dict(report["frozen_config"],threshold=.80))):
        with pytest.raises(ValueError):
            import_models(json.dumps(dict(report,**{key:value})).encode())
    report["holdout_pages"][0]["image_sha256"]=report["calibration_attempts"][0]["pages"][0]["image_sha256"]
    with pytest.raises(ValueError):
        import_models(json.dumps(report).encode())
