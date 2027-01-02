"""One-shot, byte-proven startup scan reuse for the first ordinary Review.

No live main-canvas pixels are borrowed by a worker. The optional private
snapshot is capped, expired, and independently verified by the existing
Review full-content checks. All failures fall back to ordinary decoding.
"""
from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
from threading import Lock

from PIL import Image
from ..preprocess.page_pixels import (
    normalize_page_rgb, normalize_owned_decoder_rgb, transfer_owned_gray_decoder_plane,
)
from .rgb_resize import prove_gray_downsample

_NATIVE_OPEN = Image.open
_MAX_COMPRESSED = 8 * 1024 * 1024
_MAX_PIXELS = 16_000_000  # Pillow RGB core uses at most 64 MB
_MAX_GRAY_PIXELS = 24_000_000  # one-byte private plane only, startup and navigation
_LIFETIME_MS = 30_000


def native_review_seed_eligible(open_image, normalize):
    return open_image is _NATIVE_OPEN and normalize is normalize_page_rgb


class StartupReviewSeed:
    def __init__(self, page, digest, image, grayscale):
        self.page = page
        self.digest = digest
        self._image = image
        self.grayscale = grayscale
        self._lock = Lock()

    def private_display_plane(self):
        """Borrow only before publication, in the original decode worker."""
        image = self._image
        return image if self.grayscale and image is not None and image.mode == "L" else None

    def take(self, page, digest, *, compact=False):
        """Transfer pixels once, only for the exact compressed bytes."""
        with self._lock:
            image, self._image = self._image, None
        if image is None:
            return None
        if page != self.page or digest != self.digest:
            image.close()
            return None
        if image.mode == "L" and (not compact or "transparency" in image.info
                                  or image.getexif().get(274, 1) != 1):
            # Restore canonical RGB only when Review actually uses the seed.
            # The idle cache occupies one byte per pixel.
            try:
                return image.convert("RGB"), self.grayscale
            except (MemoryError, OSError):
                return None
            finally:
                image.close()
        return image, self.grayscale

    def close(self):
        with self._lock:
            image, self._image = self._image, None
        if image is not None:
            image.close()


class StartupScanCapture:
    """Wrap only the native saved-page decoder, retaining exact byte provenance."""
    def __init__(self, page, expected, open_image, normalize, *, enabled, navigation_gray_only=False):
        self.page = page
        self.open_image = open_image
        self.digest = None
        self.navigation_gray_only = navigation_gray_only
        self._decoded_gray = None
        self._normalized_image = None
        self.enabled = bool(enabled and isinstance(expected, tuple) and expected
            and isinstance(expected[0], tuple) and len(expected[0]) == 6
            and isinstance(expected[0][3], int)
            and native_review_seed_eligible(open_image, normalize)
            and page.suffix.lower() in {".png", ".jpg", ".jpeg"}
            and 0 < expected[0][3] <= _MAX_COMPRESSED)

    @contextmanager
    def open(self, source):
        if self.enabled:
            data = source.read(_MAX_COMPRESSED + 1)
            if len(data) <= _MAX_COMPRESSED:
                # Decode precisely the immutable bytes that are hashed.
                with BytesIO(data) as stream, self.open_image(stream) as opened:
                    pixels = opened.width * opened.height
                    eligible_size = pixels <= _MAX_PIXELS or (
                        pixels <= _MAX_GRAY_PIXELS
                        and opened.mode in {"1", "L", "LA", "P"}
                    )
                    if (eligible_size
                            and getattr(opened, "n_frames", 1) == 1
                            and opened.format in {"PNG", "JPEG"}):
                        self.digest = sha256(data).digest()
                    yield opened
                return
            source.seek(0)
        with self.open_image(source) as opened:
            yield opened

    def normalize(self, opened, *, normalize_owned, normalize_rgb):
        """Keep a native decoded L plane instead of extracting R again.

        The normalizer still owns and closes the decoder. A fallback or
        failed normalization never leaves a borrowed decoder core alive.
        """
        self.close()
        plane = None
        if (self.digest is not None and normalize_owned is normalize_owned_decoder_rgb
                and normalize_rgb is normalize_page_rgb):
            try:
                plane = transfer_owned_gray_decoder_plane(opened)
            except (MemoryError, OSError):
                pass
        try:
            image = normalize_owned(opened, normalize_rgb)
        except BaseException:
            if plane is not None:
                plane.close()
            raise
        if plane is not None:
            if image.mode == "RGB" and image.size == plane.size and image.info == plane.info:
                self._decoded_gray = plane
                self._normalized_image = image
            else:
                plane.close()
        return image

    def close(self):
        plane, self._decoded_gray = self._decoded_gray, None
        self._normalized_image = None
        if plane is not None:
            plane.close()

    def display_gray_proof(self, image, size, resampling, appearance_mode, grayscale):
        """Share the existing full display proof with the idle seed."""
        if self.digest is None or grayscale:
            return grayscale, True
        return prove_gray_downsample(
            image, size, resampling, probe_min_pixels=8_000_000,
        ), False

    def snapshot(self, image, grayscale):
        # The extended budget applies only after proof of one-channel pixels.
        # An indexed header is not sufficient: its palette may contain color.
        limit = _MAX_GRAY_PIXELS if grayscale else _MAX_PIXELS
        if (self.digest is None or type(image) is not Image.Image
                or image.mode != "RGB" or image.width * image.height > limit
                or (self.navigation_gray_only and not grayscale)):
            self.close()
            return None
        if grayscale and self._decoded_gray is not None and self._normalized_image is image:
            pixels, self._decoded_gray = self._decoded_gray, None
            self._normalized_image = None
            return StartupReviewSeed(self.page, self.digest, pixels, True)
        self.close()
        try:
            # Proven-gray pixels need only one independent channel.
            pixels = image.getchannel("R") if grayscale else image.copy()
        except (MemoryError, OSError):
            return None
        return StartupReviewSeed(self.page, self.digest, pixels, grayscale)


def clear_startup_review_seed(app):
    cached = vars(app).pop("_startup_review_seed", None)
    if cached is not None:
        cached[2].close()


def install_startup_review_seed(app, payload, image, page):
    """Transfer only a committed native payload; expire even without Review."""
    clear_startup_review_seed(app)
    if payload is None or payload.get("image") is not image:
        return
    seed = payload.pop("startup_review_seed", None)
    if not isinstance(seed, StartupReviewSeed):
        return
    if seed.page != page:
        seed.close()
        return
    cached = (image, page, seed)
    vars(app)["_startup_review_seed"] = cached

    def expire():
        current = vars(app).get("_startup_review_seed")
        # Capture only the seed, not the old main image tuple, so an expired
        # or navigated-away page can release its original pixel allocation.
        if current is not None and current[2] is seed:
            clear_startup_review_seed(app)

    try:
        app.after(_LIFETIME_MS, expire)
    except Exception:
        clear_startup_review_seed(app)


def current_startup_review_seed(app, page, image, open_image, normalize):
    cached = vars(app).get("_startup_review_seed")
    if (cached is None or cached[0] is not image or cached[1] != page
            or not native_review_seed_eligible(open_image, normalize)):
        return None
    return cached[2]
