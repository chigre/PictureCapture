from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "src" / "picture_capture"


def test_dictionary_marker_workflow_is_non_destructive_and_confirmed():
    source = (ROOT / "ui" / "dictionary_marker_workflow.py").read_text(encoding="utf-8")
    assert "match_dictionary_patterns" in source
    assert "OcrChannelSession" not in source
    assert "run_tesseract" not in source
    assert "publish_auxiliary_edit" in source
    assert "write_page_sections" in source
    assert "Auxiliary and SECTION are independent persisted layers" in source
    assert "messagebox.askyesno" in source
    assert "allow_pdic_edits=False" in source
    assert "foreground_page_edit=True" in source
    assert "逐页候选（最多20页）" in source


def test_dictionary_marker_detector_does_not_use_pdic_entry_lines_as_targets():
    source = (ROOT / "detection" / "dictionary_markers.py").read_text(encoding="utf-8")
    assert "Arabic 3画 metadata" in source
    assert "detect_dictionary_section_heading" in source


def _proposal(workflow, page, index=0):
    return {
        "status": "ok", "page": page, "index": index,
        "image_revision": workflow._image_revision(page),
        "auxiliary_count": 2, "auxiliary_lines": [object(), object()],
        "auxiliary_expected": None,
        "section_candidate": None,
    }


def test_publication_counts_only_successful_writes(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from picture_capture.ui import dictionary_marker_workflow as workflow

    first, second = tmp_path / "first.png", tmp_path / "second.png"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    def publish(page, lines, expected):
        if page == second:
            raise OSError("simulated publication failure")
    monkeypatch.setattr(workflow, "publish_auxiliary_edit", publish)
    outcome = workflow._write_dictionary_marker_proposals(
        SimpleNamespace(), "auxiliary", [_proposal(workflow, first), _proposal(workflow, second, 1)],
    )
    assert (outcome.auxiliary_pages, outcome.auxiliary_lines, outcome.changed_indices) == (1, 2, {0})
    assert len(outcome.errors) == 1 and "second.png" in outcome.errors[0]


def test_publication_refuses_stale_original_and_locked_app(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from picture_capture.ui import dictionary_marker_workflow as workflow

    page = tmp_path / "page.png"
    page.write_bytes(b"original")
    proposal = _proposal(workflow, page)
    calls = []
    monkeypatch.setattr(workflow, "publish_auxiliary_edit", lambda *a, **kw: calls.append(a))
    locked = workflow._write_dictionary_marker_proposals(
        SimpleNamespace(_line_edit_locked=True), "auxiliary", [proposal],
    )
    assert locked.auxiliary_lines == 0 and locked.errors and not calls
    page.write_bytes(b"changed image")
    stale = workflow._write_dictionary_marker_proposals(SimpleNamespace(), "auxiliary", [proposal])
    assert stale.auxiliary_lines == 0 and stale.errors and not calls


def test_graphical_review_only_offers_pages_with_valid_proposals():
    from picture_capture.ui.dictionary_pattern_review import eligible_indices
    rows = [
        None,
        {"index":0,"status":"ok","auxiliary_count":1},
        {"index":1,"status":"ok","section_candidate":{"top_v":30}},
        {"index":2,"status":"ok","auxiliary_count":0},
        {"index":3,"status":"error","auxiliary_count":1},
    ]
    assert eligible_indices(rows)=={0,1}


def test_batch_snapshot_rejects_changed_pattern_config_and_settings(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from picture_capture.ui import dictionary_marker_workflow as workflow

    project=SimpleNamespace(root=tmp_path,images=[tmp_path/"1.png"])
    settings={"character_height":80}
    app=SimpleNamespace(project=project,settings=dict(settings))
    samples=[{"role":"auxiliary"}]
    monkeypatch.setattr(workflow,"read_patterns",lambda root:(samples,.82))
    args=(app,project,tuple(project.images),settings,samples,.82)
    assert workflow._validate_marker_batch_snapshot(*args) is None
    app.settings["character_height"]=90
    assert "项目参数" in workflow._validate_marker_batch_snapshot(*args)
    app.settings=dict(settings)
    monkeypatch.setattr(workflow,"read_patterns",lambda root:(samples,.9))
    assert "相似度" in workflow._validate_marker_batch_snapshot(*args)
    monkeypatch.setattr(workflow,"read_patterns",lambda root:(samples,.82))
    app._batch_close_after_stop=True
    assert "关闭" in workflow._validate_marker_batch_snapshot(*args)


def test_individual_candidate_review_preserves_existing_auxiliary_lines():
    from picture_capture.ui.dictionary_pattern_review import filter_reviewed_proposals, proposal_keys
    old, first, second = object(), object(), object()
    original = {
        "index": 7, "status": "ok", "auxiliary_count": 2,
        "auxiliary_lines": [old, first, second],
        "review_auxiliary": [{"score": .91}, {"score": .83}],
        "section_candidate": {"top_v": 20},
    }
    assert proposal_keys(original) == {(7,"auxiliary",0),(7,"auxiliary",1),(7,"section",0)}
    result, = filter_reviewed_proposals([original], {(7,"auxiliary",0)})
    assert result["auxiliary_lines"] == [old, first]
    assert result["auxiliary_count"] == 1 and result["section_candidate"] is None
    assert original["auxiliary_lines"] == [old, first, second]
    result, = filter_reviewed_proposals([original], {(7,"section",0)})
    assert result["auxiliary_lines"] == [old] and result["auxiliary_count"] == 0
    assert result["section_candidate"] == original["section_candidate"]
    assert filter_reviewed_proposals([original], set()) == []


def test_ordinary_pdic_conflicts_are_read_only_and_column_specific():
    from types import SimpleNamespace
    from picture_capture.geometry.layout_transform import LayoutTransform
    from picture_capture.ui.dictionary_marker_workflow import _ordinary_line_conflicts
    geo=SimpleNamespace(column_starts=[55,1345,2635], transform=LayoutTransform("identity"),
                        x_at=lambda col,y:[55,1345,2635][col])
    entries=[SimpleNamespace(x=44,y=903,word=""),SimpleNamespace(x=44,y=1073,word=""),
             SimpleNamespace(x=1345,y=903,word="")]
    marker={"column":0,"role":"auxiliary","top_v":896,"glyph_box":[694,910,807,1026]}
    found=_ordinary_line_conflicts(entries,[marker],geo,(3840,5551))
    assert len(found)==1 and found[0]["source_y"]==903
    assert len(entries)==3 and entries[0].y==903


def test_diagnostic_pages_remain_reviewable_without_new_lines():
    from picture_capture.ui.dictionary_pattern_review import diagnostic_indices, proposal_keys
    rows=[
        {"index":0,"status":"ok","auxiliary_count":0,"ordinary_conflicts":[{"source_y":903}]},
        {"index":1,"status":"ok","auxiliary_count":0,"pattern_warnings":["bad sidecar"]},
        {"index":2,"status":"error","error":"failed"},
        {"index":3,"status":"ok","auxiliary_count":0},
    ]
    assert diagnostic_indices(rows)=={0,1,2}
    assert not proposal_keys(rows[0])


def test_anchor_column_uses_dynamic_edge_and_rejects_distant_body_anchor():
    from types import SimpleNamespace
    from picture_capture.ui.dictionary_marker_workflow import _anchor_column

    geo=SimpleNamespace(column_starts=[55,1345,2635],column_widths=[1170]*3,
                        x_at=lambda col,y:[55,1345,2635][col]-round(y*.04))
    # Dynamic lane starts 135 pixels earlier at this row; old static test
    # would fail to recognize its own previously saved auxiliary line.
    assert _anchor_column(geo,1210,3375)==1
    assert _anchor_column(geo,1210,3375,edge_only=True)==1
    assert _anchor_column(geo,1800,3375)==1
    assert _anchor_column(geo,1800,3375,edge_only=True) is None
    assert _anchor_column(geo,3900,3375) is None


def test_read_only_batch_can_review_while_locked_without_saving(tmp_path, monkeypatch):
    from dataclasses import dataclass
    from types import SimpleNamespace
    from picture_capture.ui import dictionary_marker_workflow as workflow
    from picture_capture.ui import dictionary_pattern_review as review

    @dataclass
    class Settings:
        character_height: int = 80
    project = SimpleNamespace(root=tmp_path, images=[tmp_path/"1.png"])
    status=[]
    calls=[]
    sample=[{"role":"auxiliary"}]
    monkeypatch.setattr(workflow,"read_patterns",lambda root:(sample,.82))
    monkeypatch.setattr(workflow,"_analyse_dictionary_page",lambda *a,**k:{"status":"ok","index":0,"page":project.images[0]})
    monkeypatch.setattr(review,"review_dictionary_proposals",lambda app,rows,**kw:calls.append(kw))
    monkeypatch.setattr(workflow,"_write_dictionary_marker_proposals",lambda *a,**k: __import__("pytest").fail("audit published"))
    def start(title,indices,worker,done,**kw):
        assert kw["flush_deferred_save"] is False
        assert kw["foreground_page_edit"] is False
        assert kw["allow_pdic_edits"] is False
        done(1,1,False,[worker(0,1,1)],None)
    app=SimpleNamespace(project=project,settings=Settings(),_line_edit_locked=True,
                        status_var=SimpleNamespace(set=status.append),
                        selected_page_indices=lambda:[0],winfo_exists=lambda:True,
                        _start_batch_task=start)
    workflow.auto_draw_dictionary_markers_selected_scope(app,mode="auxiliary",audit_only=True)
    assert calls and calls[0]["read_only"] is True
    assert "未写入" in status[-1]


def test_conflict_evidence_distinguishes_named_and_ambiguous_entries():
    from types import SimpleNamespace
    from picture_capture.geometry.layout_transform import LayoutTransform
    from picture_capture.ui.dictionary_marker_workflow import _ordinary_line_conflicts
    geo=SimpleNamespace(column_starts=[55,1345,2635],column_widths=[1170]*3,
                        transform=LayoutTransform("identity"),
                        x_at=lambda col,y:[55,1345,2635][col])
    entries=[SimpleNamespace(x=44,y=903,word=""),
             SimpleNamespace(x=44,y=910,word="真实词条"),
             SimpleNamespace(x=44,y=1625,word="实际文本")]
    markers=[{"column":0,"role":"auxiliary","top_v":897,"glyph_box":[694,911,806,1026],"score":.97},
             {"column":0,"role":"auxiliary","top_v":1618,"glyph_box":[694,1632,806,1746],"score":.95}]
    found=_ordinary_line_conflicts(entries,markers,geo,(3840,5551))
    assert len(found)==3
    assert found[0]["ambiguous"] and found[1]["ambiguous"]
    assert found[0]["line_delta_v"]==6 and found[0]["glyph_delta_v"]==-8
    assert found[2]["review_class"]=="named_entry"
    assert found[2]["score"]==.95 and not found[2]["ambiguous"]
    assert entries[1].word=="真实词条"


def test_left_ink_evidence_measures_pixels_without_mutating_image():
    from PIL import Image, ImageDraw
    from picture_capture.ui.dictionary_marker_workflow import _left_ink_evidence
    with Image.new("L",(300,200),255) as page:
        draw=ImageDraw.Draw(page)
        draw.rectangle((20,100,159,169),fill=0)
        assert _left_ink_evidence(page,10,20,70)["dark_fraction"]==0
        evidence=_left_ink_evidence(page,10,100,70)
        assert evidence["box"]==[20,100,160,170]
        assert evidence["dark_fraction"]==1
        assert _left_ink_evidence(page,400,100,70) is None
        assert page.getpixel((20,100))==0
