"""Issue #562: real owners for review crop, current OCR and main shutdown."""
from __future__ import annotations
import inspect
from types import SimpleNamespace
import pytest
from PIL import Image
from picture_capture import app
from picture_capture.ui import review_crop_geometry, main_app_lifecycle, ocr_current_workflow


def test_physical_owners_and_original_public_import_paths():
    for name in ("_review_crop_settings","_review_crop_context","_is_cjk_review_index",
                 "_effective_review_single_cjk_line_height","_effective_review_regular_crop_height",
                 "_review_line_box"):
        original=getattr(app,name)
        assert original.__module__=="picture_capture.app"
        assert "return _review_crop_geometry." in inspect.getsource(original)
        assert len(inspect.getsource(getattr(review_crop_geometry,name)).splitlines())>=4
    for name,owner in (("on_close",main_app_lifecycle),("ocr_current",ocr_current_workflow)):
        original=getattr(app.PictureCaptureApp,name)
        assert original.__module__=="picture_capture.app"
        assert "return _main_" in inspect.getsource(original)
        assert len(inspect.getsource(getattr(owner,name)).splitlines())>35


def test_review_crop_text_height_and_transform_use_live_line_box(monkeypatch):
    calls=[]
    def line_box(entry,geometry,image,settings):
        calls.append(settings.character_height)
        return (3,10,55,20)
    monkeypatch.setattr(app,"line_box",line_box)
    monkeypatch.setattr(app,"replace",lambda obj:SimpleNamespace(**vars(obj)))
    monkeypatch.setattr(app,"_focused_review_is_single_character",lambda text:len(text)==1)
    settings=SimpleNamespace(character_height=10,row_padding=4,review_regular_crop_height=0,
        review_single_cjk_line_height=0,entry_regular_crop_height=0,entry_oversized_crop_height=0,
        ocr_language="chi_sim",dictionary_profile_id="",layout_transform="identity")
    entry=SimpleNamespace(word="中",y=40)
    geometry=SimpleNamespace(top=0,transform=SimpleNamespace(kind="identity"))
    image=SimpleNamespace(height=200)
    assert app._effective_review_single_cjk_line_height(settings)==25
    assert app._review_line_box(entry,geometry,image,settings)==(3,38,55,63)
    assert app._review_line_box(entry,geometry,image,settings,editor_text="中国")== (3,38,55,52)
    geometry.transform.kind="mirror_x"
    assert app._review_line_box(entry,geometry,image,settings)==(3,10,55,20)
    assert calls==[10,10,25] and settings.character_height==10


def test_review_crop_context_uses_current_page_profile(monkeypatch):
    settings=SimpleNamespace(value=1)
    img=SimpleNamespace(size=(40,60))
    effective=SimpleNamespace(value=2)
    seen=[]
    monkeypatch.setattr(app,"effective_page_settings",lambda s,sz,i:(seen.append(("effective",sz,i)) or effective))
    monkeypatch.setattr(app,"page_template_analysis_image",lambda image,s,i:(seen.append(("analysis",i)) or "analysis"))
    monkeypatch.setattr(app,"derive_geometry",lambda image,s:(seen.append(("geometry",image)) or "geom"))
    monkeypatch.setattr(app,"_review_crop_settings",lambda image,s,w:s)
    assert app._review_crop_context(img,settings,100,4)==(effective,"geom")
    assert seen==[("effective",(40,60),4),("analysis",4),("geometry","analysis")]


@pytest.mark.parametrize("stopped", [False, True])
def test_current_page_ocr_uses_live_writers_and_ui_done(monkeypatch,tmp_path,stopped):
    page=tmp_path/"page.png"
    Image.new("RGB",(20,30),"white").save(page)
    project=SimpleNamespace(root=tmp_path)
    from copy import copy
    from picture_capture.models import Entry
    entry=Entry("old",3,4)
    events=[]
    monkeypatch.setattr(app,"replace",copy)
    monkeypatch.setattr(app,"replace_rules_path",lambda r:tmp_path/"rules.txt")
    monkeypatch.setattr(app,"qt_root",lambda r:tmp_path)
    monkeypatch.setattr(app,"load_replace_rules",lambda p:events.append(("rules",p.name)) or [])
    monkeypatch.setattr(app,"ocr_entries",lambda image,entries,s,rules,**kw:
        events.append(("ocr",image.size,kw["profile_page_index"])) or ["new"])
    from picture_capture.ocr.text_io import export_ocred
    from picture_capture.io.formats import write_pdic
    def export(p,texts):
        events.append(("ocred",p.name,list(texts)))
        export_ocred(p,texts)
    def write(p,entries,width,pages):
        events.append(("pdic",p.name,width,entries[0].word))
        return write_pdic(p,entries,width,pages)
    monkeypatch.setattr(app,"export_ocred",export)
    monkeypatch.setattr(app,"write_pdic",write)
    monkeypatch.setattr(app,"pdic_path",lambda p:tmp_path/(p.stem+".pdic"))
    def start(label,indices,worker,done,**kwargs):
        assert label=="当前页 OCR" and indices==[2]
        result=worker(indices[0],0,1)
        assert entry.word=="old"
        done(1,1,stopped,[result],None)
    def reload(index, *, skip_current_save):
        assert index == 2 and skip_current_save
        assert instance._batch_reload_required_page == page
        events.append(("reload",))
        entry.word = "new"
        instance._batch_reload_required_page = None
    instance=SimpleNamespace(_batch_active=False,guard=lambda:True,
        _guard_transformed_geometry=lambda label:True,project=project,current_page=page,
        current_index=2,settings=SimpleNamespace(ocr_engine="tesseract"),
        entries=[entry],page_sections=[],pages_tuple=lambda i:("page","@","@"),
        _flush_deferred_page_save=lambda:None,save_pdic=lambda **kw:None,
        _invalidate_ui_worker=lambda key:None,
        _ordered_entries_reading_order=lambda:[entry],_start_batch_task=start,
        load_page=reload,
        redraw=lambda:events.append(("redraw",)),
        status_var=SimpleNamespace(set=lambda s:events.append(("status",s))))
    app.PictureCaptureApp.ocr_current(instance)
    assert entry.word=="new"
    assert ("ocr",(20,30),2) in events
    assert ("pdic","page.pdic",20,"new") in events
    assert ("ocred","page.OCRed",["new"]) in events
    assert (tmp_path/"page.OCRed").read_text(encoding="utf-8") == "000|`new\n"
    assert ("reload",) in events
    if stopped:
        assert any("停止前已保存" in e[1] for e in events if e[0] == "status")


@pytest.mark.parametrize("failure", [None, "count", "coordinate", "pdic", "ocred", "image", "writer"])
def test_current_page_ocr_publishes_only_confirmed_companions(tmp_path, failure):
    from copy import copy
    from picture_capture.io.formats import read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.ocr.text_io import export_ocred, import_ocred

    page = tmp_path / "page.png"
    pdic = tmp_path / "page.pdic"
    ocred = tmp_path / "page.OCRed"
    pages = ("page", "@", "@")
    Image.new("RGB", (100, 80), "white").save(page)
    entry = Entry("original", 12, 30)
    write_pdic(pdic, [entry], 100, pages)
    export_ocred(ocred, ["original"])
    before_pdic, before_ocred = pdic.read_bytes(), ocred.read_bytes()
    image_before = page.read_bytes()
    errors, status, reloads = [], [], []
    project = SimpleNamespace(root=tmp_path)

    def recognize(image, entries, settings, rules, **kwargs):
        if failure == "count":
            return []
        if failure == "coordinate":
            entries[0].x += 1
        if failure == "pdic":
            write_pdic(pdic, [Entry("external", 12, 30)], 100, pages)
        if failure == "ocred":
            export_ocred(ocred, ["external"])
        if failure == "image":
            Image.new("RGB", (100, 80), "gray").save(page)
        return ["中#文\u2028後\r\n续"] if failure is None else ["recognized"]

    def publish(path, entries, width, page_info):
        if failure == "writer":
            raise OSError("synthetic PDIC write refusal")
        return write_pdic(path, entries, width, page_info)

    def launch(title, indices, worker, done, **kwargs):
        assert not kwargs["allow_page_navigation"]
        assert not kwargs["flush_deferred_save"]
        try:
            result = worker(0, 1, 1)
        except (OSError, RuntimeError, ValueError) as exc:
            errors.append(exc)
            done(0, 1, True, [], (exc, "synthetic failure"))
        else:
            if failure is not None:
                pytest.fail("stale or incomplete OCR publication was accepted")
            done(1, 1, False, [result], None)
        return True

    instance = SimpleNamespace(
        _batch_active=False, guard=lambda: True,
        _guard_transformed_geometry=lambda _: True,
        project=project, current_page=page, current_index=0,
        settings=AppSettings(), entries=[entry], page_sections=[],
        pages_tuple=lambda _: pages, _ordered_entries_reading_order=lambda: [entry],
        _flush_deferred_page_save=lambda: None, save_pdic=lambda **kw: None,
        _invalidate_ui_worker=lambda _: None, _start_batch_task=launch,
        status_var=SimpleNamespace(set=status.append),
    )

    def reload(index, *, skip_current_save):
        assert skip_current_save and index == 0
        assert instance._batch_reload_required_page == page
        instance.entries = read_pdic(pdic)
        instance._batch_reload_required_page = None
        reloads.append(index)

    instance.load_page = reload
    ocr_current_workflow.ocr_current(instance, deps={
        "replace": copy, "replace_rules_path": lambda _: tmp_path / "rules.txt",
        "qt_root": lambda _: tmp_path, "OCR_ENGINE_LABELS": {},
        "load_replace_rules": lambda _: [], "Image": Image,
        "normalize_page_rgb": lambda image: image.convert("RGB"),
        "ocr_entries": recognize, "export_ocred": export_ocred,
        "write_pdic": publish, "pdic_path": lambda _: pdic,
    })
    assert reloads == [0]
    assert entry.word == "original" and entry.x == 12
    if failure is None:
        assert not errors
        assert [(e.word, e.x, e.y, e.current_page) for e in instance.entries] == [
            ("中＃文 後  续", 12, 30, "page"),
        ]
        assert import_ocred(ocred) == ["中#文 後  续"]
        assert page.read_bytes() == image_before and "OCR 完成：1 个词条" in status[-1]
        return
    assert len(errors) == 1
    if failure == "pdic":
        assert [e.word for e in read_pdic(pdic)] == ["external"]
    else:
        assert pdic.read_bytes() == before_pdic
    if failure == "ocred":
        assert import_ocred(ocred) == ["external"]
    else:
        assert ocred.read_bytes() == before_ocred


def test_on_close_waits_for_batch_and_durable_file_worker(monkeypatch):
    prompts=[]
    monkeypatch.setattr(app.messagebox,"askyesno",lambda *a,**k:prompts.append("ask") or True)
    stopped=[]
    batch=SimpleNamespace(_batch_active=True,_batch_close_after_stop=False,
        _request_batch_stop=lambda:stopped.append("stop"))
    app.PictureCaptureApp.on_close(batch)
    assert prompts==["ask"] and stopped==["stop"] and batch._batch_close_after_stop
    events=[]
    pending=SimpleNamespace(_batch_active=False,_ui_worker_close_wait={("file",1)},
        _ui_close_requested=False,_ui_worker_generations={"file":1},
        _invalidate_ui_worker=lambda key:events.append(("invalidate",key)),
        status_var=SimpleNamespace(set=lambda s:events.append(("status",s))),
        withdraw=lambda:events.append(("withdraw",)),_ui_worker_poll_job=None,
        after=lambda delay,callback:events.append(("poll",delay)) or "job",
        _poll_ui_worker_queue=lambda:None)
    app.PictureCaptureApp.on_close(pending)
    assert pending._ui_close_requested and pending._ui_worker_poll_job=="job"
    assert ("withdraw",) in events and ("invalidate","file") in events
