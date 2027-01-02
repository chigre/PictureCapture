"""Private focused crop delivery ownership, independent of the Tk owner."""
from __future__ import annotations

from PIL.Image import Image


class OwnedFocusedCropPayload(tuple):
    """Tuple-compatible result with an explicit native worker ownership flag.

    Only the native producer creates this marker. Borrowed legacy tuples
    never acquire disposal rights merely because their crops are Pillow.
    The offered flag is irreversible: publication may retain pixels even
    if an adapter raises after accepting the payload.
    """
    def __new__(cls, values):
        self = super().__new__(cls, values)
        self.offered = False
        self.discarded = False
        return self


def offer_focused_crop_payload(payload):
    if type(payload) is OwnedFocusedCropPayload:
        payload.offered = True


def discard_focused_crop_payload(payload):
    if type(payload) is not OwnedFocusedCropPayload or payload.offered or payload.discarded:
        return
    payload.discarded = True
    for crop in {id(item): item for item in payload[0] if isinstance(item, Image)}.values():
        crop.close()
