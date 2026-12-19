"""Paddle prepared-image ownership on both shared and legacy channel routes."""
from types import SimpleNamespace

import pytest
from PIL import Image

from picture_capture import ocr_channel
from picture_capture.models import AppSettings
from picture_capture.ocr import channel_legacy


@pytest.mark.parametrize("route", ["shared", "legacy"])
@pytest.mark.parametrize("alias", [False, True])
@pytest.mark.parametrize("outcome", ["records", "empty", "inference_error", "normalize_error"])
def test_paddle_prepared_pixels_are_released_without_closing_borrowed_crop(
    monkeypatch, route, alias, outcome,
):
    source = Image.new("RGB", (16, 20), (7, 11, 13))
    prepared = source if alias else source.copy()
    observed = []
    module = ocr_channel if route == "shared" else channel_legacy

    def prepare(image, **kwargs):
        assert image is source
        return prepared, 0.5

    def raw(image, **kwargs):
        assert image is prepared
        assert image.getpixel((0, 0)) == (7, 11, 13)
        if outcome == "inference_error":
            raise RuntimeError("injected inference error")
        return () if outcome == "empty" else ({"synthetic": True},)

    def normalize(result):
        assert result == {"synthetic": True}
        if alias:
            assert source.getpixel((0, 0)) == (7, 11, 13)
        else:
            with pytest.raises(ValueError):
                prepared.getpixel((0, 0))
        observed.append("normalized")
        if outcome == "normalize_error":
            raise RuntimeError("injected normalize error")
        return (ocr_channel.OcrChannelRecord("word", 0.8, (1, 2, 3, 4)),)

    monkeypatch.setattr(module, "prepare_ocr_input", prepare)
    monkeypatch.setattr(module, "normalize_paddle_result", normalize)
    settings = AppSettings()
    session = ocr_channel.OcrChannelSession(settings)
    monkeypatch.setattr(session, "run_paddle_raw", raw)
    try:
        if route == "shared":
            result = session.run_paddle_records(source)
            if outcome.endswith("_error"):
                assert result.error and "injected" in result.error
            elif outcome == "empty":
                assert not result.records
            else:
                assert len(result.records) == 1
                assert result.records[0].box == (2, 4, 6, 8)
        else:
            if outcome.endswith("_error"):
                with pytest.raises(RuntimeError, match="injected"):
                    channel_legacy._channel_paddle_band_runner(session, source, settings)
            else:
                result = channel_legacy._channel_paddle_band_runner(session, source, settings)
                if outcome == "empty":
                    assert result == []
                else:
                    assert len(result) == 1
                    assert result[0].box == (2, 4, 6, 8)

        assert observed == (["normalized"] if outcome in ("records", "normalize_error") else [])
        assert source.getpixel((0, 0)) == (7, 11, 13)
        if not alias:
            with pytest.raises(ValueError):
                prepared.getpixel((0, 0))
    finally:
        if not alias:
            prepared.close()
        source.close()
