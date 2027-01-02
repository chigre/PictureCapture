import json
import zipfile
from types import SimpleNamespace as NS

import pytest

from picture_capture.ordinary.attribute_pair_audit import (
    compare_attribute_proposals, write_attribute_audit,
)


def candidate(column,y,separator):
    return {"hit":{"column":column,"x":column*300,"y":y},
            "separator_y":separator,"coarse_ink_count":0}


def test_audit_preserves_manual_subdivision_and_keeps_unresolved_distinct():
    matched=candidate(0,80,82)
    unresolved=candidate(0,150,None)
    extra=candidate(1,200,201)
    excluded=candidate(1,250,251)
    report=dict(starts=[0,300],widths=[300,300],proposals=[matched,unresolved,extra,excluded],
                excluded=[excluded],review=[unresolved])
    existing=[NS(x=0,y=81,word="head"),NS(x=0,y=151,word="second"),
              NS(x=0,y=180,word="manual subdivision"),NS(x=110,y=90,word="outside")]
    result=compare_attribute_proposals(report,existing,tolerance=10)
    assert len(result["matched"])==2
    assert result["matched"][0]["delta_y"]==1
    assert result["matched"][1]["proposal"]["review_required"]
    assert len(result["new_candidates"])==1
    assert [r["word"] for r in result["existing_only_preserve"]]==["manual subdivision","outside"]
    assert len(result["review_required"])==1 and len(result["excluded"])==1


def test_report_retains_failed_rows_and_never_overwrites(tmp_path):
    path=tmp_path/"audit.zip"
    rows=[{"page":"a.png","status":"error","error":"source changed"},
          {"page":"b.png","status":"ok","comparison":{"matched":[],"new_candidates":[],
            "existing_only_preserve":[],"review_required":[],"excluded":[],"tolerance_px":42}}]
    assert not write_attribute_audit(path,rows,requested=3,config={},stopped=True)
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        report=json.loads(z.read("report.json"))
        assert report["requested"]==3 and report["stopped"] and not report["complete"]
        assert report["pages"][0]["error"]=="source changed"
        assert "source changed" in z.read("index.html").decode()
    old=path.read_bytes()
    with pytest.raises(FileExistsError):
        write_attribute_audit(path,[],requested=0,config={})
    assert path.read_bytes()==old
