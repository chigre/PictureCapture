"""Local visual matching of dictionary heading glyphs; no text recognition."""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
from PIL import Image

from ..visual.marker_templates import _otsu_threshold
from .peak_search import suppressed_peaks


ROLES = ("auxiliary", "section")
DEFAULT_THRESHOLD = 0.82
MAX_SAMPLES = 8
MATCH_SCALES = (0.82, 0.91, 1.0, 1.10, 1.21)
MAX_BAND_PIXELS = 4_000_000
TILE_ROWS = 768
MIN_INK_STD = 0.035


def role_thresholds(value):
    """Normalize old scalar thresholds and new independent role thresholds."""
    if isinstance(value, dict):
        if set(value) != set(ROLES):
            raise ValueError("both role thresholds are required")
        raw = value
    else:
        raw = dict.fromkeys(ROLES, value)
    result = {}
    for role, score in raw.items():
        if isinstance(score, bool):
            raise ValueError("invalid pattern similarity")
        number = float(score)
        if not math.isfinite(number) or not .60 <= number <= .99:
            raise ValueError("相似度应在0.60至0.99之间")
        result[role] = number
    return result


@dataclass(frozen=True, slots=True)
class PatternHit:
    column_index: int
    top_v: int
    x: int
    width: int
    height: int
    score: float
    text: str


def make_pattern(crop: Image.Image, page_width: int, role: str, *,
                 column_center: float | None = None) -> dict:
    """Keep every ink component of one tightly selected printed glyph."""
    if role not in ROLES or page_width < 1:
        raise ValueError("invalid pattern role or page width")
    with crop.convert("L") as gray:
        pixels = np.asarray(gray)
        mask = pixels <= min(235, _otsu_threshold(pixels))
        ys, xs = np.nonzero(mask)
        if len(xs) < 12:
            raise ValueError("选区没有足够墨迹，请框选一个完整字形")
        x0, x1, y0, y1 = int(xs.min()), int(xs.max())+1, int(ys.min()), int(ys.max())+1
        w, h = x1-x0, y1-y0
        if not (0.35 <= w / h <= 2.5 and 0.003 <= h / page_width <= 0.15):
            raise ValueError("请仅框选一个清晰、完整的标题字形")
        if not 0.04 <= float(mask[y0:y1, x0:x1].mean()) <= 0.92:
            raise ValueError("选区不是清晰的白底墨迹字形")
        with Image.fromarray(mask[y0:y1, x0:x1].astype(np.uint8)*255) as ink:
            tw = max(8, min(64, round(48*w/max(w,h))))
            th = max(8, min(64, round(48*h/max(w,h))))
            with ink.resize((tw, th), Image.Resampling.LANCZOS) as normalized:
                bitmap = np.asarray(normalized, dtype=np.uint8).tobytes().hex()
    sample = {"role": role, "width_ratio": w/page_width, "height_ratio": h/page_width,
              "size": [tw, th], "bitmap": bitmap}
    if column_center is not None:
        sample["column_center"] = float(column_center)
    validate_pattern(sample)
    return sample


def validate_pattern(sample: dict) -> None:
    if not isinstance(sample, dict) or sample.get("role") not in ROLES:
        raise ValueError("invalid pattern role")
    w, h = sample["size"]
    if type(w) is not int or type(h) is not int or not (8 <= w <= 64 and 8 <= h <= 64):
        raise ValueError("invalid pattern size")
    wr, hr = float(sample["width_ratio"]), float(sample["height_ratio"])
    if not (0.003 <= hr <= 0.15 and 0.35 <= wr/hr <= 2.5):
        raise ValueError("invalid physical pattern size")
    if "column_center" in sample:
        center = float(sample["column_center"])
        if not math.isfinite(center) or not 0 <= center <= 1:
            raise ValueError("invalid sample position")
    raw = bytes.fromhex(sample["bitmap"])
    if len(raw) != w*h or np.std(np.frombuffer(raw, dtype=np.uint8)) < 5:
        raise ValueError("invalid pattern bitmap")


def _window_sum(a: np.ndarray, h: int, w: int) -> np.ndarray:
    if type(a) is not np.ndarray or a.ndim != 2 or not (0 < h <= a.shape[0] and 0 < w <= a.shape[1]):
        # Preserve the existing behavior for alternate inputs.
        integ = np.pad(a.cumsum(0, dtype=np.float64).cumsum(1, dtype=np.float64), ((1,0),(1,0)))
        return integ[h:,w:] - integ[:-h,w:] - integ[h:,:-w] + integ[:-h,:-w]
    # Same axis order and float64 accumulator as the original. Construct
    # the padded integral directly and reuse the private output buffer.
    integ = np.empty((a.shape[0]+1, a.shape[1]+1), dtype=np.float64)
    integ[0,:] = 0.
    integ[:,0] = 0.
    body = integ[1:,1:]
    np.cumsum(a, axis=0, dtype=np.float64, out=body)
    np.cumsum(body, axis=1, out=body)
    out = integ[h:,w:] - integ[:-h,w:]
    out -= integ[h:,:-w]
    out += integ[:-h,:-w]
    return out


def _fast_fft_size(n: int) -> int:
    """Small 2/3/5-smooth padding; avoid expensive prime FFT dimensions."""
    candidate = n
    while True:
        remainder = candidate
        for factor in (2, 3, 5):
            while remainder % factor == 0:
                remainder //= factor
        if remainder == 1:
            return candidate
        candidate += 1


def normalized_correlation(image: np.ndarray, template: np.ndarray, *,
                           min_std: float = 0.0) -> np.ndarray:
    """Zero-mean normalized cross-correlation, valid windows only, via FFT."""
    h, w = template.shape
    ih, iw = image.shape
    if ih < h or iw < w:
        return np.empty((0,0))
    centered = template.astype(np.float64) - float(template.mean())
    energy = float(np.square(centered).sum())
    if energy < 1e-9:
        return np.zeros((ih-h+1,iw-w+1))
    # Native image bands are ordinary float32/64 arrays. Preserve the
    # historical path for alternate numeric types and unusual parameters.
    native_float = (type(image) is np.ndarray and image.dtype in (np.dtype("float32"), np.dtype("float64"))
                    and 0 < h and 0 < w and math.isfinite(energy)
                    and type(min_std) in (float, int) and 0 <= min_std <= 1)
    if native_float:
        # All-zero/all-one tiles have exactly zero variance. The bounded
        # integer sums and their squares are exact in float64. This proof
        # applies to every window, not to a sampled grid or contrast guess.
        if image.size <= 2**26:
            first = image[0,0]
            if ((first == 0 and not image.any())
                    or (first == 1 and np.all(image == 1))):
                return np.zeros((ih-h+1,iw-w+1), dtype=np.float64)
        sums = _window_sum(image,h,w)
        denom = _window_sum(image*image,h,w)
        np.square(sums, out=sums)
        sums /= h*w
        denom -= sums
        del sums
        np.maximum(0., denom, out=denom)
        valid = denom >= h*w*min_std**2
        denom *= energy
        np.sqrt(denom, out=denom)
        valid &= denom > 1e-8
        # No accepted denominator means the existing masked division
        # would produce all zeros, irrespective of the FFT numerator.
        if not valid.any() and np.isfinite(image).all():
            return np.zeros(denom.shape, dtype=np.float64)
    shape = (_fast_fft_size(ih+h-1), _fast_fft_size(iw+w-1))
    # Do not multiply into the image spectrum: NumPy may return complex64
    # for float32 input, whereas the centered template is complex128.
    corr = np.fft.irfft2(np.fft.rfft2(image, s=shape, axes=(0,1)) *
                         np.fft.rfft2(centered[::-1,::-1], s=shape, axes=(0,1)),
                         s=shape, axes=(0,1))[h-1:ih,w-1:iw]
    if not native_float:
        sums = _window_sum(image,h,w)
        variances = np.maximum(0.,_window_sum(image*image,h,w)-sums*sums/(h*w))
        denom = np.sqrt(variances*energy)
        valid = (denom > 1e-8) & (variances >= h*w*min_std**2)
    result = np.divide(corr, denom, out=np.zeros_like(corr), where=valid)
    return np.clip(result,-1.,1.,out=result)


def _tiled_correlation(image: np.ndarray, template: np.ndarray) -> np.ndarray:
    """Disjoint output rows, overlapping input; no lost tile-boundary matches."""
    h, w = template.shape
    rows, cols = image.shape[0]-h+1, image.shape[1]-w+1
    if rows <= 0 or cols <= 0:
        return np.empty((0, 0))
    out = np.empty((rows, cols), dtype=np.float32)
    for start in range(0, rows, TILE_ROWS):
        end = min(rows, start+TILE_ROWS)
        out[start:end] = normalized_correlation(
            image[start:end+h-1], template, min_std=MIN_INK_STD,
        )
    return out


def _refine_hit_box(image: Image.Image, hit: PatternHit) -> PatternHit:
    """Snap a downsampled match to the visible ink of its own glyph.

    Refine only within its predicted rectangle; never absorb adjacent
    characters or change the score used for acceptance.
    """
    x0, y0 = max(0, hit.x), max(0, hit.top_v)
    x1, y1 = min(image.width, hit.x+hit.width), min(image.height, hit.top_v+hit.height)
    if x1 <= x0 or y1 <= y0:
        return hit
    with image.crop((x0,y0,x1,y1)) as crop, crop.convert("L") as gray:
        pixels = np.asarray(gray)
        ink = pixels <= min(210, _otsu_threshold(pixels))
        # Ignore sparse isolated dots, preserving the visible strokes of
        # disconnected glyph components instead of taking the largest one.
        min_row = max(1, round(ink.shape[1]*.025))
        min_col = max(1, round(ink.shape[0]*.025))
        rows = np.flatnonzero(ink.sum(axis=1) >= min_row)
        cols = np.flatnonzero(ink.sum(axis=0) >= min_col)
    if not rows.size or not cols.size:
        return hit
    top,bottom,left,right = int(rows[0]),int(rows[-1])+1,int(cols[0]),int(cols[-1])+1
    if bottom-top < .70*hit.height or right-left < .70*hit.width:
        return hit
    return PatternHit(hit.column_index,y0+top,x0+left,right-left,bottom-top,hit.score,hit.text)


def _match_band(image: Image.Image, sample: dict, left: int, right: int,
                column: int, threshold: float, *,
                center_bounds: tuple[float, float] | None = None) -> list[PatternHit]:
    nominal_h = float(sample["height_ratio"])*image.width
    nominal_w = float(sample["width_ratio"])*image.width
    # Downsample to ~32 pixels per glyph, preserving enough fine strokes and
    # avoiding full-resolution sliding windows on large dictionary scans.
    factor = min(1., 32./nominal_h)
    sw, sh = max(1,round((right-left)*factor)), max(1,round(image.height*factor))
    if sw*sh > MAX_BAND_PIXELS:
        raise ValueError("图案搜索区域过大；请使用合理的标题字形样本")
    with image.crop((left,0,right,image.height)) as band:
        with band.convert("L") as gray:
            with gray.resize((sw,sh),Image.Resampling.LANCZOS) as reduced:
                a = 1.-np.asarray(reduced,dtype=np.float32)/255.
    sx, sy = sw/(right-left), sh/image.height
    tw, th = sample["size"]
    raw = bytes.fromhex(sample["bitmap"])
    result = []
    with Image.frombytes("L",(tw,th),raw) as glyph:
        for scale in MATCH_SCALES:
            w,h = max(8,round(nominal_w*sx*scale)),max(8,round(nominal_h*sy*scale))
            with glyph.resize((w,h),Image.Resampling.LANCZOS) as resized:
                t = np.asarray(resized,dtype=np.float32)/255.
            scores = _tiled_correlation(a,t)
            if not scores.size:
                continue
            if center_bounds is not None:
                centers = left + (np.arange(scores.shape[1])+w/2)/sx
                scores[:, (centers < center_bounds[0]) | (centers > center_bounds[1])] = -1.
            # Extract local maxima with bounded work. Refuse overly ambiguous
            # samples instead of silently truncating large candidate sets.
            for count, (score, x, y) in enumerate(suppressed_peaks(
                    scores, dx=w//2, dy=h//2, threshold=threshold, limit=201)):
                if count == 200:
                    raise ValueError("匹配候选过多，请提高相似度阈值或重新框选标题字形")
                result.append(PatternHit(column,round(y/sy),left+round(x/sx),
                                         round(w/sx),round(h/sy),score,
                                         "画图案" if sample["role"]=="auxiliary" else "部图案"))
    return result


def match_dictionary_patterns(image: Image.Image, geometry, samples, *,
                              mode: str, threshold: float | dict[str, float] = DEFAULT_THRESHOLD):
    if mode not in {"auxiliary","section","both"}:
        raise ValueError("invalid pattern matching configuration")
    thresholds = role_thresholds(threshold)
    roles = set(ROLES if mode=="both" else (mode,))
    all_samples = list(samples)
    for sample in all_samples:
        validate_pattern(sample)
    chosen = [s for s in all_samples if s["role"] in roles]
    if not roles.issubset({s["role"] for s in chosen}):
        raise ValueError("请先设置所需的画/部图案样本")
    if any(sum(s["role"]==role for s in chosen)>MAX_SAMPLES for role in roles):
        raise ValueError("too many pattern samples")
    starts = list(geometry.column_starts)
    widths = list(geometry.column_widths)
    # Header anchors may be above geometry.top. The configured bottom is
    # different: footer glyphs cannot define a SECTION or a body guide.
    raw_bottom = getattr(geometry, "bottom", image.height)
    if not math.isfinite(float(raw_bottom)) or float(raw_bottom) <= 0:
        raise ValueError("无效页面底部边界")
    bottom = min(image.height, float(raw_bottom))
    count = min(len(starts),len(widths))
    if not count:
        raise ValueError("无法确定分栏")
    warnings = []
    auxiliary, sections = [], []
    for sample in chosen:
        role = sample["role"]
        if role=="section" and count%2==0:
            if "没有唯一中间栏" not in warnings:
                warnings.append("没有唯一中间栏")
            continue
        for column in range(count):
            if role=="section" and column!=count//2:
                continue
            start,width = float(starts[column]),float(widths[column])
            if not math.isfinite(start) or not math.isfinite(width) or width <= 0:
                raise ValueError("无效分栏几何")
            lo,hi = (0.18,0.90) if role=="auxiliary" else (0.05,0.95)
            if "column_center" in sample:
                # Only constrain position when the user deliberately captured
                # a column-relative sample. Legacy samples remain broad.
                center = float(sample["column_center"])
                # SECTION titles may include a wider radical variant in parentheses.
                radius = 0.32 if role=="section" else 0.22
                lo,hi = max(0.,center-radius),min(1.,center+radius)
            bounds = (start+lo*width,start+hi*width)
            # Search a halo so a glyph centered at the edge of the permitted
            # band is not clipped by the crop, but accept only in-band centers.
            halo = float(sample["width_ratio"])*image.width*max(MATCH_SCALES)/2+2
            left = max(0,math.floor(max(start,bounds[0]-halo)))
            right = min(image.width,math.ceil(min(start+width,bounds[1]+halo)))
            if right<=left:
                continue
            hits = _match_band(image,sample,left,right,column,thresholds[role],center_bounds=bounds)
            (auxiliary if role=="auxiliary" else sections).extend(
                hit for hit in hits if hit.top_v+hit.height/2 < bottom
            )
    def dedup(hits):
        kept = []
        for hit in sorted(hits,key=lambda h:(-h.score,h.top_v,h.x)):
            if any(old.column_index==hit.column_index and
                   abs(old.top_v-hit.top_v)<=0.6*max(old.height,hit.height) for old in kept):
                continue
            kept.append(hit)
        return sorted(kept,key=lambda h:(h.column_index,h.top_v,h.x))
    auxiliary,sections = dedup(auxiliary),dedup(sections)
    auxiliary = [_refine_hit_box(image, hit) for hit in auxiliary]
    section = _refine_hit_box(image, sections[0]) if sections else None
    return auxiliary,section,warnings
