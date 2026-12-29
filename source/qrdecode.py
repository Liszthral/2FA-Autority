"""QR decoding from QImage via libzbar."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

try:
    from pyzbar.pyzbar import ZBarSymbol, decode as _zbar_decode
except Exception:  # pragma: no cover - fall through to decode failure
    _zbar_decode = None
    ZBarSymbol = None

# Downscale large images before the deep pass
_MAX_SIDE = 1280
# Upscale small images 2x only in deep mode
_DEEP_SCALE_LIMIT = 800


def _scan(image: QImage) -> str:
    """Return decoded text from a QImage, or an empty string."""
    if _zbar_decode is None or image.isNull():
        return ""
    if image.width() < 4 or image.height() < 4:
        return ""
    gray = (
        image
        if image.format() == QImage.Format.Format_Grayscale8
        else image.convertToFormat(QImage.Format.Format_Grayscale8)
    )
    width, height, stride = gray.width(), gray.height(), gray.bytesPerLine()
    raw = bytes(gray.constBits())
    if stride != width:
        raw = b"".join(raw[y * stride: y * stride + width] for y in range(height))
    try:
        results = _zbar_decode((raw, width, height), symbols=[ZBarSymbol.QRCODE])
    except Exception:
        return ""

    found: list[str] = []
    for item in results:
        try:
            text = item.data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if text:
            found.append(text)
    for text in found:
        if text.startswith("otpauth://"):
            return text
    return found[0] if found else ""


def decode_qr(image: QImage, deep: bool = True) -> str:
    """Decode a QR code; deep=True adds upscaling, thresholding and inversion."""
    if image.isNull() or image.width() < 4 or image.height() < 4:
        return ""
    longest = max(image.width(), image.height())
    if longest > _MAX_SIDE:
        ratio = _MAX_SIDE / longest
        small = image.scaled(
            max(1, int(image.width() * ratio)),
            max(1, int(image.height() * ratio)),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        value = _scan(small)
        if value or not deep:
            return value

    value = _scan(image)
    if value or not deep:
        return value

    if longest < _DEEP_SCALE_LIMIT:
        big = image.scaled(
            image.width() * 2,
            image.height() * 2,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        value = _scan(big)
        if value:
            return value

    gray = image.convertToFormat(QImage.Format.Format_Grayscale8)

    mono = gray.convertToFormat(
        QImage.Format.Format_Mono,
        Qt.ImageConversionFlag.MonoOnly | Qt.ImageConversionFlag.ThresholdDither,
    )
    value = _scan(mono.convertToFormat(QImage.Format.Format_Grayscale8))
    if value:
        return value

    inverted = gray.copy()
    inverted.invertPixels(QImage.InvertMode.InvertRgb)
    return _scan(inverted)
