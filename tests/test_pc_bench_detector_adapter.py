"""Exercise the local producer's actual image and coordinate adapter."""
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import runpy
from types import SimpleNamespace

from PIL import Image, ImageDraw


def _adapter():
    return runpy.run_path(str(Path(__file__).resolve().parents[1] /
                              "scripts" / "pc_bench_detect.py"))["ordinary_geometry_detector"]


def test_adapter_preserves_original_coordinates_and_private_settings():
    @dataclass
    class Settings:
        columns: int = 2

    settings = Settings()
    with Image.new("LA", (60, 80), (55, 127)) as image, BytesIO() as stream:
        image.save(stream, format="PNG")
        data = stream.getvalue()
    seen = []
    geometry = SimpleNamespace(source_to_canonical=lambda x, y: (y, 100 - x))
    def detect_entries(image, local_settings, **kwargs):
        assert image.mode == "LA" and image.size == (60, 80)
        assert image.getpixel((0, 0)) == (55, 127)
        assert local_settings is not settings
        assert kwargs == dict(profile_page_index=0, page_sections=None, source_image_path=None)
        seen.append(local_settings.columns)
        local_settings.columns = 99
        return [SimpleNamespace(x=45, y=12, word="ignored"),
                SimpleNamespace(x=10, y=72, word="ignored")], geometry
    processing = SimpleNamespace(detect_entries=detect_entries,
        column_index_for_click=lambda x, geo, y: int(x > 30) if geo is geometry else -1)
    detect = _adapter()(settings, processing)
    expected = [dict(column=1, v=55, text=""), dict(column=0, v=90, text="")]
    assert detect(data, "book", "page1") == expected
    assert detect(data, "book", "page2") == expected
    assert seen == [2, 2] and settings.columns == 2


def test_native_ordinary_geometry_adapter_matches_direct_detector():
    from picture_capture.bootstrap.core import build_core_services
    from picture_capture.models import AppSettings

    processing = build_core_services().processing
    settings = AppSettings(
        detection_method="left_edge", columns=1, layout_columns_policy="fixed",
        character_height=20, ordinary_auto_layout=False, profile_page_pair_mode="same",
        ocr_engine="tesseract", ocr_replace=False, paddle_enable_lens=False,
        paddle_lens_mode="off", review_network_lookup_enabled=False,
        layout_mask_illustrations=False, layout_mask_illustrations_use_existing=False,
    )
    with Image.new("RGB", (640, 480), "white") as image, BytesIO() as stream:
        draw = ImageDraw.Draw(image)
        for y in range(50, 410, 30):
            for x in range(60 if y % 60 == 50 else 95, 560, 18):
                draw.rectangle((x, y, x + 8, y + 14), fill="black")
        image.save(stream, format="PNG")
        data = stream.getvalue()
    from dataclasses import replace
    with BytesIO(data) as stream, Image.open(stream) as image:
        entries, geometry = processing.detect_entries(
            image, replace(settings), profile_page_index=0, page_sections=None,
            source_image_path=None,
        )
        expected = [dict(column=int(processing.column_index_for_click(int(e.x), geometry, int(e.y))),
                         v=int(geometry.source_to_canonical(int(e.x), int(e.y))[1]), text="")
                    for e in entries]
    assert _adapter()(settings, processing)(data, "synthetic", "page1") == expected
