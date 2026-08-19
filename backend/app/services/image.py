"""Görsel hazırlama — VLM'e gönderilmeden önce.

Uzun kenarı küçültmek latency'yi ciddi düşürür, doğruluk kaybı ihmal edilebilir
(bkz. contracts/prompts/vehicle_analysis_v1.md § 4). Telefondan gelen 4-5 MB'lık
fotoğraflar 100-200 KB'a iner.
"""

from __future__ import annotations

import io
import logging

from PIL import Image, UnidentifiedImageError

logger = logging.getLogger(__name__)

DEFAULT_MAX_EDGE = 1024
DEFAULT_QUALITY = 85


def prepare_image(
    data: bytes,
    *,
    max_edge: int = DEFAULT_MAX_EDGE,
    quality: int = DEFAULT_QUALITY,
) -> tuple[bytes, str]:
    """Görseli küçültüp JPEG'e çevirir.

    Returns:
        (bayt, mime_type) çifti. Görsel çözülemezse orijinal bayt PNG olarak
        varsayılıp döner — analiz denemesi yine de yapılsın diye.
    """
    try:
        with Image.open(io.BytesIO(data)) as img:
            img = img.convert("RGB")
            uzun_kenar = max(img.size)

            if uzun_kenar > max_edge:
                oran = max_edge / uzun_kenar
                yeni = (round(img.width * oran), round(img.height * oran))
                img = img.resize(yeni, Image.Resampling.LANCZOS)

            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality, optimize=True)
            hazir = buf.getvalue()

        logger.debug(
            "Görsel hazırlandı: %d bayt -> %d bayt (%s)", len(data), len(hazir), img.size
        )
        return hazir, "image/jpeg"

    except (UnidentifiedImageError, OSError, ValueError) as exc:
        logger.warning("Görsel işlenemedi (%s); orijinal bayt gönderiliyor.", exc)
        return data, "image/png"
