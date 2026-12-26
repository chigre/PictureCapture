"""Exact grayscale display shortcuts preserve color and pixel ownership."""
from contextlib import closing
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from picture_capture.ui import appearance
from picture_capture.ui import main_display_cache as display
from picture_capture.ui import overlay_layout_helpers as overlay
from picture_capture.ui import page_load_payload as payload


@pytest.mark.parametrize("kind", ["gray", "rare_color", "sampled_color", "transparent_rgb", "RGBA", "L"])
def test_dark_theme_matches_original_for_gray_and_fallbacks(monkeypatch, kind):
    levels = np.tile(np.arange(256, dtype=np.uint8), (32, 1))
    with closing(Image.fromarray(levels).convert("RGB")) as rgb:
        rgb.info["dpi"] = (300, 300)
        if kind == "rare_color":
            rgb.putpixel((1, 1), (21, 22, 23))
        elif kind == "sampled_color":
            rgb.putpixel((0, 0), (21, 22, 23))
        elif kind == "transparent_rgb":
            rgb.info["transparency"] = (20, 20, 20)
        with closing(rgb.convert(kind) if kind in {"RGBA", "L"} else rgb.copy()) as source:
            before = source.tobytes()
            monkeypatch.setattr(appearance, "_DARK_GRAY_PROBE_MIN_PIXELS", float("inf"))
            with closing(appearance.themed_display_image(source, "dark")) as expected:
                monkeypatch.setattr(appearance, "_DARK_GRAY_PROBE_MIN_PIXELS", 1)
                native = appearance._dark_grayscale_display_image
                seen = []

                def observe(gray):
                    seen.append(gray)
                    return native(gray)

                monkeypatch.setattr(appearance, "_dark_grayscale_display_image", observe)
                with closing(appearance.themed_display_image(source, "dark")) as actual:
                    assert (actual.mode, actual.size, actual.info, actual.tobytes()) == (
                        expected.mode, expected.size, expected.info, expected.tobytes())
                assert len(seen) == (1 if kind == "gray" else 0)
                for gray in seen:
                    with pytest.raises(ValueError, match="closed"):
                        gray.getpixel((0, 0))
                assert source.tobytes() == before
                assert appearance.themed_display_image(source, "light") is source


@pytest.mark.parametrize("size", [(1, 1), (67, 51), (160, 120), (240, 180), (80, 240)])
def test_known_gray_page_dark_display_matches_original(monkeypatch, size):
    data = np.random.default_rng(541).integers(0, 256, (120, 160), dtype=np.uint8)
    with closing(Image.fromarray(data).convert("RGB")) as source:
        source.info["dpi"] = (300, 300)
        with closing(source.resize(size, Image.Resampling.LANCZOS)) as rgb:
            with closing(appearance.themed_display_image(rgb, "dark")) as expected:
                native = appearance._dark_grayscale_display_image
                seen = []

                def observe(gray):
                    seen.append(gray)
                    return native(gray)

                monkeypatch.setattr(appearance, "_dark_grayscale_display_image", observe)
                with closing(payload.prepare_page_display(
                    source, size, "dark", theme=appearance.themed_display_image,
                    resampling=Image.Resampling.LANCZOS, grayscale=True,
                )) as actual:
                    assert (actual.mode, actual.size, actual.info, actual.tobytes()) == (
                        expected.mode, expected.size, expected.info, expected.tobytes())
                assert len(seen) == int(size[0] <= source.width and size[1] <= source.height)
                for gray in seen:
                    with pytest.raises(ValueError, match="closed"):
                        gray.getpixel((0, 0))
        assert source.getpixel((0, 0)) == (int(data[0, 0]),) * 3


@pytest.mark.parametrize("size", [(80, 60), (160, 120)])
def test_known_gray_dark_theme_failure_closes_private_plane(monkeypatch, size):
    seen = []

    def fail(gray):
        seen.append(gray)
        raise RuntimeError("injected theme failure")

    monkeypatch.setattr(appearance, "_dark_grayscale_display_image", fail)
    with closing(Image.new("RGB", (160, 120), "white")) as source:
        with pytest.raises(RuntimeError, match="injected theme failure"):
            payload.prepare_page_display(
                source, size, "dark", theme=appearance.themed_display_image,
                resampling=Image.Resampling.LANCZOS, grayscale=True,
            )
        assert len(seen) == 1
        with pytest.raises(ValueError, match="closed"):
            seen[0].getpixel((0, 0))
        assert source.getpixel((0, 0)) == (255, 255, 255)


def test_injected_theme_keeps_rgb_input(monkeypatch):
    seen = []
    monkeypatch.setattr(appearance, "_dark_grayscale_display_image",
                        lambda *_: pytest.fail("must preserve the explicit theme seam"))

    def theme(image, mode):
        seen.append((image.mode, mode))
        return image

    with closing(Image.new("RGB", (160, 120), "white")) as source:
        with closing(payload.prepare_page_display(
            source, (80, 60), "dark", theme=theme,
            resampling=Image.Resampling.LANCZOS, grayscale=True,
        )) as actual:
            assert actual.mode == "RGB" and actual.size == (80, 60)
        assert seen == [("RGB", "dark")]


@pytest.mark.parametrize("kind", ["gray", "rare_color", "sampled_color"])
def test_large_main_zoom_uses_exact_proof_and_cache(monkeypatch, kind):
    pixels = np.tile(np.arange(3000, dtype=np.uint16).astype(np.uint8), (2700, 1))
    size = (1200, 1080)
    with closing(Image.fromarray(pixels).convert("RGB")) as source:
        if kind == "rare_color":
            source.putpixel((1, 1), (21, 22, 23))
        elif kind == "sampled_color":
            source.putpixel((0, 0), (21, 22, 23))
        before = source.getpixel((1, 1))
        with closing(source.resize(size, Image.Resampling.LANCZOS)) as expected:
            native = Image.Image.resize
            inputs = []

            def resize(image, *args, **kwargs):
                inputs.append(image)
                return native(image, *args, **kwargs)

            monkeypatch.setattr(Image.Image, "resize", resize)
            app = SimpleNamespace(
                image=source, photo=None, _display_photo_cache_key=None,
                binary_preview_var=SimpleNamespace(get=lambda: False), appearance_mode="light",
            )
            deps = dict(
                Image=Image, ImageTk=SimpleNamespace(PhotoImage=lambda image: image.copy()),
                binary_preview_image=overlay.binary_preview_image,
                themed_display_image=appearance.themed_display_image,
            )
            with closing(display._get_cached_display_photo(app, size, deps=deps)) as photo:
                assert photo.tobytes() == expected.tobytes()
                assert display._get_cached_display_photo(app, size, deps=deps) is photo
                assert len(inputs) == 1
                assert inputs[0].mode == ("L" if kind == "gray" else "RGB")
                if kind == "gray":
                    with pytest.raises(ValueError, match="closed"):
                        inputs[0].getpixel((0, 0))
            assert source.getpixel((1, 1)) == before


@pytest.mark.parametrize("kind", ["small", "transparent", "native_size", "upscale"])
def test_main_zoom_preserves_unoptimized_paths(monkeypatch, kind):
    with closing(Image.new("RGB", (160, 120), "white")) as source:
        if kind == "transparent":
            source.info["transparency"] = (20, 20, 20)
        size = {"small": (80, 60), "transparent": (80, 60),
                "native_size": source.size, "upscale": (240, 180)}[kind]
        native = Image.Image.resize
        calls = []

        def resize(image, *args, **kwargs):
            calls.append(image)
            return native(image, *args, **kwargs)

        monkeypatch.setattr(Image.Image, "resize", resize)
        app = SimpleNamespace(
            image=source, photo=None, _display_photo_cache_key=None,
            binary_preview_var=SimpleNamespace(get=lambda: False), appearance_mode="light",
        )
        deps = dict(
            Image=Image, ImageTk=SimpleNamespace(PhotoImage=lambda image: image.copy()),
            binary_preview_image=overlay.binary_preview_image,
            themed_display_image=appearance.themed_display_image,
        )
        with closing(display._get_cached_display_photo(app, size, deps=deps)) as result:
            assert result.size == size
            assert calls == ([] if kind == "native_size" else [source])
        assert source.getpixel((0, 0)) == (255, 255, 255)


@pytest.mark.parametrize("rare_color", [False, True])
def test_shared_gray_proof_preserves_resize_and_avoids_second_histogram(monkeypatch, rare_color):
    from picture_capture.ui import rgb_resize
    from picture_capture.ui.startup_review_seed import StartupScanCapture
    with closing(Image.new("RGB", (3000, 2700), (17, 17, 17))) as source:
        if rare_color:
            source.putpixel((1, 1), (1, 2, 3))
        capture = StartupScanCapture(None, None, Image.open, None, enabled=False)
        capture.digest = b"source"
        output = (1200, 1080)
        proof = rgb_resize._is_exact_gray_rgb
        calls = []
        monkeypatch.setattr(rgb_resize, "_is_exact_gray_rgb", lambda image: calls.append(image) or proof(image))
        gray, probe = capture.display_gray_proof(source, output, Image.Resampling.LANCZOS, "light", False)
        with closing(payload.prepare_page_display(source, output, "light", theme=appearance.themed_display_image,
                     resampling=Image.Resampling.LANCZOS, grayscale=gray, probe_gray_rgb=probe)) as actual:
            with closing(source.resize(output, Image.Resampling.LANCZOS)) as expected:
                assert actual.tobytes() == expected.tobytes()
        assert len(calls) == 1


@pytest.mark.parametrize("appearance_mode", ["light", "dark"])
@pytest.mark.parametrize("size", [(80, 60), (160, 120), (240, 180)])
def test_startup_display_borrows_proven_plane_without_extraction_or_closure(monkeypatch, appearance_mode, size):
    from picture_capture.ui.startup_review_seed import StartupScanCapture
    levels = np.random.default_rng(542).integers(0, 256, (120, 160), dtype=np.uint8)
    with closing(Image.fromarray(levels).convert("RGB")) as source:
        source.info["dpi"] = (300, 300)
        with closing(payload.prepare_page_display(
            source, size, appearance_mode, theme=appearance.themed_display_image,
            resampling=Image.Resampling.LANCZOS, grayscale=True,
        )) as expected:
            capture = StartupScanCapture(None, None, Image.open, None, enabled=False)
            capture.digest = b"source"
            native = Image.Image.getchannel
            calls = []
            def observe(image, channel):
                if image is source:
                    calls.append(channel)
                return native(image, channel)
            monkeypatch.setattr(Image.Image, "getchannel", observe)
            seed = capture.snapshot(source, True)
            plane = seed.private_display_plane()
            try:
                with closing(payload.prepare_page_display(
                    source, size, appearance_mode, theme=appearance.themed_display_image,
                    resampling=Image.Resampling.LANCZOS, grayscale=True, gray_plane=plane,
                )) as actual:
                    assert (actual.mode, actual.size, actual.info, actual.tobytes()) == (
                        expected.mode, expected.size, expected.info, expected.tobytes())
                assert calls == ["R"]
                assert plane.getpixel((0, 0)) == source.getpixel((0, 0))[0]
            finally:
                seed.close()
            with pytest.raises(ValueError, match="closed"):
                plane.getpixel((0, 0))


def test_borrowed_plane_survives_display_failure_until_seed_owner_releases(monkeypatch):
    with closing(Image.new("RGB", (160, 120), "white")) as source:
        with closing(source.getchannel("R")) as plane:
            def fail(*args):
                raise RuntimeError("theme failure")
            monkeypatch.setattr(appearance, "_dark_grayscale_display_image", fail)
            with pytest.raises(RuntimeError, match="theme failure"):
                payload.prepare_page_display(
                    source, (80, 60), "dark", theme=appearance.themed_display_image,
                    resampling=Image.Resampling.LANCZOS, grayscale=True, gray_plane=plane,
                )
            assert plane.getpixel((0, 0)) == 255


@pytest.mark.parametrize("appearance_mode", ["light", "dark"])
@pytest.mark.parametrize("colored", [False, True])
def test_large_worker_display_proves_gray_once_and_preserves_exact_output(monkeypatch, appearance_mode, colored):
    from picture_capture.ui import rgb_resize
    pixels = np.tile(np.arange(3000, dtype=np.uint16).astype(np.uint8), (2700, 1))
    size = (1200, 1080)
    with closing(Image.fromarray(pixels).convert("RGB")) as source:
        source.info["dpi"] = (300, 300)
        if colored:
            source.putpixel((1, 1), (21, 22, 23))
        with closing(source.resize(size, Image.Resampling.LANCZOS)) as scaled:
            with closing(appearance.themed_display_image(scaled, appearance_mode)) as expected:
                native = Image.Image.resize
                seen = []
                proofs = []
                proof = rgb_resize._is_exact_gray_rgb
                def observe(image, *args, **kwargs):
                    seen.append(image.mode)
                    return native(image, *args, **kwargs)
                monkeypatch.setattr(Image.Image, "resize", observe)
                monkeypatch.setattr(rgb_resize, "_is_exact_gray_rgb", lambda image: proofs.append(image) or proof(image))
                with closing(payload.prepare_page_display(
                    source, size, appearance_mode, theme=appearance.themed_display_image,
                    resampling=Image.Resampling.LANCZOS, probe_gray_rgb=True,
                )) as actual:
                    assert (actual.mode, actual.size, actual.info, actual.tobytes()) == (
                        expected.mode, expected.size, expected.info, expected.tobytes())
                assert seen == (["RGB"] if colored else ["L"])
                assert proofs == [source]
        assert source.getpixel((1, 1)) == ((21, 22, 23) if colored else (1, 1, 1))


def test_transparency_metadata_disables_optional_rgb_gray_proof(monkeypatch):
    from picture_capture.ui import rgb_resize
    with closing(Image.new("RGB", (3000, 2700), "white")) as source:
        source.info["transparency"] = (255, 255, 255)
        monkeypatch.setattr(rgb_resize, "_is_exact_gray_rgb", lambda *_: pytest.fail("transparent image is ineligible"))
        assert not rgb_resize.prove_gray_downsample(
            source, (1200, 1080), Image.Resampling.LANCZOS, probe_min_pixels=8_000_000,
        )


@pytest.mark.parametrize("colored", [False, True])
@pytest.mark.parametrize("failure", [False, True])
def test_native_dark_zoom_reuses_worker_display_policy(monkeypatch, colored, failure):
    from picture_capture.ui import rgb_resize
    pixels = np.tile(np.arange(3000, dtype=np.uint16).astype(np.uint8), (2700, 1))
    size = (1200, 1080)
    with closing(Image.fromarray(pixels).convert("RGB")) as source:
        if colored:
            source.putpixel((1, 1), (21, 22, 23))
        with closing(source.resize(size, Image.Resampling.LANCZOS)) as scaled:
            with closing(appearance.themed_display_image(scaled, "dark")) as expected:
                proofs, seen = [], []
                native_proof = rgb_resize._is_exact_gray_rgb
                monkeypatch.setattr(rgb_resize, "_is_exact_gray_rgb",
                                    lambda image: proofs.append(image) or native_proof(image))
                def photo(image):
                    seen.append(image)
                    assert (image.mode, image.size, image.info, image.tobytes()) == (
                        expected.mode, expected.size, expected.info, expected.tobytes())
                    if failure:
                        raise RuntimeError("injected PhotoImage failure")
                    return object()
                app = SimpleNamespace(image=source, photo=None, _display_photo_cache_key=None,
                    binary_preview_var=SimpleNamespace(get=lambda: False), appearance_mode="dark")
                deps = dict(Image=Image, ImageTk=SimpleNamespace(PhotoImage=photo),
                            binary_preview_image=overlay.binary_preview_image,
                            themed_display_image=appearance.themed_display_image)
                if failure:
                    with pytest.raises(RuntimeError, match="injected PhotoImage"):
                        display._get_cached_display_photo(app, size, deps=deps)
                    assert app._display_photo_cache_key is None and app.photo is None
                else:
                    first = display._get_cached_display_photo(app, size, deps=deps)
                    assert display._get_cached_display_photo(app, size, deps=deps) is first
                assert proofs == [source] and len(seen) == 1
                with pytest.raises(ValueError, match="closed"):
                    seen[0].getpixel((0, 0))
        assert source.getpixel((1, 1)) == ((21, 22, 23) if colored else (1, 1, 1))
