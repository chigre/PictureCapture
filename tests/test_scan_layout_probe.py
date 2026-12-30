import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

spec = importlib.util.spec_from_file_location(
    'scan_layout_probe', Path(__file__).resolve().parents[1] / 'scripts' / 'scan_layout_probe.py'
)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
audit, otsu, probe, runs = module.audit, module.otsu, module.probe, module.runs


def two_lanes():
    image = np.full((300, 300), 255, dtype=np.uint8)
    for y in range(35, 270, 12):
        image[y:y+5, 25:130] = 0
        image[y:y+5, 170:275] = 0
    return image


def test_runs_and_otsu():
    assert runs(np.array([True, True, False, True])) == [(0, 2), (3, 4)]
    assert otsu(np.array([[0, 255]], dtype=np.uint8)) == 0


def test_two_lane_gutter():
    result = probe(two_lanes())
    assert result['status'] == 'observed'
    assert result['gutter_stable']
    assert result['gutter_candidates'] == [.5]
    assert result['row_band_counts'] == [20, 20]


@pytest.mark.parametrize('value', [0, 255, 120])
def test_blank_abstains(value):
    assert probe(np.full((80, 80), value, dtype=np.uint8))['status'].startswith('abstain')


def test_small_rejected():
    with pytest.raises(ValueError):
        probe(np.zeros((2, 2), dtype=np.uint8))


def test_audit_preserves_sources_and_counts_duplicates(tmp_path):
    root = tmp_path / 'input'
    group = root / 'dict'
    group.mkdir(parents=True)
    p = group / 'page.png'
    Image.fromarray(two_lanes()).save(p)
    raw = p.read_bytes()
    (group / 'copy.png').write_bytes(raw)
    (group / 'broken.png').write_bytes(b'not image')
    sidecar = group / 'page.pdic'
    sidecar.write_bytes(b'keep unchanged')
    report = audit(root, tmp_path / 'report')
    assert report['pages'] == 3 and report['statuses'] == {'error': 1, 'observed': 2}
    assert len(report['duplicate_images']) == 1
    assert p.read_bytes() == raw and sidecar.read_bytes() == b'keep unchanged'
    assert report['no_ocr'] and report['independent_labels'] == 0
    assert json.loads((tmp_path / 'report' / 'report.json').read_text())['pages'] == 3


def test_refuse_source_and_existing_destination(tmp_path):
    root = tmp_path / 'input'
    root.mkdir()
    with pytest.raises(ValueError):
        audit(root, root / 'out')
    with pytest.raises(ValueError):
        audit(root, tmp_path)


def test_multiframe_abstains(tmp_path):
    root = tmp_path / 'input'
    group = root / 'dict'
    group.mkdir(parents=True)
    im = Image.fromarray(two_lanes())
    im.save(group / 'page.tif', save_all=True, append_images=[im])
    assert audit(root, tmp_path / 'report')['statuses'] == {'abstain_multiframe': 1}
