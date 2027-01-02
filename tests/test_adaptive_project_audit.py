"""Adaptive report publication is create-only and keeps incomplete evidence."""
import json
import zipfile

import pytest

from picture_capture.profile.adaptive_bundle import create_bundle,make_model
from picture_capture.profile.adaptive_project_audit import write_adaptive_review


def test_partial_report_and_atomic_no_overwrite(tmp_path):
    bundle=create_bundle([make_model("row_review",
        {"rule":[{"feature":"leading_height","op":"gt","threshold":2}]})])
    path=tmp_path/"report.zip"
    rows=[{"page":"a.png","index":0,"status":"error","error":"source changed"}]
    assert not write_adaptive_review(path,rows,requested=2,bundle=bundle,stopped=True)
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        report=json.loads(archive.read("report.json"))
        assert report["stopped"] and not report["complete"]
        assert report["pages"]==rows and report["bundle"]==bundle
    before=path.read_bytes()
    with pytest.raises(FileExistsError):
        write_adaptive_review(path,rows,requested=2,bundle=bundle)
    assert path.read_bytes()==before
    assert not list(tmp_path.glob(".adaptive-review-*"))
