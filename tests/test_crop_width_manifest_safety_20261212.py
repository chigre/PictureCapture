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
