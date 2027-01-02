"""Process-tree RSS diagnostics for the installed-wheel OCR comparison."""
import runpy
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def diagnostic():
    return runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts" / "gui_installed_wheel_smoke.py"))


def _stat(root, pid, parent, rss, name="process ) with spaces"):
    folder = root / str(pid)
    folder.mkdir()
    fields = ["S", str(parent)] + ["0"] * 19 + [str(rss)]
    (folder / "stat").write_text(f"{pid} ({name}) " + " ".join(fields), encoding="ascii")


def test_nested_process_tree_excludes_unrelated_pids(tmp_path, diagnostic):
    sample = diagnostic["_linux_process_tree_rss"]
    _stat(tmp_path, 1, 0, 10)
    _stat(tmp_path, 2, 1, 20)
    _stat(tmp_path, 3, 2, 30)
    _stat(tmp_path, 4, 1, 40)
    _stat(tmp_path, 5, 0, 1000)
    (tmp_path / "6").mkdir()  # A process disappeared while scanning.
    assert sample(tmp_path, 1, 4096) == (10 * 4096, 90 * 4096, 3)
    assert sample(tmp_path, 99, 4096) is None


def test_disabled_sampler_is_not_zero_memory(diagnostic):
    with diagnostic["_BatchTreeRssSampler"](enabled=False) as sampler:
        pass
    report = sampler.report()
    assert report["status"] == "not_requested"
    assert report["sampled_peak_root_rss_bytes"] is None
    assert report["sampled_peak_tree_rss_bytes"] is None
    assert sampler.thread is None


def test_sampler_combines_same_sample_not_independent_peaks(monkeypatch, diagnostic):
    cls = diagnostic["_BatchTreeRssSampler"]
    sampler = cls()
    sampler.page_size = 4096
    observations = iter([(100, 200, 2), (400, 30, 1), None])
    monkeypatch.setitem(cls._sample.__globals__, "_linux_process_tree_rss", lambda *_: next(observations))
    for _ in range(3):
        sampler._sample()
    report = sampler.report()
    assert report["samples"] == 2
    assert report["missing_samples"] == 1
    assert report["descendant_samples"] == 2
    assert report["sampled_peak_tree_rss_bytes"] == 430
    assert report["sampled_peak_root_rss_bytes"] == 400
    assert report["sampled_peak_descendant_rss_bytes"] == 200


def test_zero_observed_descendants_is_not_valid_total(monkeypatch, diagnostic):
    cls = diagnostic["_BatchTreeRssSampler"]
    sampler = cls()
    sampler.page_size = 4096
    monkeypatch.setitem(cls._sample.__globals__, "_linux_process_tree_rss", lambda *_: (100, 0, 0))
    sampler._sample()
    report = sampler.report()
    assert report["samples"] == 1
    assert report["descendant_samples"] == 0
    assert report["sampled_peak_root_rss_bytes"] == 100
    assert report["sampled_peak_tree_rss_bytes"] is None
