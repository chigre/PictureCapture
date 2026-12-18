"""Adjacent-page caches carry the same final-commit freshness witness."""
from pathlib import Path
from types import SimpleNamespace
from threading import Lock
import json
import os

import pytest
from PIL import Image
from picture_capture.ui import review_page_lifecycle as lifecycle
from picture_capture.ui import project_session_workflow as session


@pytest.fixture
def scene(tmp_path):
    first, target = tmp_path / "001.png", tmp_path / "002.png"
    for page in (first, target):
        Image.new("RGB", (20, 30), "white").save(page)
    files = {"pdic": target.with_suffix(".pdic"), "ppp": target.with_suffix(".ppp"),
             "ocr": target.with_suffix(".json")}
    for kind, path in files.items():
        path.write_bytes(b'{"value":1}' if kind == "ocr" else b"old")
        os.utime(path, (1600000000, 1600000000))
    jobs, decodes, selections, statuses = [], [], [], []

    def decode(image):
        decodes.append(image.size)
        return image.copy().convert("RGB")

    def thread(**kw):
        return SimpleNamespace(start=lambda: jobs.append(kw["target"]))

    deps = SimpleNamespace(
        replace=lambda x: x, Image=Image, json=json, threading=SimpleNamespace(Thread=thread), Path=Path,
        ocr_cache_root=lambda root: root, ppp_read_path_for_image=lambda p: p.with_suffix(".ppp"),
        pdic_path=lambda p: p.with_suffix(".pdic"), read_pdic=lambda p: [SimpleNamespace(word=p.read_text())],
        normalize_page_rgb=decode, effective_page_settings=lambda x, *a: x,
        page_template_analysis_image=lambda image, *a: image, derive_geometry=lambda *a: None,
        read_page_sections=lambda p: [], sort_entries_reading_order=lambda entries, *a: entries,
        read_ppp=lambda p: [p.read_text()], _review_crop_context=lambda im, settings, *a: (settings, None),
        _review_line_box=lambda *a: (0, 0, 10, 10),
    )
    app = SimpleNamespace(
        project=SimpleNamespace(root=tmp_path, images=[first, target]), current_index=0,
        current_page=first, image=object(), settings=SimpleNamespace(), view_scale=1.0,
        canvas=SimpleNamespace(winfo_width=lambda: 800), _pending_page_index=1,
        review_window=None, _batch_active=False, _can_save_current_during_batch_navigation=lambda: True,
        _invalidate_ui_worker=lambda *_: None, _flush_deferred_page_save=lambda: None,
        _preprocess_mode_active=lambda: False, _save_current_page_by_mode=lambda **kw: None,
        status_var=SimpleNamespace(set=statuses.append),
        _set_page_list_selection=lambda i, **kw: selections.append(i),
    )
    review = SimpleNamespace(parent=app, review_zoom=1.0, _prefetch_lock=Lock(), _prefetched_pages={},
                             _prefetch_inflight=set(), _prefetch_closed=False,
                             _review_prefetch_key=lambda: ("settings",))
    review._prefetch_path_signature = lambda p: lifecycle._prefetch_path_signature(deps, p)
    review._page_prefetch_signature_for = lambda root, p: lifecycle._page_prefetch_signature_for(review, deps, root, p)
    review._page_prefetch_signature = lambda p: lifecycle._page_prefetch_signature(review, deps, p)
    return SimpleNamespace(app=app, review=review, deps=deps, target=target, files=files,
                           jobs=jobs, decodes=decodes, selections=selections, statuses=statuses)


def replace_same_stamp(path):
    before = path.stat()
    data = path.read_bytes()
    replacement = path.with_name(path.name + ".tmp")
    replacement.write_bytes(data.replace(b"1", b"2") if path.suffix == ".json" else b"new")
    assert replacement.stat().st_size == before.st_size
    os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
    os.replace(replacement, path)
    assert path.stat().st_mtime_ns == before.st_mtime_ns


def warm(scene):
    lifecycle._schedule_adjacent_preload(scene.review, scene.deps)
    assert scene.review._prefetch_inflight == {1}
    scene.jobs.pop(0)()
    assert not scene.review._prefetch_inflight


@pytest.mark.parametrize("kind", ["pdic", "ppp", "ocr"])
def test_same_size_replacement_on_take(scene, kind):
    warm(scene)
    assert 1 in scene.review._prefetched_pages
    old = scene.review._page_prefetch_signature(scene.target)
    replace_same_stamp(scene.files[kind])
    assert scene.review._page_prefetch_signature(scene.target) == old
    assert lifecycle._take_prefetched_page(scene.review, scene.deps, 1) is None


@pytest.mark.parametrize("kind", ["pdic", "ppp", "ocr"])
def test_replacement_during_crop_prevents_publication(scene, kind):
    original = scene.deps._review_line_box

    def mutate(*args):
        replace_same_stamp(scene.files[kind])
        return original(*args)

    scene.deps._review_line_box = mutate
    warm(scene)
    assert not scene.review._prefetched_pages


@pytest.mark.parametrize("kind", ["pdic", "ppp", "ocr"])
def test_replacement_invalidates_cached_worker_reuse(scene, kind):
    warm(scene)
    cached = scene.review._prefetched_pages[1]
    replace_same_stamp(scene.files[kind])
    warm(scene)
    assert scene.review._prefetched_pages[1] is not cached
    assert len(scene.decodes) == 2


@pytest.mark.parametrize("kind", ["pdic", "ppp", "ocr"])
def test_after_take_before_live_commit(scene, kind, monkeypatch):
    from picture_capture.proofreading import transactions

    warm(scene)
    payload = lifecycle._take_prefetched_page(scene.review, scene.deps, 1)
    assert payload is not None
    scene.app._flush_deferred_page_save = lambda: replace_same_stamp(scene.files[kind])
    deps = SimpleNamespace(**{name: None for name in (
        "Image", "ImageTk", "json", "touch_recent_project", "read_page_sections", "read_pdic",
        "read_ppp", "normalize_page_rgb", "normalize_appearance_mode",
    )}, pdic_path=scene.deps.pdic_path, ppp_read_path_for_image=scene.deps.ppp_read_path_for_image,
        ocr_cache_root=scene.deps.ocr_cache_root)
    monkeypatch.setattr(transactions, "_marker_present", lambda *_: False)
    monkeypatch.setattr(transactions, "recover_pending_for_page", lambda *a, **kw: True)
    assert session.load_page(scene.app, deps, 1, preloaded=payload, skip_current_save=True) is False
    assert scene.app.current_index == 0 and scene.app.current_page.name == "001.png"
    assert scene.selections == [0] and "无法核验" in scene.statuses[-1]


def test_unchanged_cache_remains_reusable(scene):
    warm(scene)
    cached = scene.review._prefetched_pages[1]
    warm(scene)
    assert scene.review._prefetched_pages[1] is cached and len(scene.decodes) == 1
    assert lifecycle._take_prefetched_page(scene.review, scene.deps, 1) is cached


def test_unreadable_stamp_does_not_build_cache(scene, monkeypatch):
    original = Path.stat

    def bad(path, *a, **kw):
        if path == scene.files["pdic"]:
            raise PermissionError("private path")
        return original(path, *a, **kw)

    monkeypatch.setattr(Path, "stat", bad)
    warm(scene)
    assert not scene.review._prefetched_pages


def test_missing_sidecars_are_valid(scene):
    scene.files["ppp"].unlink()
    scene.files["ocr"].unlink()
    scene.deps.read_ppp = lambda p: []
    warm(scene)
    assert lifecycle._take_prefetched_page(scene.review, scene.deps, 1) is not None



def test_stale_taken_cache_releases_all_owned_images(scene):
    warm(scene)
    payload = scene.review._prefetched_pages[1]
    images = [payload["image"], payload["display_image"], *payload["review_crops"]]
    replace_same_stamp(scene.files["pdic"])
    assert lifecycle._take_prefetched_page(scene.review, scene.deps, 1) is None
    for image in images:
        with pytest.raises(ValueError):
            image.getpixel((0, 0))


@pytest.mark.parametrize("failure", ["budget", "read_error", "changed", "closed"])
def test_unpublished_prefetch_closes_decoded_image(scene, failure, monkeypatch):
    decoded = []
    original = scene.deps.normalize_page_rgb
    def decode(image):
        result = original(image)
        decoded.append(result)
        return result
    scene.deps.normalize_page_rgb = decode
    if failure == "budget":
        monkeypatch.setattr(lifecycle, "_REVIEW_PREFETCH_PAGE_BYTES", 3000)
    elif failure == "read_error":
        def fail(_):
            raise OSError("synthetic sidecar read error")
        scene.deps.read_pdic = fail
    else:
        original_box = scene.deps._review_line_box
        def box(*args):
            if failure == "changed":
                replace_same_stamp(scene.files["pdic"])
            else:
                scene.review._prefetch_closed = True
            return original_box(*args)
        scene.deps._review_line_box = box
    warm(scene)
    assert len(decoded) == 1 and not scene.review._prefetched_pages
    with pytest.raises(ValueError):
        decoded[0].getpixel((0, 0))


def test_prefetched_page_transfer_releases_only_unadopted_pixels(scene):
    warm(scene)
    cached = scene.review._prefetched_pages[1]
    scene.review.save = lambda **kw: True
    scene.review._take_prefetched_page = lambda i: lifecycle._take_prefetched_page(scene.review, scene.deps, i)
    def commit(delta, *, preloaded, **kw):
        scene.app.image = preloaded["image"]
        scene.review._review_display_crops = list(preloaded["review_crops"])
    scene.app.change_page = commit
    lifecycle.change_page(scene.review, scene.deps, 1)
    assert scene.app.image.getpixel((0, 0)) == (255, 255, 255)
    assert scene.review._review_display_crops[0].getpixel((0, 0)) == (255, 255, 255)
    with pytest.raises(ValueError):
        cached["display_image"].getpixel((0, 0))


@pytest.mark.parametrize("cancel_at", ["decode", "geometry", "never"])
def test_prefetch_close_during_expensive_stage_skips_later_work(scene, cancel_at):
    from threading import Event, Thread

    entered, resume = Event(), Event()
    decoded, calls = [], []
    original_decode = scene.deps.normalize_page_rgb
    original_pdic = scene.deps.read_pdic
    original_geometry = scene.deps.derive_geometry
    original_sections = scene.deps.read_page_sections

    def checkpoint(name):
        calls.append(name)
        if name == cancel_at:
            entered.set()
            if not resume.wait(5):
                raise RuntimeError("test cancellation timed out")

    def decode(image):
        result = original_decode(image)
        decoded.append(result)
        checkpoint("decode")
        return result

    def pdic(path):
        calls.append("pdic")
        return original_pdic(path)

    def geometry(*args):
        checkpoint("geometry")
        return original_geometry(*args)

    def sections(path):
        calls.append("sections")
        return original_sections(path)

    scene.deps.normalize_page_rgb = decode
    scene.deps.read_pdic = pdic
    scene.deps.derive_geometry = geometry
    scene.deps.read_page_sections = sections
    lifecycle._schedule_adjacent_preload(scene.review, scene.deps)
    worker = Thread(target=scene.jobs.pop(0), daemon=True)
    worker.start()
    try:
        if cancel_at != "never":
            assert entered.wait(3)
            scene.review._prefetch_closed = True
    finally:
        resume.set()
        worker.join(5)
    assert not worker.is_alive()
    assert not scene.review._prefetch_inflight
    assert len(decoded) == 1
    if cancel_at == "never":
        assert calls == ["decode", "pdic", "geometry", "sections"]
        payload = scene.review._prefetched_pages.pop(1)
        try:
            assert payload["image"] is decoded[0]
            assert decoded[0].getpixel((0, 0)) == (255, 255, 255)
        finally:
            lifecycle._release_prefetch_pixels(payload)
    else:
        assert not scene.review._prefetched_pages
        with pytest.raises(ValueError):
            decoded[0].getpixel((0, 0))
        assert calls == (["decode"] if cancel_at == "decode"
                         else ["decode", "pdic", "geometry"])


def test_auto_zoom_prefetch_keeps_the_page_but_skips_unused_crops(scene):
    review = scene.review
    review.review_zoom_auto = True
    review._review_prefetch_key = lambda: lifecycle._review_prefetch_key(review, scene.deps)

    def forbidden(*_):
        pytest.fail("Auto Review never consumes prefetched fixed-scale crops")

    scene.deps._review_crop_context = forbidden
    scene.deps._review_line_box = forbidden
    warm(scene)
    cached = review._prefetched_pages[1]
    assert cached["review_crops"] == []
    assert cached["image"].getpixel((0, 0)) == (255, 255, 255)
    assert cached["entries"][0].word == "old"

    review.review_zoom = 1.7  # previous page's automatic output, not an input
    warm(scene)
    assert review._prefetched_pages[1] is cached
    assert lifecycle._take_prefetched_page(review, scene.deps, 1) is cached
    lifecycle._release_prefetch_pixels(cached)


def test_zoom_mode_toggle_invalidates_auto_cache_and_fixed_zoom_builds_crops(scene):
    review = scene.review
    review.review_zoom_auto = True
    review._review_prefetch_key = lambda: lifecycle._review_prefetch_key(review, scene.deps)
    warm(scene)
    cached = review._prefetched_pages[1]
    assert not cached["review_crops"]

    review.review_zoom_auto = False  # same numeric zoom, different mode
    assert lifecycle._take_prefetched_page(review, scene.deps, 1) is None
    with pytest.raises(ValueError, match="closed"):
        cached["image"].getpixel((0, 0))

    warm(scene)
    fixed = lifecycle._take_prefetched_page(review, scene.deps, 1)
    assert [crop.size for crop in fixed["review_crops"]] == [(10, 10)]
    assert fixed["review_crops"][0].getpixel((0, 0)) == (255, 255, 255)
    lifecycle._release_prefetch_pixels(fixed)


@pytest.mark.parametrize("appearance,binary,limited", [
    ("light", False, False), ("dark", False, False),
    ("dark", True, False), ("dark", False, True),
])
def test_prefetch_prepares_only_adoptable_main_display(scene, monkeypatch, appearance, binary, limited):
    from picture_capture.ui.appearance import themed_display_image

    scene.app.appearance_mode = appearance
    scene.app.binary_preview_var = SimpleNamespace(get=lambda: binary)
    scene.review.review_zoom_auto = True
    if limited:
        monkeypatch.setattr(lifecycle, "_REVIEW_PREFETCH_PAGE_BYTES", 6000)
    warm(scene)
    payload = lifecycle._take_prefetched_page(scene.review, scene.deps, 1)
    assert payload["appearance_mode"] == appearance
    assert payload["image"].getpixel((0, 0)) == (255, 255, 255)
    try:
        if binary or limited:
            assert payload["display_image"] is None
        else:
            with Image.new("RGB", (20, 30), "white") as original:
                expected = themed_display_image(original, appearance)
                assert payload["display_image"].tobytes() == expected.tobytes()
                if expected is not original:
                    expected.close()
    finally:
        lifecycle._release_prefetch_pixels(payload)



def test_dark_preview_failure_preserves_the_validated_page(scene, monkeypatch):
    scene.app.appearance_mode = "dark"
    scene.review.review_zoom_auto = True

    def fail(*_args, **_kwargs):
        raise OSError("synthetic display conversion failure")

    monkeypatch.setattr(lifecycle, "prepare_page_display", fail)
    warm(scene)
    payload = lifecycle._take_prefetched_page(scene.review, scene.deps, 1)
    assert payload is not None
    assert payload["display_image"] is None
    assert payload["image"].getpixel((0, 0)) == (255, 255, 255)
    assert payload["page_load_source_stamp"] is not None
    lifecycle._release_prefetch_pixels(payload)


def test_auto_zoom_prefetch_builds_target_width_crop_witness(scene):
    review = scene.review
    review.review_zoom_auto = True
    review._review_image_area_width = lambda: 30
    scene.deps.read_pdic = lambda _: [SimpleNamespace(x=4, y=5, word="old")]
    warm(scene)
    payload = lifecycle._take_prefetched_page(review, scene.deps, 1)
    try:
        assert payload["review_auto_crop_witness"] == (30, 2.9699999999999998, ((4, 5, "old"),))
        assert [crop.size for crop in payload["review_crops"]] == [(30, 30)]
    finally:
        lifecycle._release_prefetch_pixels(payload)


@pytest.mark.parametrize("mask", [False, True])
def test_neighbor_geometry_borrows_exact_unmasked_source_only(scene, monkeypatch, mask):
    from picture_capture.models import AppSettings
    from picture_capture.preprocess.page_pixels import normalize_page_rgb
    from picture_capture.profile.semantics import page_template_analysis_image
    from picture_capture.processing import derive_geometry

    scene.app.settings = AppSettings(columns=1, layout_columns_policy="fixed",
                                     column_width=15, manual_x=0,
                                     profile_header_mode="present" if mask else "auto")
    scene.app.binary_preview_var = SimpleNamespace(get=lambda: True)
    scene.deps.normalize_page_rgb = normalize_page_rgb
    scene.deps.page_template_analysis_image = page_template_analysis_image
    scene.deps.derive_geometry = derive_geometry
    original_copy = Image.Image.copy
    copies = []
    def observe(image, *args, **kwargs):
        if image.size == (20, 30):
            copies.append(image.mode)
        return original_copy(image, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "copy", observe)
    warm(scene)
    payload = lifecycle._take_prefetched_page(scene.review, scene.deps, 1)
    try:
        assert payload is not None
        assert copies == (["RGB"] if mask else [])
        assert payload["image"].getpixel((0, 0)) == (255, 255, 255)
    finally:
        lifecycle._release_prefetch_pixels(payload)


def test_neighbor_gray_decoder_resizes_display_and_crops_one_band(scene, monkeypatch):
    from picture_capture.preprocess.page_pixels import normalize_page_rgb

    with Image.new("L", (600, 200), 120) as source:
        source.putpixel((13, 19), 64)
        source.save(scene.target)
        with normalize_page_rgb(source) as normalized:
            with normalized.resize((300, 100), Image.Resampling.LANCZOS) as expected:
                expected_pixels = expected.tobytes()
    scene.deps.normalize_page_rgb = normalize_page_rgb
    scene.app.appearance_mode = "light"
    scene.app.view_scale = 0.5
    scene.app.binary_preview_var = SimpleNamespace(get=lambda: False)
    scene.review.review_zoom = 0.5
    scene.deps._review_line_box = lambda *_: (0, 0, 600, 200)
    original_resize = Image.Image.resize
    seen = []
    def observe(image, *args, **kwargs):
        if image.size == (600, 200):
            seen.append(image.mode)
        return original_resize(image, *args, **kwargs)
    monkeypatch.setattr(Image.Image, "resize", observe)
    monkeypatch.setattr(Image.Image, "getcolors",
                        lambda *_: pytest.fail("known gray decoder must not need histogram"))
    warm(scene)
    payload = lifecycle._take_prefetched_page(scene.review, scene.deps, 1)
    try:
        assert payload is not None
        assert seen == ["L", "L"]
        assert payload["review_crops"][0].tobytes() == expected_pixels
        assert payload["display_image"].tobytes() == expected_pixels
    finally:
        lifecycle._release_prefetch_pixels(payload)


def _make_retargetable_scan(scene, monkeypatch):
    a, b = scene.target.with_name("source-a.png"), scene.target.with_name("source-b.png")
    scene.target.replace(a)
    Image.new("RGB", (20, 30), "black").save(b)
    try:
        scene.target.symlink_to(a)
    except (OSError, NotImplementedError):
        pytest.skip("filesystem does not allow symlinks")
    original = Image.open
    switched = []
    def retarget(source, *args, **kwargs):
        if isinstance(source, (str, Path)) and Path(source) != scene.target:
            return original(source, *args, **kwargs)
        if not isinstance(source, (str, Path)):
            try:
                matches = os.fstat(source.fileno()).st_ino == a.stat().st_ino
            except (AttributeError, OSError, ValueError):
                matches = False
            if not matches:
                return original(source, *args, **kwargs)
        scene.target.unlink()
        scene.target.symlink_to(b)
        try:
            switched.append(True)
            return original(source, *args, **kwargs)
        finally:
            scene.target.unlink()
            scene.target.symlink_to(a)
    monkeypatch.setattr(Image, "open", retarget)
    return switched


def test_neighbor_prefetch_decodes_bound_scan_not_transient_link_target(scene, monkeypatch):
    switched = _make_retargetable_scan(scene, monkeypatch)
    warm(scene)
    payload = lifecycle._take_prefetched_page(scene.review, scene.deps, 1)
    assert payload is not None
    try:
        assert switched
        assert payload["image"].getpixel((0, 0)) == (255, 255, 255)
        assert payload["page_load_source_stamp"] is not None
    finally:
        lifecycle._release_prefetch_pixels(payload)


def test_sync_main_load_uses_same_bound_scan(scene, monkeypatch):
    from picture_capture import app as app_module
    from picture_capture.proofreading import transactions
    switched = _make_retargetable_scan(scene, monkeypatch)
    deps = app_module._project_session_deps()
    monkeypatch.setattr(transactions, "_marker_present", lambda *_: False)
    monkeypatch.setattr(transactions, "recover_pending_for_page", lambda *a, **kw: True)
    scene.files["pdic"].write_text("詞#3#4#15#13#002#001#@\n", encoding="utf-8")
    scene.app._ppp_read_path = deps.ppp_read_path_for_image
    class CommitObserved(Exception):
        pass
    def stop_after_primary_commit(_):
        raise CommitObserved
    scene.app._auxiliary_controller = SimpleNamespace(load_page=stop_after_primary_commit)
    # Only the actual primary-file staging and ownership transfer matter.
    # Stop the fake UI's later drawing phase after that real commit.
    with pytest.raises(CommitObserved):
        session.load_page(scene.app, deps, 1, skip_current_save=True)
    try:
        assert switched and scene.app.current_page == scene.target
        assert scene.app.image.getpixel((0, 0)) == (255, 255, 255)
    finally:
        scene.app.image.close()


def test_taken_cache_is_revalidated_after_reading_section(scene, monkeypatch):
    from picture_capture.proofreading import transactions

    warm(scene)
    payload = lifecycle._take_prefetched_page(scene.review, scene.deps, 1)
    assert payload is not None
    old_image = scene.app.image
    old_page = scene.app.current_page
    deps = SimpleNamespace(
        Image=Image, ImageTk=object(), touch_recent_project=lambda *_a, **_kw: None,
        ocr_cache_root=scene.deps.ocr_cache_root, pdic_path=scene.deps.pdic_path,
        ppp_read_path_for_image=scene.deps.ppp_read_path_for_image,
        read_pdic=scene.deps.read_pdic, read_ppp=scene.deps.read_ppp,
        normalize_page_rgb=scene.deps.normalize_page_rgb,
        normalize_appearance_mode=lambda mode: mode,
    )
    def read_sections(_page):
        replace_same_stamp(scene.files["pdic"])
        return []
    deps.read_page_sections = read_sections
    scene.app._auxiliary_controller = SimpleNamespace(
        load_page=lambda _: pytest.fail("stale staged PDIC must not become the current page")
    )
    monkeypatch.setattr(transactions, "_marker_present", lambda *_: False)
    monkeypatch.setattr(transactions, "recover_pending_for_page", lambda *a, **kw: True)
    try:
        assert session.load_page(scene.app, deps, 1, preloaded=payload, skip_current_save=True) is False
        assert scene.app.image is old_image and scene.app.current_page == old_page
        assert scene.app.current_index == 0 and scene.selections == [0]
        assert "请重新切换" in scene.statuses[-1]
    finally:
        lifecycle._release_prefetch_pixels(payload)


def test_prefetch_rejects_oversized_header_before_pixel_decode(scene, monkeypatch):
    monkeypatch.setattr(lifecycle, "_REVIEW_PREFETCH_PAGE_BYTES", 1)
    warm(scene)
    assert not scene.review._prefetched_pages
    assert not scene.decodes


def test_sync_primary_commit_does_not_require_optional_ocr_diagnostic_stamp(scene, monkeypatch):
    from picture_capture import app as app_module
    from picture_capture.proofreading import transactions
    deps = app_module._project_session_deps()
    # The optional OCR cache may be unavailable; primary files are normal.
    scene.files["pdic"].write_text("詞#3#4#15#13#002#001#@\n", encoding="utf-8")
    scene.app._ppp_read_path = deps.ppp_read_path_for_image
    real_stat = Path.stat
    optional = deps.ocr_cache_root(scene.app.project.root) / f"{scene.target.stem}.json"
    def unavailable(path, *args, **kwargs):
        if path == optional:
            raise PermissionError("optional OCR cache cannot be inspected")
        return real_stat(path, *args, **kwargs)
    monkeypatch.setattr(Path, "stat", unavailable)
    monkeypatch.setattr(transactions, "_marker_present", lambda *_: False)
    monkeypatch.setattr(transactions, "recover_pending_for_page", lambda *a, **kw: True)
    class CommitObserved(Exception):
        pass
    def observe_commit(_):
        raise CommitObserved
    scene.app._auxiliary_controller = SimpleNamespace(load_page=observe_commit)
    with pytest.raises(CommitObserved):
        session.load_page(scene.app, deps, 1, skip_current_save=True)
    try:
        assert scene.app.current_page == scene.target
        assert scene.app.image.getpixel((0, 0)) == (255, 255, 255)
        assert scene.app.entries[0].word == "詞"
    finally:
        scene.app.image.close()


def test_sync_main_refuses_replaced_pdic_after_staging_primary_files(scene, monkeypatch):
    from dataclasses import replace
    from picture_capture import app as app_module
    from picture_capture.proofreading import transactions

    deps = app_module._project_session_deps()
    pdic = deps.pdic_path(scene.target)
    pdic.parent.mkdir(parents=True, exist_ok=True)
    pdic.write_text("詞#3#4#15#13#002#001#@\n", encoding="utf-8")
    scene.app._ppp_read_path = deps.ppp_read_path_for_image
    old_image, old_page = scene.app.image, scene.app.current_page
    def replaced_after_read(path):
        entries = deps.read_pdic(path)
        original = path.stat()
        replacement = path.with_suffix(".replacement")
        replacement.write_bytes(path.read_bytes().replace("詞".encode(), "字".encode()))
        assert replacement.stat().st_size == original.st_size
        os.utime(replacement, ns=(original.st_atime_ns, original.st_mtime_ns))
        os.replace(replacement, path)
        return entries
    monkeypatch.setattr(transactions, "_marker_present", lambda *_: False)
    monkeypatch.setattr(transactions, "recover_pending_for_page", lambda *a, **kw: True)
    scene.app._auxiliary_controller = SimpleNamespace(
        load_page=lambda _: pytest.fail("stale primary files must not be committed")
    )
    assert session.load_page(
        scene.app, replace(deps, read_pdic=replaced_after_read), 1, skip_current_save=True
    ) is False
    assert scene.app.image is old_image and scene.app.current_page == old_page
    assert scene.selections == [0] and "请重新切换" in scene.statuses[-1]
    assert "字" in pdic.read_text(encoding="utf-8")
