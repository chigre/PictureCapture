"""Implementation owner for historical run_tesseract workflow.

Core supplies current collaborators per call and preserves public signatures.
"""
from __future__ import annotations
from typing import Any, TYPE_CHECKING
if TYPE_CHECKING:
    from PIL import Image


def encode_tesseract_png(image, *, normalize_rgb, buffer_factory) -> bytes:
    """Encode one borrowed crop; release private pixels before inference."""
    normalized = normalize_rgb(image)
    try:
        with buffer_factory() as payload:
            normalized.save(payload, format="PNG")
            return payload.getvalue()
    finally:
        if normalized is not image:
            close = getattr(normalized, "close", None)
            if callable(close):
                close()


def run_tesseract_impl(image: Image.Image, language: str, executable: str = "tesseract", psm: int = 7, *, deps: dict[str, Any]) -> str:
    find_tesseract = deps["find_tesseract"]
    BytesIO = deps["BytesIO"]
    normalize_page_rgb = deps["normalize_page_rgb"]
    subprocess = deps["subprocess"]
    resolved = find_tesseract(executable)
    if not resolved:
        raise RuntimeError(
            "未找到 Tesseract OCR。请在环境中心安装/选择 Tesseract 可执行程序，并检查当前项目所需语言包。"
        )
    encoded = encode_tesseract_png(
        image, normalize_rgb=normalize_page_rgb, buffer_factory=BytesIO,
    )
    command = [str(resolved), "stdin", "stdout", "-l", language, "--psm", str(psm)]
    try:
        result = subprocess.run(
            command, input=encoded, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=120,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Tesseract OCR 超时（120 秒）；已终止本次识别。") from exc
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Tesseract OCR 失败：{detail}")
    return result.stdout.decode("utf-8", errors="replace")
