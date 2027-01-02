"""Prediction production: immutable scan inputs, no truth access, complete coverage."""
from hashlib import sha256
import json

import pytest

from picture_capture.quality.pc_bench import produce_predictions
from test_pc_bench_pilot import fixture, save, entry


def run(mp, detect, **kwargs):
    return produce_predictions(mp, split=kwargs.pop("split", "test"),
        revision=kwargs.pop("revision", "a" * 40), config_sha256="b" * 64,
        model_sha256="c" * 64, detect=detect, **kwargs)


def test_producer_does_not_need_truth_and_preserves_source(tmp_path):
    mp, _, _, _ = fixture(tmp_path)
    (tmp_path / "truth.json").unlink()
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    calls = []
    def detect(data, bid, pid):
        calls.append((data, bid, pid))
        return [entry(30, "café"), entry(10, "𠯩")]
    result = run(mp, detect)
    assert calls == [(b"not a real scan", "book1", "page1")]
    assert result["manifest_sha256"] == sha256(mp.read_bytes()).hexdigest()
    assert result["pages"][0]["entries"] == [entry(10, "𠯩"), entry(30, "café")]
    assert result["pages"][0]["status"] == "ok"
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_prediction_roundtrip_and_failed_page(tmp_path):
    from picture_capture.quality.pc_bench import evaluate
    mp, rp, _, _ = fixture(tmp_path)
    save(rp, run(mp, lambda *_: [entry(10, "𠯩"), entry(30, "café")]))
    assert evaluate(mp, rp)["pooled"]["all_reference_exact_rate"] == 1
    def fail(*_):
        raise RuntimeError("private path or recognized text")
    result = run(mp, fail)
    assert result["pages"][0]["status"] == "failed"
    assert result["pages"][0]["entries"] == []
    assert "private" not in json.dumps(result)
    save(rp, result)
    report = evaluate(mp, rp)["pooled"]
    assert report["failed_pages"] == 1 and report["fn"] == 2


@pytest.mark.parametrize("fault", ["source", "duplicate", "split", "revision", "escape"])
def test_invalid_provenance_refuses_to_invoke_detector(tmp_path, fault):
    mp, _, manifest, _ = fixture(tmp_path)
    kwargs = {}
    if fault == "source":
        (tmp_path / "synthetic.bin").write_bytes(b"changed")
    elif fault == "duplicate":
        manifest["dictionaries"].append(dict(manifest["dictionaries"][0], id="book2"))
        save(mp, manifest)
    elif fault == "split":
        kwargs["split"] = "train"
    elif fault == "revision":
        kwargs["revision"] = "HEAD"
    elif fault == "escape":
        manifest["dictionaries"][0]["pages"][0]["source_file"] = "../outside"
        save(mp, manifest)
    def unexpected(*_):
        pytest.fail("invalid provenance reached detector")
    with pytest.raises(ValueError):
        run(mp, unexpected, **kwargs)


@pytest.mark.parametrize("fault", ["source", "manifest"])
def test_mutation_during_detection_aborts_run(tmp_path, fault):
    mp, _, _, _ = fixture(tmp_path)
    def detect(*_):
        target = tmp_path / "synthetic.bin" if fault == "source" else mp
        target.write_bytes(b"changed")
        return []
    with pytest.raises(ValueError):
        run(mp, detect)


def test_invalid_adapter_output_is_not_silently_dropped(tmp_path):
    mp, _, _, _ = fixture(tmp_path)
    with pytest.raises(ValueError):
        run(mp, lambda *_: [entry(-1, "wrong")])


def test_preflight_all_selected_pages_before_any_detection(tmp_path):
    mp, _, manifest, _ = fixture(tmp_path)
    manifest["dictionaries"][0]["pages"].append(dict(
        id="second", source_sha256="d" * 64, truth_sha256="e" * 64,
        source_file="absent.png", truth_file="not-opened.json"))
    save(mp, manifest)
    def unexpected(*_):
        pytest.fail("preflight must verify the whole selected split first")
    with pytest.raises(ValueError):
        run(mp, unexpected)


def test_only_selected_split_is_detected(tmp_path):
    mp, _, manifest, _ = fixture(tmp_path)
    manifest["dictionaries"].append(dict(id="other", split="train",
        license="synthetic", provenance="fixture", language="mixed", layout="horizontal",
        pages=[dict(id="page1", source_sha256="d" * 64, truth_sha256="e" * 64,
                    source_file="not-required.png", truth_file="not-required.json")]))
    save(mp, manifest)
    calls = []
    def detect(data, bid, pid):
        calls.append((bid, pid))
        return []
    result = run(mp, detect)
    assert calls == [("book1", "page1")]
    assert result["pages"][0]["status"] == "ok" and result["pages"][0]["entries"] == []
