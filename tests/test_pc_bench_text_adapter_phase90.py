"""Local text pilot preserves source marker identity and explicit model provenance."""
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest
from PIL import Image


@pytest.fixture
def adapter():
    return runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts" / "pc_bench_detect.py"))


def _image_bytes():
    with Image.new("RGB", (100, 100), "white") as image, BytesIO() as out:
        image.save(out, format="PNG")
        return out.getvalue()


@dataclass
class Settings:
    paddle_use_paddleocr: bool = False
    paddle_compare_tesseract: bool = True
    paddle_tesseract_rescue: bool = False
    paddle_enable_lens: bool = False
    paddle_lens_mode: str = "off"
    ocr_engine: str = "tesseract"


def _processing(enrich):
    geometry = SimpleNamespace(source_to_canonical=lambda x, y: (y, 100-x))
    def detect(image, settings, **kwargs):
        assert image.size == (100, 100)
        assert kwargs == dict(profile_page_index=0, page_sections=None, source_image_path=None)
        return [SimpleNamespace(x=10, y=20, word="old"),
                SimpleNamespace(x=80, y=30, word="")], geometry
    return SimpleNamespace(detect_entries=detect,
        column_index_for_click=lambda x, g, y: int(x > 50),
        ocr_existing_entry_words_from_markers=enrich)


def test_reordered_recognition_retains_coordinates_and_blank_failures(adapter):
    def enrich(image, entries, settings, rules, **kwargs):
        assert rules == [] and kwargs == dict(profile_page_index=0, page_sections=None,
                                               profile_path=None, only_blank=False)
        entries[0].word, entries[1].word = "café", ""
        return entries[::-1], {"failed": 1}
    detect = adapter["ordinary_text_detector"](Settings(), _processing(enrich))
    assert detect(_image_bytes(), "book", "page") == [
        dict(column=1, v=20, text=""), dict(column=0, v=90, text="café")]


@pytest.mark.parametrize("fault", ["missing", "extra", "moved", "swapped", "replaced"])
def test_marker_changes_are_rejected(adapter, fault):
    def enrich(image, entries, *_args, **_kwargs):
        if fault == "missing":
            entries.pop()
        elif fault == "extra":
            entries.append(entries[0])
        elif fault == "moved":
            entries[0].x += 1
        elif fault == "swapped":
            entries[0].x, entries[1].x = entries[1].x, entries[0].x
            entries[0].y, entries[1].y = entries[1].y, entries[0].y
        else:
            entries[0] = SimpleNamespace(**vars(entries[0]))
        return entries, {}
    detect = adapter["ordinary_text_detector"](Settings(), _processing(enrich))
    with pytest.raises(RuntimeError, match="Marker identity"):
        detect(_image_bytes(), "book", "page")


@pytest.mark.parametrize("settings", [
    Settings(paddle_use_paddleocr=True),
    Settings(paddle_enable_lens=True, paddle_lens_mode="full"),
])
def test_nonlocal_or_mixed_engine_rejected(adapter, settings):
    with pytest.raises(ValueError, match="Tesseract only"):
        adapter["ordinary_text_detector"](settings, object())


def test_model_fingerprint_changes_with_bytes(adapter, tmp_path):
    executable = tmp_path / "tesseract"
    executable.write_bytes(b"engine")
    (tmp_path / "eng.traineddata").write_bytes(b"eng")
    (tmp_path / "deu.traineddata").write_bytes(b"deu")
    digest = adapter["tesseract_model_digest"]
    first = digest(executable, tmp_path, "eng+deu")
    assert len(first) == 64 and first == digest(executable, tmp_path, "deu+eng")
    (tmp_path / "eng.traineddata").write_bytes(b"changed")
    assert digest(executable, tmp_path, "eng+deu") != first
    with pytest.raises(ValueError):
        digest(executable, tmp_path, "eng+missing")
    with pytest.raises(ValueError):
        digest(executable, tmp_path, "../eng")
