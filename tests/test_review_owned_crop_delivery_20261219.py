"""The private worker-to-render handoff never closes borrowed or adopted images."""
from types import SimpleNamespace as NS
from contextlib import closing

import pytest
from PIL import Image

from picture_capture.ui.review_trace_lifecycle import (
    note_review_crop_delivery, owned_review_crop_delivery,
)


@pytest.mark.parametrize("scenario", ["unoffered", "refused", "raised_before_adopt",
                                     "adopted", "raised_after_adopt", "alternate"])
def test_owned_delivery_terminal_pixel_lifetime(scenario):
    owner = NS()
    with closing(Image.new("RGB", (3, 3), "red")) as crop:
        crops = [crop, crop]
        try:
            with owned_review_crop_delivery(owner, crops) as delivery:
                if scenario != "unoffered":
                    delivery.offered = True
                if scenario not in ("unoffered", "alternate"):
                    note_review_crop_delivery(owner, crops)
                if scenario in ("adopted", "raised_after_adopt"):
                    note_review_crop_delivery(owner, crops, adopted=True)
                if scenario.startswith("raised"):
                    raise RuntimeError("synthetic render failure")
        except RuntimeError:
            assert scenario.startswith("raised")
        if scenario in ("unoffered", "refused", "raised_before_adopt"):
            with pytest.raises(ValueError, match="closed"):
                crop.getpixel((0, 0))
        else:
            assert crop.getpixel((0, 0)) == (255, 0, 0)


def test_nested_delivery_requires_exact_view_and_list_identity():
    a, b = NS(), NS()
    with closing(Image.new("RGB", (1, 1), "red")) as first, closing(Image.new("RGB", (1, 1), "blue")) as second:
        outer, inner = [first], [second]
        with owned_review_crop_delivery(a, outer) as outer_delivery:
            outer_delivery.offered = True
            note_review_crop_delivery(a, outer)
            with owned_review_crop_delivery(b, inner) as inner_delivery:
                inner_delivery.offered = True
                note_review_crop_delivery(a, outer, adopted=True)
                note_review_crop_delivery(b, list(inner), adopted=True)
                assert not inner_delivery.entered
                note_review_crop_delivery(b, inner)
            assert not outer_delivery.adopted
            with pytest.raises(ValueError, match="closed"):
                second.getpixel((0, 0))
            note_review_crop_delivery(a, outer, adopted=True)
        assert first.getpixel((0, 0)) == (255, 0, 0)


def test_direct_borrowed_delivery_does_not_close_pixels():
    owner = NS()
    with closing(Image.new("RGB", (1, 1), "green")) as crop:
        note_review_crop_delivery(owner, [crop])
        assert crop.getpixel((0, 0)) == (0, 128, 0)
