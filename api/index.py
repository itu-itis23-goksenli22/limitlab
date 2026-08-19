"""Vercel serverless giriş noktası.

Vercel `api/` altındaki Python dosyalarını fonksiyon olarak çalıştırır; `app`
adındaki ASGI nesnesi otomatik bulunur. Yönlendirme `vercel.json` içinde.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.main import app  # noqa: E402

__all__ = ["app"]
