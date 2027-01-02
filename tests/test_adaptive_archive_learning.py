"""Archive learning replays image and PDIC bytes without restoring a project."""
from dataclasses import asdict
import hashlib
import json
import zipfile

import pytest

from picture_capture.io.formats import pdic_path,read_pdic
from picture_capture.models import AppSettings
from picture_capture.profile.adaptive_archive_learning import ArchiveLearningSession,read_manifest
from test_adaptive_learning_session import _synthetic_project


def _archive(tmp_path,*,bad_labels=False,duplicate_member=False,source_indices=None,multi_frame=False):
    pages,core=_synthetic_project(tmp_path)
    target=tmp_path/"training.zip"
    records=[]
    with zipfile.ZipFile(target,"w",compression=zipfile.ZIP_DEFLATED) as archive:
        for i,page in enumerate(pages):
            image="images/"+page.name
            pdic="artifacts/"+page.stem+".pdic"
            annotation="annotations/"+page.stem+".json"
            rows=[{"source_x":e.x,"source_y":e.y,"word":e.word} for e in read_pdic(pdic_path(page))]
            if bad_labels and i==0:
                rows[0]["source_y"]+=1
            if multi_frame and i==0:
                import io
                from PIL import Image
                with Image.open(page) as first, first.copy() as second:
                    second.putpixel((0,0),0)
                    buffer=io.BytesIO()
                    first.save(buffer,format="TIFF",save_all=True,append_images=[second])
                archive.writestr(image,buffer.getvalue())
            else:
                archive.writestr(image,page.read_bytes())
            archive.writestr(pdic,pdic_path(page).read_bytes())
            archive.writestr(annotation,json.dumps({
                "annotation_status":"human_verified_saved_pdic","page":page.name,
                "page_index":10+2*i if source_indices is None else source_indices[i],
                "image":{"file":image,"width":1180,"height":1530},
                "layout":{"transform_used_internally":"identity",
                          "source_column_paths_xy":[[[0,0],[0,1510]],[[590,0],[590,1510]]]},
                "artifacts":{"pdic":pdic},"ground_truth_lines":rows,
            }))
            records.append({"page":page.name,"image":image,"annotation":annotation})
        archive.writestr("dataset_manifest.json",json.dumps({
            "format":"picture-capture-training-v3","page_count":len(records),
            "page_records":records,"settings":asdict(AppSettings()),
        }))
        if duplicate_member:
            with pytest.warns(UserWarning):
                archive.writestr(records[0]["image"],b"duplicate")
    return target,core,pages


def test_archive_learning_preserves_original_page_index_and_archive_bytes(tmp_path):
    path,core,pages=_archive(tmp_path)
    raw=path.read_bytes()
    source={p:p.read_bytes() for page in pages for p in (page,pdic_path(page))}
    observed=[]
    real=core.effective_page_settings
    core.effective_page_settings=lambda settings,size,index:(observed.append(index) or real(settings,size,index))
    session=ArchiveLearningSession(path)
    session.core=core
    for task in session.tasks():
        session.step(task)
    result=session.report()
    assert result["complete"] and result["recommended_bundle"] is not None
    assert result["holdout_summary"]["tp"]==36
    assert result["holdout_summary"]["fp"]==result["holdout_summary"]["fn"]==0
    assert result["source"]["archive_sha256"]==hashlib.sha256(raw).hexdigest()
    assert result["source"]["section_replay"] is False
    assert set(observed)==set(range(10,28,2))
    assert path.read_bytes()==raw
    assert all(p.read_bytes()==b for p,b in source.items())


def test_archive_refuses_inconsistent_labels(tmp_path):
    path,core,_=_archive(tmp_path,bad_labels=True)
    session=ArchiveLearningSession(path)
    session.core=core
    for task in session.tasks()[:9]:
        session.step(task)
    with pytest.raises(ValueError,match="saved PDIC differs"):
        session.step(("sample",0))
    assert session.report(error="bad labels")["recommended_bundle"] is None


def test_archive_rejects_duplicate_zip_members(tmp_path):
    path,_,_=_archive(tmp_path,duplicate_member=True)
    with pytest.raises(ValueError,match="duplicate names"):
        read_manifest(path)


def test_archive_splits_by_original_page_parity_even_if_records_are_reordered(tmp_path):
    indices=[11,0,2,13,4,6,15,8,10]
    path,_,_=_archive(tmp_path,source_indices=indices)
    raw=path.read_bytes()
    session=ArchiveLearningSession(path)
    report=session.report()
    assert all(v=={"even":2,"odd":1} for v in report["split_source_parity"].values())
    assert sorted(i for group in session.splits.values() for i in group)==list(range(9))
    assert all(group==sorted(group,key=indices.__getitem__) for group in session.splits.values())
    assert path.read_bytes()==raw


def test_duplicate_original_page_index_refused_before_learning(tmp_path):
    path,_,_=_archive(tmp_path,source_indices=[0,1,2,3,4,5,6,7,7])
    with pytest.raises(ValueError,match="duplicate original page index"):
        ArchiveLearningSession(path)


def test_archive_multiframe_image_refused(tmp_path):
    path,core,_=_archive(tmp_path,multi_frame=True)
    session=ArchiveLearningSession(path)
    session.core=core
    for task in session.tasks()[:9]:
        session.step(task)
    with pytest.raises(ValueError,match="multiple frames"):
        session.step(("sample",0))
    assert session.report(error="ambiguous frame")["recommended_bundle"] is None
