"""R4.2 synthetic crop callback ownership after in-place source image replacement.

Only temporary synthetic BMP pixels; no real scan, OCR, Tk root or saved project.
"""
from dataclasses import dataclass, replace
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from picture_capture.ui import review_workspace_workflow as flow
from picture_capture.ui.overlay_layout_helpers import review_auto_fit_zoom


@dataclass
class Entry:
    word: str = "synthetic"
    x: int = 12
    y: int = 34


@dataclass
class Settings:
    review_zoom_percent: int = 100


def _normalize_and_notify(opened, after_read):
    # Capture pixels from the already-opened image before the path is replaced.
    pixels = opened.convert("RGB")
    if after_read is not None:
        after_read()
    return pixels


def _start(page: Path, *, after_read=None, auto_zoom=False, defer=False):
    row = Entry()
    rows = [row, Entry(x=24)] if auto_zoom else [row]
    callbacks, rendered, retried, errors = [], [], [], []
    parent = SimpleNamespace(
        project=object(), current_page=page, current_index=0, image=object(),
        settings=Settings(), canvas=SimpleNamespace(winfo_width=lambda: 800),
        _ordered_entries_reading_order=lambda: rows,
        _start_ui_worker=lambda key, work, done, fail: callbacks.append((work, done, fail)),
        status_var=SimpleNamespace(set=errors.append),
    )
    review = SimpleNamespace(
        parent=parent, vars=[SimpleNamespace(get=lambda: "synthetic") for _ in rows],
        row_entries=rows, active_index=0, _filter_rows_active=False,
        review_zoom_auto=auto_zoom, review_zoom=1.0, _prefetch_closed=False,
        review_zoom_var=SimpleNamespace(set=lambda *_: None),
        _review_render_worker_key="source-content-worker",
        _bound_row_entries=lambda: rows, _review_image_area_width=lambda: 8 if auto_zoom else 700,
        winfo_exists=lambda: True, render_rows=lambda **kw: rendered.append(kw),
        _request_render_rows=lambda **kw: retried.append(kw), editors=[],
        rows=SimpleNamespace(winfo_children=lambda: [object()]),
    )
    deps = SimpleNamespace(
        ttk=SimpleNamespace(), tk=SimpleNamespace(TclError=RuntimeError),
        Image=Image, _format_layout_percent=str,
        _review_crop_context=lambda *a: (None, object()),
        _review_line_box=lambda entry, *a, **kw: (0, 0, 6 if auto_zoom and entry.x == 12 else 12, 12),
        sync_review_entry_classification=lambda *_: None,
        normalize_page_rgb=lambda opened: _normalize_and_notify(opened, after_read),
        review_auto_fit_zoom=review_auto_fit_zoom, replace=replace,
    )
    flow._request_render_rows(review, deps, focus_index=0)
    assert len(callbacks) == 1
    if defer:
        return review, deps, callbacks
    # Execute the real crop worker against the original red synthetic image.
    try:
        payload = callbacks[0][0]()
    except OSError as exc:
        if after_read is None:
            raise
        # The combined worker detects a changed source before publishing any
        # crop. Deliver the actual terminal error through its original owner.
        def deliver_error(error=exc):
            callbacks[0][2](error, "")
        return rendered, retried, deliver_error, callbacks, errors
    assert payload[0][0].getpixel((0, 0)) == (255, 0, 0)
    if auto_zoom:
        assert payload[1] == pytest.approx(8 * 0.99 / 12)
        assert [crop.size for crop in payload[0]] == [(4, 8), (8, 8)]
    def deliver():
        callbacks[0][1](payload)
    deliver.crops = payload[0]
    return rendered, retried, deliver, callbacks, errors


def _write_bmp(page: Path, rgb):
    Image.new("RGB", (12, 12), rgb).save(page, format="BMP")


def test_same_path_same_size_same_mtime_changed_pixels_reject_old_crop(tmp_path):
    page = tmp_path / "page.bmp"
    _write_bmp(page, (255, 0, 0))
    original = page.read_bytes()
    stamp = page.stat()
    rendered, retried, deliver, callbacks, errors = _start(page)
    _write_bmp(page, (0, 0, 255))
    os.utime(page, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert page.read_bytes() != original
    assert page.stat().st_size == stamp.st_size
    assert page.stat().st_mtime_ns == stamp.st_mtime_ns
    assert not rendered, "crop was rendered before final verification"
    deliver()
    assert len(callbacks) == 1
    assert not rendered, "old crop pixels were painted after source content changed"
    assert errors and not retried


@pytest.mark.parametrize("auto_zoom", [False, True])
def test_same_path_unchanged_pixels_accept_crop(tmp_path, monkeypatch, auto_zoom):
    page = tmp_path / "page.bmp"
    _write_bmp(page, (255, 0, 0))
    original_resize = Image.Image.resize

    def no_same_size_copy(image, size, *args, **kwargs):
        assert tuple(size) != image.size, "unchanged crop must not be copied by resize"
        return original_resize(image, size, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "resize", no_same_size_copy)
    real_digest = flow.source_file_digest
    content_checks = []
    def observed_digest(*args, **kwargs):
        result = real_digest(*args, **kwargs)
        content_checks.append(result)
        return result
    monkeypatch.setattr(flow, "source_file_digest", observed_digest)
    rendered, retried, deliver, callbacks, errors = _start(page, auto_zoom=auto_zoom)
    assert len(content_checks) == 1, "crop worker must independently verify the source bytes"
    assert not rendered, "unverified crop was painted"
    deliver()
    assert len(callbacks) == 1, "verification must not create another Tk-worker round-trip"
    assert len(content_checks) == 2 and content_checks[0] == content_checks[1]
    assert len(rendered) == 1, "unchanged source must render after both content checks"
    assert not retried and not errors
    assert [crop.size for crop in rendered[0]["preloaded_crops"]] == ([(4, 8), (8, 8)] if auto_zoom else [(12, 12)])


@pytest.mark.parametrize("stable_metadata", [False, True])
def test_source_replaced_while_worker_is_cropping_reject_old_pixels(tmp_path, monkeypatch, stable_metadata):
    if stable_metadata:
        monkeypatch.setattr(flow, "source_file_stamp", lambda stream: (1, 2, 486, 3, 4))
    actual_crop = Image.Image.crop
    private_crops = []

    def tracked_crop(image, *args, **kwargs):
        result = actual_crop(image, *args, **kwargs)
        private_crops.append(result)
        return result

    monkeypatch.setattr(Image.Image, "crop", tracked_crop)
    page = tmp_path / "page.bmp"
    _write_bmp(page, (255, 0, 0))
    original = page.read_bytes()
    stamp = page.stat()

    def replace_during_worker():
        # Worker has read red pixels; mutate the same path before crop finishes.
        _write_bmp(page, (0, 0, 255))
        os.utime(page, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))

    rendered, retried, deliver, callbacks, errors = _start(page, after_read=replace_during_worker)
    assert page.read_bytes() != original
    assert page.stat().st_size == stamp.st_size
    assert page.stat().st_mtime_ns == stamp.st_mtime_ns
    assert not rendered, "worker must not publish an unverifiable crop"
    deliver()
    assert len(callbacks) == 1
    assert not rendered, "worker crop from pre-replacement pixels was painted"
    assert errors and not retried
    assert private_crops
    for crop in private_crops:
        with pytest.raises(ValueError, match="closed image"):
            crop.getpixel((0, 0))


@pytest.mark.parametrize("stable_metadata", [False, True])
def test_render_callback_rechecks_source_after_worker_verification(tmp_path, monkeypatch, stable_metadata):
    """A verified worker result must not authorize an obsolete crop."""
    if stable_metadata:
        # Some filesystems expose equal metadata across a rewrite and mtime reset.
        monkeypatch.setattr(flow, "source_file_stamp", lambda stream: (1, 2, 486, 3, 4))
    page = tmp_path / "page.bmp"
    _write_bmp(page, (255, 0, 0))
    stamp = page.stat()
    rendered, retried, deliver, callbacks, errors = _start(page)
    assert len(callbacks) == 1, "crop worker verifies content before returning"
    assert not rendered, "crop was rendered before final source verification"
    _write_bmp(page, (0, 0, 255))
    os.utime(page, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    deliver()
    assert not rendered, "source changed after verification read; stale crop was rendered"
    assert errors and not retried
    for crop in deliver.crops:
        with pytest.raises(ValueError, match="closed image"):
            crop.getpixel((0, 0))

def test_superseded_review_crop_worker_does_not_read_source(tmp_path, monkeypatch):
    page = tmp_path / "page.bmp"
    _write_bmp(page, (255, 0, 0))
    review, deps, callbacks = _start(page, defer=True)
    flow._request_render_rows(review, deps, focus_index=0)
    assert len(callbacks) == 2
    read = flow._read_crop_source_bytes
    reads = []
    monkeypatch.setattr(flow, "_read_crop_source_bytes",
                        lambda path: reads.append(path) or read(path))
    assert callbacks[0][0]() is None
    assert reads == []
    result = callbacks[1][0]()
    assert reads == [page] and result[0][0].getpixel((0, 0)) == (255, 0, 0)
    for crop in result[0]:
        crop.close()


def test_retired_crop_worker_closes_partial_pixels(tmp_path, monkeypatch):
    page = tmp_path / "page.bmp"
    _write_bmp(page, (255, 0, 0))
    review, _, callbacks = _start(page, auto_zoom=True, defer=True)
    cropped = []
    original = Image.Image.crop

    def retire_after_first(image, box):
        result = original(image, box)
        cropped.append(result)
        flow.retire_review_render(review)
        return result

    monkeypatch.setattr(Image.Image, "crop", retire_after_first)
    assert callbacks[0][0]() is None
    assert len(cropped) == 1
    with pytest.raises(ValueError, match="closed"):
        cropped[0].getpixel((0, 0))


def test_failed_replacement_launch_does_not_retire_previous_valid_crop(tmp_path):
    page = tmp_path / "page.bmp"
    _write_bmp(page, (255, 0, 0))
    review, deps, callbacks = _start(page, defer=True)
    previous = review._review_render_cancel

    def fail(*_args):
        raise RuntimeError("synthetic launch refusal")

    review.parent._start_ui_worker = fail
    flow._request_render_rows(review, deps, focus_index=0)
    assert review._review_render_cancel is previous and not previous.is_set()
    result = callbacks[0][0]()
    assert result[0][0].getpixel((0, 0)) == (255, 0, 0)
    for crop in result[0]:
        crop.close()


@pytest.mark.parametrize("reason", ["filter", "missing_image", "cardinality", "exception"])
def test_native_refusal_releases_worker_crops_and_does_not_focus_old_rows(tmp_path, reason):
    from threading import Event
    page = tmp_path / "page.bmp"
    _write_bmp(page, (255, 0, 0))
    review, deps, callbacks = _start(page, defer=True)
    for name in ("_entry_font_spec", "_review_editor_font_size", "resolve_content_font_family",
                 "_focused_review_is_single_character", "simplified_entry_key"):
        setattr(deps, name, lambda *_: None)
    payload = callbacks[0][0]()
    old = Image.new("RGB", (1, 1), "blue")
    review._review_display_crops = [old]
    review.editors = [object()]
    review.focus_index = lambda *_: pytest.fail("refused render changed existing focus")
    review._reset_rows_scroll_top = lambda: pytest.fail("refused render changed scroll")
    gate = Event()
    review._initial_crop_priority = (gate, 0)
    original_order = review.parent._ordered_entries_reading_order

    def refuse(**kw):
        # Reproduce a change during the delivery call, AFTER the worker
        # freshness and owner checks. Real renderer must enter and refuse.
        if reason == "filter":
            review._filter_rows_active = True
        elif reason == "missing_image":
            review.parent.image = None
        elif reason == "cardinality":
            review.parent._ordered_entries_reading_order = lambda: []
        else:
            def fail():
                raise RuntimeError("injected native render error")
            review.parent._ordered_entries_reading_order = fail
        try:
            flow.render_rows(review, deps, **kw)
        finally:
            review.parent._ordered_entries_reading_order = original_order

    review.render_rows = refuse
    try:
        if reason == "exception":
            with pytest.raises(RuntimeError, match="injected native render error"):
                callbacks[0][1](payload)
        else:
            callbacks[0][1](payload)
        assert review._review_display_crops == [old]
        assert old.getpixel((0, 0)) == (0, 0, 255)
        assert gate.is_set()
        for crop in payload[0]:
            with pytest.raises(ValueError, match="closed"):
                crop.getpixel((0, 0))
    finally:
        old.close()


@pytest.mark.parametrize("changed", [False, True])
def test_review_uses_verified_startup_seed_or_decodes_new_source(tmp_path, monkeypatch, changed):
    from hashlib import sha256
    from picture_capture.preprocess.page_pixels import normalize_page_rgb
    from picture_capture.ui.startup_review_seed import StartupReviewSeed

    page = tmp_path / "page.bmp"
    _write_bmp(page, (255, 0, 0))
    review, deps, callbacks = _start(page, defer=True)
    parent = review.parent
    parent.image = Image.new("RGB", (12, 12), (255, 0, 0))
    private = parent.image.copy()
    seed = StartupReviewSeed(page, sha256(page.read_bytes()).digest(), private, False)
    parent._startup_review_seed = (parent.image, page, seed)
    deps.normalize_page_rgb = normalize_page_rgb
    if changed:
        stamp = page.stat()
        _write_bmp(page, (0, 0, 255))
        os.utime(page, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    decode = flow.normalize_owned_decoder_rgb
    calls = []
    monkeypatch.setattr(flow, "normalize_owned_decoder_rgb",
                        lambda *args: calls.append(True) or decode(*args))
    flow._request_render_rows(review, deps, focus_index=0)
    work, done, _ = callbacks[-1]
    payload = work()
    assert calls == ([True] if changed else [])
    assert payload[0][0].getpixel((0, 0)) == ((0, 0, 255) if changed else (255, 0, 0))
    assert seed.take(page, seed.digest) is None
    assert parent.image.getpixel((0, 0)) == (255, 0, 0)
    with pytest.raises(ValueError, match="closed"):
        private.getpixel((0, 0))
    done(payload)
    for crop in payload[0]:
        crop.close()
    parent.image.close()
