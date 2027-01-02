"""Page decode cancellation at source, header, display and shutdown boundaries."""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from picture_capture.ui.controllers import page as owner
from picture_capture.ui.page_load_payload import PageLoadPayload


def scene(tmp_path):
    pages=[tmp_path/"p0.png",tmp_path/"p1.png",tmp_path/"p2.png"]
    for path in pages:
        with Image.new("RGB",(24,32),"white") as image:
            image.save(path)
    jobs,loaded,errors=[],[],[]
    app=NS(project=NS(root=tmp_path,images=pages),current_index=0,
           image=object(),_pending_page_index=None,view_scale=1.0,
           appearance_mode="light",status_var=NS(set=lambda _:None),
           _start_ui_worker=lambda *args:jobs.append(args),
           _invalidate_ui_worker=lambda *_:None,
           _set_page_list_selection=lambda *a,**kw:None,
           load_page=lambda *a,**kw:loaded.append((a,kw)),
           show_error=lambda *a:errors.append(a))
    controller=owner.PageController(app)
    assert controller.request_page_load(1)
    return controller,app,jobs,loaded,errors


@pytest.mark.parametrize("stage",["queued","stamp","header","display"])
@pytest.mark.parametrize("reason",["new_page","close","shutdown","project_switch"])
def test_retired_decode_stops_at_next_safe_boundary(tmp_path,monkeypatch,stage,reason):
    controller,app,jobs,loaded,errors=scene(tmp_path)
    calls,decoded,displays=[],[],[]
    def retire():
        if reason=="new_page":
            assert controller.request_page_load(2)
        elif reason=="close":
            app._ui_close_requested=True
        elif reason=="shutdown":
            app._ui_worker_shutdown=True
        else:
            app._project_switch_committing=True
    stamp=owner.page_load_source_stamp
    def observe(*args,**kwargs):
        calls.append("stamp")
        result=stamp(*args,**kwargs)
        if stage=="stamp":
            retire()
        return result
    opened=owner.Image.open
    def open_image(*args,**kwargs):
        calls.append("header")
        result=opened(*args,**kwargs)
        if stage=="header":
            retire()
        return result
    normalize=owner.normalize_owned_decoder_rgb
    def normalize_pixels(*args,**kwargs):
        calls.append("decode")
        image=normalize(*args,**kwargs)
        decoded.append(image)
        return image
    display=owner.prepare_page_display
    def prepare_display(*args,**kwargs):
        calls.append("display")
        image=display(*args,**kwargs)
        displays.append(image)
        if stage=="display":
            retire()
        return image
    monkeypatch.setattr(owner,"page_load_source_stamp",observe)
    monkeypatch.setattr(owner.Image,"open",open_image)
    monkeypatch.setattr(owner,"normalize_owned_decoder_rgb",normalize_pixels)
    monkeypatch.setattr(owner,"prepare_page_display",prepare_display)
    monkeypatch.setattr(owner,"read_observed_pdic",lambda *a,**kw:[])
    monkeypatch.setattr(owner,"read_observed_ppp",lambda *a,**kw:[])
    monkeypatch.setattr(owner,"prepare_observed_sections",lambda *a,**kw:[])
    if stage=="queued":
        retire()
    assert jobs[0][1]() is None
    assert calls=={"queued":[],"stamp":["stamp"],"header":["stamp","header"],
                   "display":["stamp","header","decode","display"]}[stage]
    for image in decoded+displays:
        with pytest.raises(ValueError,match="closed"):
            image.getpixel((0,0))
    assert not loaded and not errors


@pytest.mark.parametrize("reason",["close","shutdown","project_switch"])
def test_closed_or_switching_owner_cannot_adopt_already_queued_payload(tmp_path,reason):
    _,app,jobs,loaded,errors=scene(tmp_path)
    if reason=="close":
        app._ui_close_requested=True
    elif reason=="shutdown":
        app._ui_worker_shutdown=True
    else:
        app._project_switch_committing=True
    payload=PageLoadPayload(image=Image.new("RGB",(8,8)),display_image=Image.new("RGB",(4,4)))
    try:
        jobs[0][2](payload)
        jobs[0][3](RuntimeError("late"),"late detail")
        assert not loaded and not errors
        for image in payload.values():
            with pytest.raises(ValueError,match="closed"):
                image.getpixel((0,0))
    finally:
        for image in payload.values():
            image.close()


@pytest.mark.parametrize("boundary,expected_calls", [
    ("before_open", []),
    ("source_open", ["source"]),
    ("identity", ["source", "identity"]),
    ("reader", ["source", "identity", "reader"]),
    ("header", ["source", "identity", "reader", "header"]),
])
def test_decode_cancellation_releases_handles_without_allocating_pixels(
    tmp_path, monkeypatch, boundary, expected_calls,
):
    from contextlib import contextmanager
    from picture_capture.ui import page_load_freshness as freshness

    path = tmp_path / "scan.png"
    with Image.new("RGB", (20, 30), "white") as image:
        image.save(path)
    with path.open("rb") as source:
        identity = freshness.source_file_stamp(source)
    expected = ((str(path), *identity),)
    active = [boundary != "before_open"]
    calls, handles, headers = [], [], []

    def mark(name):
        calls.append(name)
        if boundary == name:
            active[0] = False

    original_open = Path.open
    original_stamp = freshness.source_file_stamp
    original_reader = freshness.duplicate_source_reader

    def source_open(self, *args, **kwargs):
        source = original_open(self, *args, **kwargs)
        handles.append(source)
        mark("source" if boundary != "source_open" else "source_open")
        if boundary == "source_open":
            calls[-1] = "source"
        return source

    def stamp(source):
        result = original_stamp(source)
        mark("identity")
        return result

    @contextmanager
    def reader(source):
        with original_reader(source) as decoder:
            handles.append(decoder)
            mark("reader")
            yield decoder

    def header(decoder):
        result = Image.open(decoder)
        headers.append(result)
        mark("header")
        return result

    def unexpected_pixels(*args):
        pytest.fail("retired source must not allocate or classify pixels")

    monkeypatch.setattr(Path, "open", source_open)
    monkeypatch.setattr(freshness, "source_file_stamp", stamp)
    monkeypatch.setattr(freshness, "duplicate_source_reader", reader)
    assert freshness.decode_observed_page(
        path, expected, open_image=header, normalize=unexpected_pixels,
        dpi=unexpected_pixels, grayscale=unexpected_pixels,
        should_continue=lambda: active[0],
    ) is None
    assert calls == expected_calls
    assert all(handle.closed for handle in handles)
    assert all(image.fp is None for image in headers)


def test_missing_inventory_index_retires_queued_decode(tmp_path):
    _, app, jobs, loaded, errors = scene(tmp_path)
    # Model an inventory reconciliation that has removed the target index.
    app.project.images[:] = app.project.images[:1]
    assert jobs[0][1]() is None
    jobs[0][2](None)
    assert not loaded and not errors
