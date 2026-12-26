"""Bounded byte-proven initial scan cache; no Tk display required."""
from hashlib import sha256
from types import SimpleNamespace
from weakref import ref
import gc

import pytest
from PIL import Image
from picture_capture.preprocess.page_pixels import normalize_page_rgb, normalize_owned_decoder_rgb
from picture_capture.runtime.source_file_stamp import source_file_stamp
from picture_capture.ui import startup_review_seed as owner
from picture_capture.ui.page_load_payload import PageLoadPayload


def capture_page(page, *, enabled=True, open_image=Image.open, normalize=normalize_page_rgb):
    with page.open("rb") as source:
        expected = ((str(page), *source_file_stamp(source)),)
        capture = owner.StartupScanCapture(page, expected, open_image, normalize, enabled=enabled)
        with capture.open(source) as opened:
            image = normalize_owned_decoder_rgb(opened, normalize)
        return capture, image


@pytest.mark.parametrize("mode", ["RGB", "L", "RGBA"])
def test_native_seed_is_private_and_exactly_matches_source_bytes(tmp_path, mode):
    page = tmp_path / "page.png"
    with Image.new(mode, (25, 21), 17) as scan:
        scan.save(page)
    capture, image = capture_page(page)
    seed = capture.snapshot(image, mode == "L")
    assert seed is not None
    expected = image.getpixel((0, 0))
    image.putpixel((0, 0), (255, 0, 0))
    pixels, gray = seed.take(page, sha256(page.read_bytes()).digest())
    assert pixels.getpixel((0, 0)) == expected and gray == (mode == "L")
    assert seed.take(page, seed.digest) is None
    seed.close()
    assert pixels.getpixel((0, 0)) == expected
    pixels.close()
    image.close()


@pytest.mark.parametrize("reason", ["disabled", "injected", "large_bytes", "large_pixels", "unsupported"])
def test_seed_budget_and_compatibility_fallback(tmp_path, monkeypatch, reason):
    page = tmp_path / ("page.bmp" if reason == "unsupported" else "page.png")
    with Image.new("RGB", (25, 21), "red") as scan:
        scan.save(page)
    if reason == "large_bytes":
        monkeypatch.setattr(owner, "_MAX_COMPRESSED", 1)
    if reason == "large_pixels":
        monkeypatch.setattr(owner, "_MAX_PIXELS", 1)
    open_image = (lambda stream: Image.open(stream)) if reason == "injected" else Image.open
    capture, image = capture_page(page, enabled=reason != "disabled", open_image=open_image)
    assert image.getpixel((0, 0)) == (255, 0, 0)
    assert capture.snapshot(image, False) is None
    image.close()


@pytest.mark.parametrize("different_page", [False, True])
def test_seed_mismatch_discards_private_pixels(tmp_path, different_page):
    page = tmp_path / "p.png"
    pixels = Image.new("RGB", (1, 1))
    seed = owner.StartupReviewSeed(page, b"original", pixels, False)
    assert seed.take(page.with_name("other.png") if different_page else page,
                     b"original" if different_page else b"changed") is None
    with pytest.raises(ValueError, match="closed"):
        pixels.getpixel((0, 0))


def test_payload_releases_unadopted_seed_but_transfer_expires_without_retaining_main(tmp_path):
    page = tmp_path / "p.png"
    image = Image.new("RGB", (1, 1))
    private = image.copy()
    seed = owner.StartupReviewSeed(page, b"x", private, False)
    payload = PageLoadPayload(image=image, startup_review_seed=seed)
    payload.release_unadopted(image)
    with pytest.raises(ValueError, match="closed"):
        private.getpixel((0, 0))
    assert image.getpixel((0, 0)) == (0, 0, 0)

    private = image.copy()
    seed = owner.StartupReviewSeed(page, b"x", private, False)
    jobs = []
    app = SimpleNamespace(after=lambda delay, cb: jobs.append((delay, cb)))
    payload = PageLoadPayload(image=image, startup_review_seed=seed)
    owner.install_startup_review_seed(app, payload, image, page)
    payload.release_unadopted(image)
    assert private.getpixel((0, 0)) == (0, 0, 0)
    assert jobs[0][0] == 30_000
    witness = ref(image)
    owner.clear_startup_review_seed(app)
    del payload, image
    gc.collect()
    assert witness() is None  # expiry callback must not retain the main image
    jobs[0][1]()
    assert not hasattr(app, "_startup_review_seed")
    with pytest.raises(ValueError, match="closed"):
        private.getpixel((0, 0))


def test_expiry_cannot_retire_a_newer_seed(tmp_path):
    page = tmp_path / "p.png"
    jobs = []
    app = SimpleNamespace(after=lambda delay, cb: jobs.append(cb))
    with Image.new("RGB", (1, 1)) as image:
        for digest in [b"old", b"new"]:
            seed = owner.StartupReviewSeed(page, digest, image.copy(), False)
            payload = PageLoadPayload(image=image, startup_review_seed=seed)
            owner.install_startup_review_seed(app, payload, image, page)
        jobs[0]()
        assert owner.current_startup_review_seed(app, page, image, Image.open, normalize_page_rgb) is seed
        jobs[1]()
        assert owner.current_startup_review_seed(app, page, image, Image.open, normalize_page_rgb) is None


@pytest.mark.parametrize("kind", ["gray", "rare_color", "color", "known_gray", "dark", "small"])
def test_seed_shares_display_proof_and_stores_only_proven_gray_plane(tmp_path, monkeypatch, kind):
    from picture_capture.ui import rgb_resize
    page = tmp_path / "page.png"
    size = (3000, 2700) if kind != "small" else (60, 50)
    with Image.new("RGB", size, (17, 17, 17)) as scan:
        if kind == "rare_color":
            scan.putpixel((1, 1), (17, 18, 19))
        if kind == "color":
            scan.putpixel((0, 0), (17, 18, 19))
        scan.save(page)
    capture, image = capture_page(page)
    proof = rgb_resize._is_exact_gray_rgb
    calls = []
    monkeypatch.setattr(rgb_resize, "_is_exact_gray_rgb", lambda im: calls.append(im) or proof(im))
    output = (size[0] // 2, size[1] // 2)
    mode = "dark" if kind == "dark" else "light"
    gray, probe = capture.display_gray_proof(image, output, Image.Resampling.LANCZOS,
                                             mode, kind == "known_gray")
    assert gray == (kind in {"gray", "known_gray", "dark"})
    assert probe == (kind == "known_gray")
    assert len(calls) == int(kind in {"gray", "rare_color", "color", "dark"})
    seed = capture.snapshot(image, gray)
    assert seed._image.mode == ("L" if gray else "RGB")
    compact = seed._image
    restored, known_gray = seed.take(page, sha256(page.read_bytes()).digest())
    assert (restored.mode, restored.size, restored.info, restored.tobytes()) == (
        image.mode, image.size, image.info, image.tobytes())
    assert known_gray == gray
    if gray:
        with pytest.raises(ValueError, match="closed"):
            compact.getpixel((0, 0))
    restored.close()
    image.close()


def test_compact_seed_expansion_failure_falls_back_and_releases_plane(tmp_path, monkeypatch):
    page = tmp_path / "page.png"
    pixels = Image.new("L", (5, 5), 17)
    seed = owner.StartupReviewSeed(page, b"x", pixels, True)
    def fail(*args, **kwargs):
        raise MemoryError
    monkeypatch.setattr(Image.Image, "convert", fail)
    assert seed.take(page, b"x") is None
    with pytest.raises(ValueError, match="closed"):
        pixels.getpixel((0, 0))


def test_private_display_plane_only_available_for_compact_seed():
    with Image.new("RGB", (3, 3), "red") as source:
        seed = owner.StartupReviewSeed(None, b"x", source.copy(), False)
        assert seed.private_display_plane() is None
        seed.close()
    seed = owner.StartupReviewSeed(None, b"x", Image.new("L", (3, 3), 17), True)
    assert seed.private_display_plane().getpixel((0, 0)) == 17
    pixels, gray = seed.take(None, b"x")
    assert gray and seed.private_display_plane() is None
    pixels.close()


def test_verified_compact_seed_can_transfer_plane_without_rgb_expansion(tmp_path, monkeypatch):
    page = tmp_path / "p.png"
    plane = Image.new("L", (30, 40), 17)
    seed = owner.StartupReviewSeed(page, b"x", plane, True)
    monkeypatch.setattr(Image.Image, "convert", lambda *args, **kwargs: pytest.fail("unexpected full-page conversion"))
    image, gray = seed.take(page, b"x", compact=True)
    assert image is plane and gray and seed.take(page, b"x", compact=True) is None
    seed.close()
    assert image.getpixel((0, 0)) == 17
    image.close()


@pytest.mark.parametrize("suffix", [".png", ".jpg"])
def test_native_gray_seed_transfers_decoded_plane_without_channel_extraction(tmp_path, monkeypatch, suffix):
    page = tmp_path / ("page" + suffix)
    with Image.new("L", (41, 53), 87) as scan:
        scan.putpixel((9, 11), 42)
        scan.save(page, dpi=(300, 300))
    with page.open("rb") as source:
        expected = ((str(page), *source_file_stamp(source)),)
        capture = owner.StartupScanCapture(page, expected, Image.open, normalize_page_rgb, enabled=True)
        with capture.open(source) as opened:
            image = capture.normalize(opened, normalize_owned=normalize_owned_decoder_rgb,
                                      normalize_rgb=normalize_page_rgb)
        plane = capture._decoded_gray
        assert plane is not None and plane.mode == "L"
        assert plane.info == image.info
        with plane.convert("RGB") as rgb:
            assert rgb.tobytes() == image.tobytes()
        monkeypatch.setattr(Image.Image, "getchannel",
                            lambda *a: pytest.fail("redundant full-page channel extraction"))
        seed = capture.snapshot(image, True)
        assert seed.private_display_plane() is plane
        capture.close()
        image.putpixel((0, 0), (255, 0, 0))
        pixels, gray = seed.take(page, sha256(page.read_bytes()).digest(), compact=True)
        assert gray and pixels is plane and pixels.getpixel((0, 0)) != 255
        pixels.close()
        image.close()


@pytest.mark.parametrize("kind", ["rotated", "transparent", "alternate", "closed"])
def test_native_gray_plane_fallback_and_cleanup(tmp_path, kind):
    page = tmp_path / "page.png"
    with Image.new("L", (13, 19), 17) as scan:
        options = {}
        if kind == "rotated":
            exif = scan.getexif()
            exif[274] = 6
            options["exif"] = exif
        if kind == "transparent":
            options["transparency"] = 17
        scan.save(page, **options)
    with page.open("rb") as source:
        expected = ((str(page), *source_file_stamp(source)),)
        capture = owner.StartupScanCapture(page, expected, Image.open, normalize_page_rgb, enabled=True)
        with capture.open(source) as opened:
            normalize = normalize_owned_decoder_rgb
            if kind == "alternate":
                normalize = lambda *args: normalize_owned_decoder_rgb(*args)
            image = capture.normalize(opened, normalize_owned=normalize, normalize_rgb=normalize_page_rgb)
        plane = capture._decoded_gray
        if kind == "closed":
            assert plane is not None
            capture.close()
            with pytest.raises(ValueError, match="closed"):
                plane.getpixel((0, 0))
        else:
            assert plane is None
        with Image.open(page) as source_image:
            expected_image = normalize_page_rgb(source_image)
        assert (image.size, image.info, image.tobytes()) == (
            expected_image.size, expected_image.info, expected_image.tobytes())
        expected_image.close()
        seed = capture.snapshot(image, True)
        assert seed is not None
        seed.close()
        capture.close()
        image.close()


def test_native_gray_plane_released_when_normalization_fails(monkeypatch, tmp_path):
    page = tmp_path / "page.png"
    with Image.new("L", (20, 20), 87) as scan:
        scan.save(page)
    saved = []
    native_transfer = owner.transfer_owned_gray_decoder_plane
    def transfer(opened):
        plane = native_transfer(opened)
        saved.append(plane)
        return plane
    def fail(opened, normalize):
        opened.close()
        raise OSError("injected normalize failure")
    monkeypatch.setattr(owner, "transfer_owned_gray_decoder_plane", transfer)
    monkeypatch.setattr(owner, "normalize_owned_decoder_rgb", fail)
    with page.open("rb") as source:
        expected = ((str(page), *source_file_stamp(source)),)
        capture = owner.StartupScanCapture(page, expected, Image.open, normalize_page_rgb, enabled=True)
        with capture.open(source) as opened:
            with pytest.raises(OSError, match="injected normalize failure"):
                capture.normalize(opened, normalize_owned=fail, normalize_rgb=normalize_page_rgb)
        assert len(saved) == 1 and saved[0] is not None
        with pytest.raises(ValueError, match="closed"):
            saved[0].getpixel((0, 0))
        assert capture._decoded_gray is None and capture._normalized_image is None
        capture.close()



@pytest.mark.parametrize("navigation", [False, True])
@pytest.mark.parametrize("mode,expected", [("L", True), ("P", True), ("RGB", False), ("P-color", False)])
def test_gray_budget_above_rgb_limit(tmp_path, monkeypatch, mode, expected, navigation):
    from picture_capture.preprocess.page_pixels import decoder_has_normalized_gray_pixels
    monkeypatch.setattr(owner, "_MAX_PIXELS", 20)
    monkeypatch.setattr(owner, "_MAX_GRAY_PIXELS", 1000)
    page = tmp_path / "p.png"
    with Image.new("P" if mode == "P-color" else mode, (10, 15), 0) as scan:
        if mode.startswith("P"):
            scan.putpalette([255, 255, 255, 17, 29, 31] if mode == "P-color"
                            else [255, 255, 255, 0, 0, 0])
            scan.putpixel((0, 0), 1)
            scan.save(page, transparency=0)
        else:
            scan.save(page)
    with page.open("rb") as source:
        stamp = ((str(page), *source_file_stamp(source)),)
        capture = owner.StartupScanCapture(page, stamp, Image.open, normalize_page_rgb,
            enabled=True, navigation_gray_only=navigation)
        with capture.open(source) as opened:
            image = capture.normalize(opened, normalize_owned=normalize_owned_decoder_rgb,
                                      normalize_rgb=normalize_page_rgb)
            grayscale = decoder_has_normalized_gray_pixels(opened, normalize_page_rgb)
        with image:
            seed = capture.snapshot(image, grayscale)
            assert bool(seed) == expected
            if seed is not None:
                assert seed.private_display_plane().mode == "L"
                pixels, gray = seed.take(page, sha256(page.read_bytes()).digest(), compact=True)
                with pixels, pixels.convert("RGB") as restored:
                    assert gray and restored.tobytes() == image.tobytes()
        capture.close()



def test_extended_gray_budget_still_rejects_over_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(owner, "_MAX_PIXELS", 20)
    monkeypatch.setattr(owner, "_MAX_GRAY_PIXELS", 100)
    path = tmp_path / "too-large.png"
    with Image.new("L", (11, 13), 73) as scan:
        scan.save(path)
    capture, image = capture_page(path)
    with image:
        assert capture.digest is None
        assert capture.snapshot(image, True) is None
    capture.close()
