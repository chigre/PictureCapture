"""Optional proofreading prefetch has a pixel budget, not just a page count."""
from types import SimpleNamespace

from picture_capture.ui import review_page_lifecycle as owner


def payload(source=(100, 100), display=(100, 100), crops=()):
    return {
        "image": SimpleNamespace(size=source),
        "display_image": SimpleNamespace(size=display),
        "review_crops": [SimpleNamespace(size=size) for size in crops],
    }


def test_prefetch_budget_counts_source_display_and_all_crops():
    value = payload((100, 200), (50, 100), [(20, 30), (40, 50)])
    assert owner._prefetch_payload_pixel_bytes(value) == 4 * (20000 + 5000 + 600 + 2000)


def test_large_prefetch_payload_is_not_cached():
    cache = {}
    value = payload((6000, 8000), (1200, 1600))
    assert not owner._store_prefetched_page(cache, 1, value, 0)
    assert not cache


def test_prefetch_only_keeps_current_neighbors():
    cache = {0: payload(), 1: payload(), 2: payload(), 3: payload()}
    newest = payload(crops=[(100, 100)])
    assert owner._store_prefetched_page(cache, 8, newest, 7)
    assert cache == {8: newest}
    assert not owner._store_prefetched_page(cache, 2, payload(), 7)
    assert cache == {8: newest}


def test_prefetch_total_budget_evicts_old_neighbor(monkeypatch):
    monkeypatch.setattr(owner, "_REVIEW_PREFETCH_CACHE_BYTES", 100_000)
    monkeypatch.setattr(owner, "_REVIEW_PREFETCH_PAGE_BYTES", 80_000)
    cache = {}
    assert owner._store_prefetched_page(cache, 1, payload(), 2)
    newest = payload()
    assert owner._store_prefetched_page(cache, 3, newest, 2)
    assert cache == {3: newest}



def test_prefetch_cache_replacement_and_eviction_close_old_pixels():
    import pytest
    from PIL import Image
    def actual():
        return {"image": Image.new("RGB", (10, 10)),
                "display_image": Image.new("RGB", (5, 5)),
                "review_crops": [Image.new("RGB", (3, 3))]}
    old, stale, new = actual(), actual(), actual()
    cache = {1: old, 4: stale}
    assert owner._store_prefetched_page(cache, 1, new, 2)
    assert cache == {1: new}
    for discarded in (old, stale):
        for image in [discarded["image"], discarded["display_image"], *discarded["review_crops"]]:
            with pytest.raises(ValueError):
                image.getpixel((0, 0))
    assert new["image"].getpixel((0, 0)) == (0, 0, 0)
    owner._release_prefetch_pixels(new)


def test_review_close_drops_private_references_without_closing_borrowed_pixels():
    import weakref
    from PIL import Image
    from picture_capture.ui.review_trace_lifecycle import dispose_closed_review_resources

    source = Image.new("RGB", (10, 10))
    borrowed = Image.new("RGB", (3, 3), (23, 45, 67))
    private = Image.new("RGB", (3, 3))
    private_ref = weakref.ref(private)
    review = SimpleNamespace(parent=SimpleNamespace(image=source),
                             _review_display_crops=[private, private, borrowed, source],
                             _review_row_pictures=[object()])
    del private
    before = borrowed.tobytes()
    try:
        dispose_closed_review_resources(review)
        assert review._review_display_crops == []
        assert review._review_row_pictures == []
        assert private_ref() is None
        assert borrowed.tobytes() == before
        assert source.getpixel((0, 0)) == (0, 0, 0)
        dispose_closed_review_resources(review)
        assert borrowed.tobytes() == before
    finally:
        source.close()
        borrowed.close()


def test_prefetch_publication_failure_closes_unadopted_pixels(monkeypatch):
    import threading

    import pytest
    from PIL import Image

    project = object()
    view = SimpleNamespace(
        _prefetch_lock=threading.Lock(),
        _prefetch_anchor=(project, 2),
        _prefetch_closed=False,
        _prefetched_pages={},
        _prefetch_inflight={1},
    )
    with Image.new("RGB", (10, 10)) as image:
        candidate = {"image": image}

        def fail_during_eviction(cache, index, value, anchor):
            assert anchor == 2
            cache[index] = value
            raise OSError("cache eviction interrupted")

        monkeypatch.setattr(owner, "_store_prefetched_page", fail_during_eviction)
        with pytest.raises(OSError, match="cache eviction interrupted"):
            owner._complete_prefetch_worker(view, project, 1, candidate, candidate)

        assert 1 not in view._prefetch_inflight
        assert 1 not in view._prefetched_pages
        with pytest.raises(ValueError, match="closed"):
            image.getpixel((0, 0))


def test_dense_gray_prefetch_uses_only_budgeted_plane_and_preserves_rgb_crops(monkeypatch):
    from PIL import Image
    from picture_capture.ui.rgb_resize import finish_compact_review_crop
    from contextlib import closing
    # Overlapping strips deliberately exercise the dense threshold.
    with Image.new("L", (400, 300)) as mono:
        mono.putdata([(i * 17) % 256 for i in range(400 * 300)])
        with mono.convert("RGB") as image:
            boxes = [(-10, 0, 310, 300)] * 4
            reserve = owner._prefetch_pixel_bytes(image.size)
            plane = owner._prefetch_gray_plane(image, boxes, grayscale=True, zoom=0.5,
                                               reserved_bytes=reserve)
            assert plane is not None and plane.mode == "L"
            with closing(plane):
                for box in boxes:
                    with closing(plane.crop(box)) as strip, closing(image.crop(box)) as rgb:
                        with closing(finish_compact_review_crop(strip, (160, 150), Image.Resampling.LANCZOS)) as actual:
                            with closing(rgb.resize((160, 150), Image.Resampling.LANCZOS)) as expected:
                                assert actual.mode == expected.mode and actual.tobytes() == expected.tobytes()
            monkeypatch.setattr(owner, "_REVIEW_PREFETCH_PAGE_BYTES", reserve + image.width * image.height)
            assert owner._prefetch_gray_plane(image, boxes, grayscale=True, zoom=0.5,
                                              reserved_bytes=reserve) is None
            assert owner._prefetch_gray_plane(image, boxes, grayscale=False, zoom=0.5,
                                              reserved_bytes=reserve) is None


def test_optional_gray_plane_allocation_failure_falls_back(monkeypatch):
    from PIL import Image
    def fail(*args, **kwargs):
        raise MemoryError
    monkeypatch.setattr(owner, "dense_review_gray_source", fail)
    with Image.new("RGB", (100, 100)) as image:
        assert owner._prefetch_gray_plane(image, [(0, 0, 100, 100)] * 3,
                                         grayscale=True, zoom=0.5, reserved_bytes=40000) is None
        assert image.getpixel((0, 0)) == (0, 0, 0)
