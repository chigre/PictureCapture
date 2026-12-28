from pathlib import Path
import importlib.util
import json

from PIL import Image
import pytest


SPEC=importlib.util.spec_from_file_location("capture_dictionary_patterns",
    Path(__file__).resolve().parents[1]/"scripts/capture_dictionary_patterns.py")
capture=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(capture)


def test_read_only_threshold_capture_keeps_failed_attempts(tmp_path,monkeypatch):
    project=tmp_path/"dictionary"
    project.mkdir()
    for name in ("page10.png","page2.png","page1.png"):
        with Image.new("L",(100,200),255) as image:
            image.save(project/name)
    settings=tmp_path/"settings.json"
    settings.write_text("{}",encoding="utf-8")
    (project/capture.FILENAME).write_text("fixture",encoding="utf-8")
    monkeypatch.setattr(capture,"read_patterns",lambda root:([{"role":"auxiliary"}],.82))
    monkeypatch.setattr(capture,"AppSettings",type("Settings",(),{"from_json":staticmethod(lambda path:object())}))
    calls=[]
    def analyse(page,config,index,mode,samples,threshold):
        calls.append((page.name,index,threshold))
        if index==1 and threshold==.9:
            return {"status":"error","error":"test failure"}
        return {"status":"ok","auxiliary_count":1,"review_auxiliary":[
            {"column":0,"top_v":40,"score":.95}],"section_candidate":None}
    monkeypatch.setattr(capture,"_analyse_dictionary_page",analyse)
    before={p.name:p.read_bytes() for p in project.iterdir()}
    result=capture.run(project,settings,tmp_path/"output",revision="fixture",limit=3,
                       mode="auxiliary",thresholds=[.82,.9])
    assert len(calls)==6 and calls[0]==("page1.png",0,.82)
    assert not result["complete"] and result["configuration_unchanged"]
    assert result["pages"][1]["runs"][1]["status"]=="error"
    assert before=={p.name:p.read_bytes() for p in project.iterdir()}
    assert json.loads((tmp_path/"output"/"report.json").read_text(encoding="utf-8"))["thresholds"]==[.82,.9]
    with pytest.raises(ValueError):
        capture.run(project,settings,project/"report",revision="fixture",limit=3,mode="auxiliary")
