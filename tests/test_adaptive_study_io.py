import json
import zipfile

import pytest

from picture_capture.profile.adaptive_bundle import create_bundle,make_model
from picture_capture.profile.adaptive_study_io import (
    export_learning_study,list_review_versions,save_review_version,
)


def model(threshold):
    return create_bundle([make_model("row_review",{"rule":[
        {"feature":"leading_height","op":"gt","threshold":threshold}]})])


def test_immutable_versions_coexist_and_corruption_is_not_loaded(tmp_path):
    a,b=model(1),model(2)
    first=save_review_version(tmp_path,a)
    raw=first.read_bytes()
    assert save_review_version(tmp_path,a)==first
    second=save_review_version(tmp_path,b)
    assert first!=second and first.read_bytes()==raw
    assert {r["bundle"]["sha256"] for r in list_review_versions(tmp_path)}=={a["sha256"],b["sha256"]}
    first.write_text("{}")
    assert {r["status"] for r in list_review_versions(tmp_path)}=={"ok","error"}
    with pytest.raises(ValueError):
        save_review_version(tmp_path,a)


def test_abstention_export_is_complete_but_not_a_model(tmp_path):
    study={"format":"picture-capture-adaptive-live-study-v1","publication_authorized":False,
           "complete":True,"recommended_bundle":None,"calibration_attempts":[],
           "frozen_bundle":None,"holdout_pages":[],"holdout_summary":{},"reason":"insufficient evidence"}
    target=tmp_path/"study.zip"
    export_learning_study(target,study)
    with zipfile.ZipFile(target) as archive:
        assert archive.testzip() is None
        assert set(archive.namelist())=={"study.json","per_page.csv","index.html"}
        assert json.loads(archive.read("study.json"))==study
    old=target.read_bytes()
    with pytest.raises(FileExistsError):
        export_learning_study(target,study)
    assert target.read_bytes()==old
