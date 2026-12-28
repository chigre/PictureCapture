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


def test_evaluate_independent_reference_not_new_line_counts():
    spec=importlib.util.spec_from_file_location("evaluate_dictionary_patterns",
        Path(__file__).resolve().parents[1]/"scripts/evaluate_dictionary_patterns.py")
    evaluate=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(evaluate)
    markers=[{"role":"auxiliary","column":0,"top_v":40},
             {"role":"auxiliary","column":0,"top_v":80},
             {"role":"section","column":1,"top_v":110}]
    run={"threshold":.82,"status":"ok","canonical_size":[300,500],"layout_transform":"identity",
         "raw_matches":[dict(markers[0],top_v=42),dict(markers[0],top_v=44),markers[2]],
         "auxiliary_count":0,"section":None}
    capture_doc={"format":"picture-capture-visual-marker-capture-v1","complete":True,"project":"fixture",
                 "mode":"both","thresholds":[.82],"pages":[{"page":"1.png","image_sha256":"fixture","runs":[run]}]}
    ref_page={"page":"1.png","image_sha256":"fixture","canonical_size":[300,500],
              "layout_transform":"identity","complete_page_reviewed":True,"markers":markers}
    ref={"format":"picture-capture-visual-marker-reference-v1","project":"fixture","mode":"both",
         "split":"development","reviewer":"reviewer-1","label_source":"independent_manual_review",
         "pages":[ref_page]}
    result=evaluate.evaluate(capture_doc,ref,tolerance=5)["configurations"][0]
    assert result["overall"]["TP"]==2 and result["overall"]["FP"]==1 and result["overall"]["FN"]==1
    assert result["by_role"]["section"]["F1"]==1.
    ref_page["complete_page_reviewed"]=False
    with pytest.raises(ValueError):
        evaluate.evaluate(capture_doc,ref,tolerance=5)


def test_capture_independent_threshold_baseline(tmp_path,monkeypatch):
    project=tmp_path/"dictionary"
    project.mkdir()
    with Image.new("L",(100,200),255) as image:
        image.save(project/"page1.png")
    settings=tmp_path/"settings.json"
    settings.write_text("{}",encoding="utf-8")
    (project/capture.FILENAME).write_text("fixture",encoding="utf-8")
    baseline={"auxiliary":.82,"section":.93}
    monkeypatch.setattr(capture,"read_patterns",lambda root:([{"role":"auxiliary"},{"role":"section"}],baseline))
    monkeypatch.setattr(capture,"AppSettings",type("Settings",(),{"from_json":staticmethod(lambda path:object())}))
    calls=[]
    def analyse(page,config,index,mode,samples,threshold):
        calls.append(threshold)
        return {"status":"ok"}
    monkeypatch.setattr(capture,"_analyse_dictionary_page",analyse)
    result=capture.run(project,settings,tmp_path/"output",revision="fixture",limit=1,thresholds=[.85])
    assert calls==[baseline,.85] and result["thresholds"]==[baseline,.85]
    calls.clear()
    capture.run(project,settings,tmp_path/"output2",revision="fixture",limit=1,mode="section")
    assert calls==[.93]
