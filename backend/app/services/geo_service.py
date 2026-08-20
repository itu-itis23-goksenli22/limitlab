"""Konumdan semt çıkarma — Senaryo B'nin konum yardımı.

Ücretsiz OSM/Nominatim ters geokodlaması kullanır (Google Places'ın aksine
faturalama gerektirmez). Kullanıcı konum iznini TARAYICIDA, butona basarak verir
(KVKK: açık rıza); sunucu yalnızca gelen enlem/boylamı ilçeye çevirir, saklamaz.

Nominatim kullanım şartı: tanımlayıcı User-Agent + saniyede ~1 istek. Prototip
trafiği için fazlasıyla yeterli; üretimde bankanın kendi geokodlama servisi
veya Google Places (price_level ile birlikte) bağlanır.
"""

from __future__ import annotations

import logging

import httpx

logger = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/reverse"
_USER_AGENT = "limitini-konustur-prototip/1.0 (staj projesi)"

#: Nominatim adres alanlarından ilçe adayları — en belirginden geneline.
#: İstanbul'da ilçe çoğunlukla 'city_district' veya 'county' olarak gelir
#: ('suburb' mahalledir, en son çare).
_DISTRICT_KEYS = ("city_district", "district", "borough", "county", "town", "suburb")


def district_from_coords(
    lat: float, lon: float, client: httpx.Client | None = None
) -> str | None:
    """Koordinattan ilçe adı döner; çıkaramazsa None (asla uydurmaz)."""
    kapat = client is None
    client = client or httpx.Client(timeout=10)
    try:
        r = client.get(
            NOMINATIM_URL,
            params={
                "lat": f"{lat:.6f}",
                "lon": f"{lon:.6f}",
                "format": "jsonv2",
                "addressdetails": 1,
                "accept-language": "tr",
            },
            headers={"User-Agent": _USER_AGENT},
        )
        r.raise_for_status()
        adres = r.json().get("address") or {}
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Ters geokodlama başarısız: %s", exc)
        return None
    finally:
        if kapat:
            client.close()

    for anahtar in _DISTRICT_KEYS:
        deger = (adres.get(anahtar) or "").strip()
        if deger:
            logger.info("Konum -> semt: (%s, %s) -> %s [%s]", lat, lon, deger, anahtar)
            return deger
    return None
