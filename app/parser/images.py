"""Подготовка фотографий еды перед отправкой в модель."""

from __future__ import annotations

import io

from PIL import Image, ImageOps, UnidentifiedImageError

# Крупнее, чем для чека: на упаковке мелкая таблица пищевой ценности
MAX_SIDE = 2048
JPEG_QUALITY = 90


class ImageError(ValueError):
    """Файл не является изображением."""


def prepare_photo(data: bytes, max_side: int = MAX_SIDE) -> tuple[bytes, str]:
    """Уменьшить до max_side по длинной стороне и пережать в JPEG.

    Блюдо и этикетка остаются различимыми, а объём запроса падает в разы.
    """
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise ImageError("не удалось открыть изображение") from exc

    image = ImageOps.exif_transpose(image)
    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")

    longest = max(image.size)
    if longest > max_side:
        scale = max_side / longest
        new_size = (max(1, int(image.width * scale)), max(1, int(image.height * scale)))
        image = image.resize(new_size, Image.Resampling.LANCZOS)

    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return buffer.getvalue(), "image/jpeg"
