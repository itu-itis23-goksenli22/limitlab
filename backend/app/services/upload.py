"""Fotoğraf yükleme doğrulaması — araç ve ürün akışlarının ortak kullandığı katman."""

from __future__ import annotations

from fastapi import HTTPException, UploadFile

from app.config import Settings

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic"}


def read_image(file: UploadFile, settings: Settings) -> bytes:
    """Yüklenen dosyayı doğrular ve baytlarını döner.

    Raises:
        HTTPException: tip desteklenmiyorsa (415), dosya boşsa (400) veya
            boyut sınırı aşılmışsa (413).
    """
    if file.content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(
            415,
            f"Desteklenmeyen dosya tipi: {file.content_type}. "
            "JPEG, PNG veya WEBP yükleyin.",
        )

    data = file.file.read()
    if not data:
        raise HTTPException(400, "Boş dosya yüklendi.")

    limit = settings.max_upload_mb * 1024 * 1024
    if len(data) > limit:
        raise HTTPException(413, f"Fotoğraf {settings.max_upload_mb} MB'tan büyük olamaz.")

    return data
