"""Never discard visible pixels on the strength of an untrusted width sidecar."""
import json

import pytest
from PIL import Image

from picture_capture.crop import export_output as output


def page(root, *, tail=(255, 255, 255, 255)):
    folder = root / 'QT' / 'PWW'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'a_WW_001.png'
    image = Image.new('RGBA', (12, 4), tail)
    image.paste((0, 0, 0, 255), (0, 0, 5, 4))
    image.save(path)
    image.close()
    return path


def manifest(path, width, *, owner='a'):
    (path.parent / f'{owner}.PWWWidths.json').write_text(
        json.dumps({path.name: width}), encoding='utf-8')


def run(root, mode='fixed'):
    return output.normalize_project_crop_widths(root, {
        'entry_width_mode': mode, 'entry_fixed_width': 6,
        'entry_transparent_background': True,
    }, max_workers=2)


@pytest.mark.parametrize('width', [True, 5.9, '5', 0, -2])
def test_invalid_natural_width_is_ignored(tmp_path, width):
    path = page(tmp_path)
    manifest(path, width)
    assert run(tmp_path)['oversize'] == 1
    with Image.open(path) as image:
        assert image.width == 12


def test_foreign_manifest_cannot_shrink_another_page(tmp_path):
    path = page(tmp_path)
    manifest(path, 5, owner='other')
    assert run(tmp_path)['oversize'] == 1
    with Image.open(path) as image:
        assert image.width == 12


def test_duplicate_json_key_is_not_trusted(tmp_path):
    path = page(tmp_path)
    (path.parent / 'a.PWWWidths.json').write_text(
        '{"a_WW_001.png": 12, "a_WW_001.png": 5}', encoding='utf-8')
    assert run(tmp_path)['oversize'] == 1
    with Image.open(path) as image:
        assert image.width == 12


@pytest.mark.parametrize('tail', [(3, 4, 5, 255), (254, 255, 255, 1)])
def test_visible_tail_overrides_stale_width_in_fixed_and_auto_mode(tmp_path, tail):
    path = page(tmp_path, tail=tail)
    manifest(path, 5)
    assert run(tmp_path)['oversize'] == 1
    with Image.open(path) as image:
        assert image.width == 12 and image.getpixel((11, 0)) == tail
    assert run(tmp_path, 'auto')['target_width'] == 12


@pytest.mark.parametrize('tail', [(255, 255, 255, 255), (1, 2, 3, 0)])
def test_verified_white_or_transparent_padding_can_shrink(tmp_path, tail):
    path = page(tmp_path, tail=tail)
    manifest(path, 5)
    assert run(tmp_path)['oversize'] == 0
    with Image.open(path) as image:
        assert image.width == 6 and image.getpixel((4, 0)) == (0, 0, 0, 255)


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "L", "LA", "P", "RGB-key", "P-key"])
@pytest.mark.parametrize("transparent", [False, True])
def test_background_fast_path_preserves_original_pixel_contract(mode, transparent):
    from random import Random

    rng = Random(781)
    source = Image.new("RGBA", (41, 31))
    source.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256), rng.randrange(256))
                    for _ in range(source.width * source.height)])
    source.putpixel((0, 0), (255, 255, 255, 255))
    source.putpixel((1, 0), (254, 255, 255, 255))
    source.putpixel((2, 0), (10, 20, 30, 0))
    crop = source.convert(mode.split("-")[0])
    if mode == "RGB-key":
        crop.info["transparency"] = (254, 255, 255)
    elif mode == "P-key":
        crop.info["transparency"] = crop.getpixel((0, 0))
    source.close()
    reference = crop.convert("RGBA")
    if transparent:
        expected = [(r, g, b, 0 if (r, g, b) == (255, 255, 255) else a)
                    for r, g, b, a in reference.get_flattened_data()]
        expected_mode = "RGBA"
    else:
        white = Image.new("RGBA", reference.size, "white")
        white.alpha_composite(reference)
        rgb = white.convert("RGB")
        expected = list(rgb.get_flattened_data())
        rgb.close()
        white.close()
        expected_mode = "RGB"
    reference.close()
    before = crop.tobytes()
    result = output.prepare_crop_background(crop, transparent=transparent)
    try:
        assert result.mode == expected_mode
        assert list(result.get_flattened_data()) == expected
        assert crop.tobytes() == before
        assert result is not crop
        result.putpixel((0, 0), (1, 2, 3, 4) if transparent else (1, 2, 3))
        assert crop.tobytes() == before
    finally:
        result.close()
        crop.close()


@pytest.mark.parametrize("transparent", [False, True])
def test_matching_width_and_mode_is_header_only(tmp_path, monkeypatch, transparent):
    path = page(tmp_path)
    if not transparent:
        with Image.open(path) as source:
            rgb = source.convert("RGB")
        try:
            rgb.save(path)
        finally:
            rgb.close()
    manifest(path, 5)
    before = path.read_bytes()
    opens = []
    original = Image.open

    def counted(*args, **kwargs):
        opens.append(args[0])
        return original(*args, **kwargs)

    def forbidden(*args, **kwargs):
        raise AssertionError("No pixel validation needed for a fixed-width no-op")

    monkeypatch.setattr(Image, "open", counted)
    monkeypatch.setattr(output, "_verified_natural_width", forbidden)
    stats = output.normalize_project_crop_widths(tmp_path, {
        "entry_width_mode": "fixed", "entry_fixed_width": 12,
        "entry_transparent_background": transparent,
    })
    assert stats == {"target_width": 12, "entries_padded": 0,
                     "illustrations_padded": 0, "oversize": 0}
    assert opens == [path]
    assert path.read_bytes() == before


@pytest.mark.parametrize("tail", [(255, 255, 255), (254, 255, 255)])
def test_opaque_rgb_tail_extrema_preserve_width_policy(tail):
    image = Image.new("RGB", (12, 4), tail)
    try:
        image.paste("black", (0, 0, 5, 4))
        assert output._verified_natural_width(image, 5) == (5 if tail == (255, 255, 255) else 12)
    finally:
        image.close()

def test_opaque_composite_all_channel_alpha_pairs_and_metadata():
    # Each possible color value is combined with every possible alpha.
    # Different RGB channels exercise rounding independently.
    pixels = [(v, 255 - v, (v + 73) % 256, a)
              for a in range(256) for v in range(256)]
    with Image.new("RGBA", (256, 256)) as crop:
        crop.putdata(pixels)
        crop.info["custom"] = "source-only"
        before = crop.tobytes()
        with Image.new("RGBA", crop.size, "white") as white:
            white.alpha_composite(crop)
            with white.convert("RGB") as expected:
                with output.prepare_crop_background(crop, transparent=False) as actual:
                    assert actual.mode == expected.mode
                    assert actual.tobytes() == expected.tobytes()
                    assert actual.info == expected.info
        assert crop.tobytes() == before
        assert crop.info == {"custom": "source-only"}


@pytest.mark.parametrize("mode", ["RGBA", "RGB", "LA", "L", "P", "1", "RGB-key", "P-key"])
@pytest.mark.parametrize("kind", ["random", "white", "invisible", "mixed-safe", "mixed-unsafe", "opaque-nonwhite"])
def test_tail_alpha_shortcuts_match_independent_pixel_predicate(mode, kind):
    from random import Random

    rng = Random(541)
    with Image.new("RGBA", (20, 12)) as rgba:
        rgba.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256), rng.randrange(256))
                      for _ in range(240)])
        for x in range(5, 20):
            for y in range(12):
                if kind == "white":
                    rgba.putpixel((x, y), (255, 255, 255, 128))
                elif kind == "invisible":
                    rgba.putpixel((x, y), (10, 20, 30, 0))
                elif kind.startswith("mixed"):
                    rgba.putpixel((x, y), (10, 20, 30, 0) if y % 2 == 0 else (255, 255, 255, 128))
                elif kind == "opaque-nonwhite":
                    rgba.putpixel((x, y), (254, 255, 255, 255))
        if kind == "mixed-unsafe":
            rgba.putpixel((19, 11), (254, 255, 255, 1))
        with rgba.convert(mode.split("-")[0]) as source:
            if mode == "RGB-key":
                source.info["transparency"] = (255, 255, 255)
            elif mode == "P-key":
                source.info["transparency"] = 0
            before, info = source.tobytes(), source.info.copy()
            for width in (1, 5, 12, 20):
                with source.convert("RGBA") as converted:
                    with converted.crop((width, 0, 20, 12)) as tail:
                        safe = all(a == 0 or (r, g, b) == (255, 255, 255)
                                   for r, g, b, a in tail.get_flattened_data())
                assert output._verified_natural_width(source, width) == (width if safe else 20)
            assert source.tobytes() == before
            assert source.info == info


@pytest.mark.parametrize("declared,target", [(None, 16), (5, 16), (5, 8)])
def test_opaque_rgb_canvas_bypasses_background_copy(tmp_path, monkeypatch, declared, target):
    path = page(tmp_path)
    with Image.open(path) as source, source.convert("RGB") as rgb:
        rgb.save(path)
    if declared is not None:
        manifest(path, declared)
    with Image.open(path) as source:
        expected = Image.new("RGB", (target, source.height), "white")
        with source.crop((0, 0, declared or source.width, source.height)) as crop:
            expected.paste(crop, (0, 0))
    def forbidden(*args, **kwargs):
        pytest.fail("opaque RGB should not allocate an intermediate background copy")
    monkeypatch.setattr(output, "prepare_crop_background", forbidden)
    try:
        stats = output.normalize_project_crop_widths(tmp_path, {
            "entry_width_mode": "fixed", "entry_fixed_width": target,
        })
        assert stats["entries_padded"] == 1
        with Image.open(path) as actual:
            assert actual.mode == expected.mode and actual.size == expected.size
            assert actual.tobytes() == expected.tobytes()
            assert actual.info == expected.info
    finally:
        expected.close()


@pytest.mark.parametrize("target", [12, 16])
def test_rgb_transparency_key_is_composited_even_when_width_matches(tmp_path, target):
    path = page(tmp_path)
    with Image.new("RGB", (12, 4), (255, 0, 0)) as source:
        source.putpixel((0, 0), (0, 0, 0))
        source.save(path, transparency=(255, 0, 0))
    stats = output.normalize_project_crop_widths(tmp_path, {
        "entry_width_mode": "fixed", "entry_fixed_width": target,
        "entry_transparent_background": False,
    })
    assert stats["entries_padded"] == 1
    with Image.open(path) as result:
        assert result.mode == "RGB" and result.width == target
        assert "transparency" not in result.info
        assert result.getpixel((0, 0)) == (0, 0, 0)
        assert result.getpixel((1, 0)) == (255, 255, 255)


def test_pre_cancelled_width_normalization_does_not_read_manifests(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("pre-cancelled task must not scan output manifests")

    monkeypatch.setattr(output, "_natural_entry_widths", forbidden)
    with pytest.raises(InterruptedError):
        output.normalize_project_crop_widths(tmp_path, {
            "entry_width_mode": "auto",
        }, cancelled=lambda: True)


def test_width_normalization_checks_cancel_after_manifest_scan(tmp_path, monkeypatch):
    cancelled = []
    def manifest_scan(*args):
        cancelled.append(True)
        return {}

    def forbidden(*args, **kwargs):
        pytest.fail("cancelled task must not dispatch PNG operations")

    monkeypatch.setattr(output, "_natural_entry_widths", manifest_scan)
    monkeypatch.setattr(output, "_run_png_jobs", forbidden)
    with pytest.raises(InterruptedError):
        output.normalize_project_crop_widths(tmp_path, {
            "entry_width_mode": "auto",
        }, cancelled=lambda: bool(cancelled))


@pytest.mark.parametrize("transparent", [False, True])
def test_png_decoder_pixels_released_before_encoding(tmp_path, monkeypatch, transparent):
    path = page(tmp_path)
    real_open, real_save = Image.open, Image.Image.save
    decoders = []
    encodes = []

    def open_image(*args, **kwargs):
        image = real_open(*args, **kwargs)
        decoders.append(image)
        return image

    def save_image(image, *args, **kwargs):
        assert len(decoders) == 1
        with pytest.raises(ValueError):
            decoders[0].getpixel((0, 0))
        encodes.append(image.size)
        return real_save(image, *args, **kwargs)

    monkeypatch.setattr(Image, "open", open_image)
    monkeypatch.setattr(Image.Image, "save", save_image)
    assert output._pad_png(path, 16, transparent=transparent) == (True, 16)
    assert encodes == [(16, 4)]


def test_transparent_background_failure_releases_private_rgba(tmp_path, monkeypatch):
    with Image.new("RGB", (12, 4), "white") as crop:
        rgba = crop.convert("RGBA")
        monkeypatch.setattr(crop, "convert", lambda *args: rgba)
        def fail(*args):
            raise RuntimeError("mask failure")
        monkeypatch.setattr(output.ImageChops, "darker", fail)
        with pytest.raises(RuntimeError, match="mask failure"):
            output.prepare_crop_background(crop, transparent=True)
        with pytest.raises(ValueError):
            rgba.getpixel((0, 0))
        assert crop.getpixel((0, 0)) == (255, 255, 255)


@pytest.mark.parametrize("tail", ["white", (254, 255, 255), (10, 20, 30)])
def test_opaque_expansion_does_not_reverify_or_copy_padding(tmp_path, monkeypatch, tail):
    path = page(tmp_path)
    with Image.new("RGB", (12, 4), tail) as original:
        original.paste("black", (0, 0, 5, 4))
        original.save(path)
        with Image.new("RGB", (16, 4), "white") as expected:
            expected.paste(original, (0, 0))
            expected_bytes = expected.tobytes()
    manifest(path, 5)

    def forbidden(*args, **kwargs):
        pytest.fail("expansion cannot discard visible pixels; no proof needed")

    monkeypatch.setattr(output, "_verified_natural_width", forbidden)
    stats = output.normalize_project_crop_widths(tmp_path, {
        "entry_width_mode": "fixed", "entry_fixed_width": 16,
    })
    assert stats["entries_padded"] == 1
    with Image.open(path) as result:
        assert result.size == (16, 4) and result.tobytes() == expected_bytes


def test_transparent_expansion_still_verifies_hidden_rgb(tmp_path):
    path = page(tmp_path, tail=(10, 20, 30, 0))
    manifest(path, 5)
    assert output._pad_png(path, 16, transparent=True, original_width=5) == (True, 16)
    with Image.open(path) as result:
        assert result.getpixel((11, 0)) == (0, 0, 0, 0)
        assert result.getpixel((4, 0)) == (0, 0, 0, 255)
