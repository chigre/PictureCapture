"""Opt-in CPU-only existing-PDIC OCR route and writer isolation."""
from types import SimpleNamespace
from pathlib import Path
import pytest
from picture_capture.ocr import batch_cpu_pool as pool


def _fixture(tmp_path, monkeypatch):
    pages = [tmp_path / f"{i}.png" for i in range(3)]
    for p in pages:
        p.touch()
        p.with_suffix(".pdic").write_text("word#1#2", encoding="utf-8")
    providers = {"pdic_path": lambda p: p.with_suffix(".pdic"),
                 "qt_root": lambda r: r / "QT"}
    monkeypatch.setattr(pool, "_canonical_providers", lambda: providers)
    settings = SimpleNamespace(ocr_engine="tesseract")
    return pages, providers, settings


def test_cpu_batch_is_opt_in_and_tesseract_only(tmp_path, monkeypatch):
    pages, providers, settings = _fixture(tmp_path, monkeypatch)
    def plan(flag="1", cpus=4, indices=(0, 1)):
        return pool.plan_cpu_batch(pages, indices, tmp_path, settings, providers, flag=flag, cpus=cpus)
    assert plan(flag="") is None
    assert plan(cpus=1) is None
    assert plan(indices=(0,)) is None
    assert plan(indices=(0, 0)) is None
    routes = plan()
    assert set(routes) == {0, 1}
    assert len({p for row in routes.values() for p in row}) == 6
    settings.ocr_engine = "paddleocr"
    assert plan() is None


def test_cpu_batch_rejects_noncanonical_readers_and_aliases(tmp_path, monkeypatch):
    pages, providers, settings = _fixture(tmp_path, monkeypatch)
    def plan(provided=providers):
        return pool.plan_cpu_batch(pages, (0, 1), tmp_path, settings, provided, flag="1", cpus=4)
    assert plan(dict(providers, pdic_path=lambda p: p)) is None
    pages[2] = tmp_path / "0.jpg"
    assert plan() is None  # even an unselected page could own the same sidecars
    pages[2] = tmp_path / "2.png"
    alias = pages[1].with_suffix(".pdic")
    alias.unlink()
    try:
        alias.symlink_to(pages[0].with_suffix(".pdic"))
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this runner")
    assert plan() is None


def test_spawn_job_delegates_to_original_publisher_and_fences_route_change(tmp_path, monkeypatch):
    pages, providers, settings = _fixture(tmp_path, monkeypatch)
    root = tmp_path.resolve()
    page = pages[0].resolve()
    pdic = page.with_suffix(".pdic")
    ocred = root / "QT" / "0.OCRed"
    writes = []
    providers["write_pdic"] = lambda path, *args: writes.append(path)
    providers["export_ocred"] = lambda path, *args: writes.append(path)
    def process(page_arg, index, root_arg, settings_arg, rules, info, *, deps):
        assert (page_arg, index, root_arg, info) == (page, 0, root, ("0", "@", "1"))
        deps["export_ocred"](ocred, ["word"])
        deps["write_pdic"](pdic, [], 100, info)
        return 1
    providers["process_existing_pdic_page"] = process
    from picture_capture.runtime.resource_budget import NATIVE_THREAD_ENV_KEYS
    import os
    import sys
    for key in NATIVE_THREAD_ENV_KEYS:
        monkeypatch.setenv(key, os.environ.get(key, ""))
    monkeypatch.setitem(sys.modules, "cv2", SimpleNamespace())
    monkeypatch.setenv("OMP_THREAD_LIMIT", "7")
    assert pool.cpu_batch_ocr_page_job((page, pdic, ocred), 0, root, settings, [], ("0", "@", "1")) == 1
    assert writes == [ocred, pdic]
    assert os.environ["OMP_THREAD_LIMIT"] == "1"
    providers["qt_root"] = lambda _: root / "changed"
    with pytest.raises(RuntimeError, match="输出路径已变化"):
        pool.cpu_batch_ocr_page_job((page, pdic, ocred), 0, root, settings, [], ("0", "@", "1"))
    assert len(writes) == 2


@pytest.mark.parametrize("indices", [(-1, 1), (0, 3), (True, 2), (0, 1.5), (0, "1")])
def test_cpu_batch_invalid_indices_never_claim_other_pages(tmp_path, monkeypatch, indices):
    pages, providers, settings = _fixture(tmp_path, monkeypatch)
    assert pool.plan_cpu_batch(pages, indices, tmp_path, settings, providers,
                               flag="1", cpus=4) is None


@pytest.mark.parametrize("kind", ["scan", "pdic", "ocred"])
def test_cpu_batch_nonregular_routes_use_serial_fallback(tmp_path, monkeypatch, kind):
    pages, providers, settings = _fixture(tmp_path, monkeypatch)
    if kind == "scan":
        path = pages[0]
    elif kind == "pdic":
        path = pages[0].with_suffix(".pdic")
    else:
        path = tmp_path / "QT" / "0.OCRed"
        path.parent.mkdir()
    path.unlink(missing_ok=True)
    path.mkdir()
    assert pool.plan_cpu_batch(pages, (0, 1), tmp_path, settings, providers,
                               flag="1", cpus=4) is None
