"""Uygulama ayarları.

Prototip boyunca faiz oranı ve VLM adresi gibi değerler buradan gelir; kodun içine
sabit yazılmaz. Ortam değişkeniyle ezilebilir (bkz. .env.example).

Varsayılanlar `contracts/decision-rules.json` dosyasından okunur: aynı eşikler
frontend demo motorunda da kullanılıyor ve iki kopya sessizce birbirinden
ayrılmasın diye tek kaynağa bağlandı.
"""

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator

from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_contracts_dir() -> Path:
    """`contracts/` klasörünü bulur.

    Sabit `parents[3]` backend'i depo düzenine çiviliyordu; backend tek başına
    paketlenince kırılıyor. Önce CONTRACTS_DIR ortam değişkenine, sonra üst
    dizinlere bakılır.
    """
    override = os.getenv("CONTRACTS_DIR")
    if override:
        return Path(override).resolve()

    for parent in Path(__file__).resolve().parents:
        aday = parent / "contracts"
        if (aday / "decision-rules.json").exists() or (aday / "prompts").is_dir():
            return aday

    raise RuntimeError(
        "contracts/ klasörü bulunamadı. CONTRACTS_DIR ortam değişkenini ayarlayın."
    )


CONTRACTS_DIR = _find_contracts_dir()

_RULES: dict = json.loads((CONTRACTS_DIR / "decision-rules.json").read_text(encoding="utf-8"))
_LOAN: dict = _RULES["loan"]
_THRESHOLDS: dict = _RULES["thresholds"]
PERSONA_RULES: list[dict] = _RULES["personas"]
"""Demo personaları — sıra dar bütçeden geniş bütçeye. Bkz. contracts/decision-rules.json."""
DEFAULT_PERSONA_ID: str = _RULES["defaultPersonaId"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Kredi (Kişi 4) -------------------------------------------------
    # Mock/sabit oran. Gerçek banka ürünü değil; KKDF/BSMV prototipte yok.
    loan_monthly_rate: float = _LOAN["monthlyRate"]
    """Aylık faiz. Varsayılanı contracts/decision-rules.json'dan gelir; oradaki
    değer Yapı Kredi'nin kamuya açık taşıt kredisi bandının üst ucu
    (bkz. loan.monthlyRateNote ve docs/arastirma.md). Ortam değişkeniyle ezilir."""
    loan_term_options: list[int] = _LOAN["termOptions"]
    personal_loan_term_options: list[int] = _LOAN["personalLoanTermOptions"]
    """İhtiyaç kredisi vadeleri. Perakende taksitten (3-12 ay) ayrı: limit
    ürünlerinin yetmediği tutarlarda devreye girer."""
    retail_term_options: list[int] = _LOAN["retailTermOptions"]
    """Perakende alışverişte (hazır limit / kart taksiti) sunulan vadeler."""
    currency: str = _LOAN["currency"]

    # --- Karar motoru eşikleri (Senaryo A) -------------------------------
    # Basit ve açıklanabilir olmalı; kara kutu skor yok.
    dti_limit: float = _THRESHOLDS["dtiLimit"]
    """Toplam borç / gelir üst sınırı."""
    installment_to_income_limit: float = _THRESHOLDS["installmentToIncomeLimit"]
    """Yeni taksit / gelir üst sınırı."""
    savings_rate: float = _THRESHOLDS["savingsRate"]
    """Birikim planında nefes payının kenara konan oranı."""

    # --- Görsel analiz sağlayıcısı (Kişi 3 + Kişi 2) ---------------------
    vlm_provider: Literal["mock", "vllm", "gemini"] = "mock"
    """mock  : hiçbir dış çağrı yok, contracts/test-cases senaryoları döner
    vllm  : bankanın on-prem modeli — hedef mimari
    gemini: geçici gerçek model. Görselleri banka DIŞINA gönderir; yalnızca
            demo fotoğraflarıyla kullanın."""

    vlm_base_url: str = ""
    vlm_model: str = "qwen2.5-vl-7b-instruct"
    vlm_api_key: str = ""
    vlm_timeout_seconds: float = 30.0
    vlm_temperature: float = 0.1
    """Tahmin tutarlılığı yaratıcılıktan önemli."""
    vlm_max_tokens: int = 1536
    """Yapılandırılmış çıktı için ayrılan token. Restoran şeması en uzun yanıtı
    üretiyor (13 alan + ipucu listesi); 512 token yanıtı ortasından kesiyordu.
    Gemini'nin "thinking" modellerinde düşünme token'ları da bu bütçeden düşer —
    bkz. gemini_thinking_budget."""
    vlm_max_image_edge: int = 1024
    """Görselin uzun kenarı bu piksele indirilir — latency için."""
    vlm_structured_output: Literal["guided_json", "json_object", "none"] = "guided_json"
    """Sunucu guided decoding desteklemiyorsa 'json_object' veya 'none' yapın."""

    # --- Sohbet metni üretimi (Kişi 3) -----------------------------------
    text_provider: Literal["template", "vllm", "gemini"] = "template"
    """template: kural motorunun kalıp metinleri — dış çağrı yok, deterministik (varsayılan).
    vllm    : on-prem sohbet modeli (GPT-OSS) — hedef mimari.
    gemini  : geçici gerçek model; metin banka DIŞINA gider.

    Sağlayıcı ne olursa olsun tutarlar ve karar kural motorundan gelir; model
    yalnızca ifadeyi yazar (bkz. services/composer.py)."""

    text_base_url: str = ""
    text_model: str = "gpt-oss-120b"
    text_api_key: str = ""
    text_timeout_seconds: float = 8.0
    """Sohbet yanıtı beklemede kalmasın; süre dolarsa kalıp metne düşülür."""
    text_temperature: float = 0.6
    """Görsel analizin aksine burada biraz çeşitlilik isteniyor."""
    text_max_tokens: int = 800
    """Düşünme token'ları da bu bütçeden düşüyor (bkz. gemini_thinking_budget)."""

    # --- Niyet tespiti ----------------------------------------------------
    intent_provider: Literal["rule", "vllm", "gemini"] = "rule"
    """rule  : yalnızca anahtar kelime motoru — dış çağrı yok (varsayılan).
    vllm  : on-prem sohbet modeli — hedef mimari.
    gemini: geçici gerçek model; kullanıcı mesajı banka DIŞINA gider.

    Model seçilse bile kural motoru ÖNCE çalışır; model yalnızca kural
    eşleşmediğinde çağrılır (bkz. services/intent_classifier.py). Böylece
    güvenlik, kumar, küfür gibi kritik niyetler sözlükten gelmeye devam eder."""

    intent_timeout_seconds: float = 4.0
    """Niyet tespiti sohbetin önünde duruyor: yavaş yanıt beklemektense
    niyetsiz devam etmek daha iyi. Metin üretiminden kısa tutuldu."""

    # --- Gemini (geçici) --------------------------------------------------
    gemini_api_key: str = ""
    gemini_model: str = "gemini-flash-latest"
    gemini_thinking_budget: int = 0
    """Gemini 2.5+ modelleri varsayılan olarak "düşünür" ve o token'lar
    maxOutputTokens'tan düşer. 300 token bütçeyle 288'i düşünmeye gidip yanıta
    8 token kalıyordu: JSON yarıda kesilip her çağrı kalıp metne düşüyordu.
    Bu iki iş de (şema doğrultusunda JSON üretmek, hazır gerçekleri yeniden
    yazmak) muhakeme istemiyor; 0 = kapalı. -1 modele bırakır."""
    gemini_base_url: str = "https://generativelanguage.googleapis.com"

    # --- İzleyici (demo/geliştirme) ---------------------------------------
    trace_enabled: bool = True
    """Sohbet yanıtına tur izi eklenir mi (bkz. services/trace.py).

    Prototip/demo için açık: sunumda ajanın durumu ve modele giden istem
    arayüzün kenar rayından görülüyor. İz kullanıcının yazdığı metni ve
    modele giden istemi içerir — gerçek müşteriye açılan bir kurulumda
    TRACE_ENABLED=false yapın."""

    # --- Erişim koruması --------------------------------------------------
    app_access_token: str = ""
    """Tanımlıysa /api/* çağrıları bu token'ı ister. Gizlilik için değil, model
    kotasını korumak için: korumasız bir analiz endpoint'i herkesin bedava
    VLM proxy'si olur. Boşsa koruma kapalıdır (yerel geliştirme)."""

    # --- Oturum deposu ----------------------------------------------------
    redis_url: str = ""
    """Boşsa oturumlar bellekte tutulur (tek süreç). Serverless dağıtımda
    (Vercel) zorunlu: her istek farklı instance'a düşebilir."""

    session_store_path: str = ".sessions.json"
    """REDIS_URL yokken oturumların yazıldığı dosya. Boşsa bellekte tutulur.

    Varsayılanın DOSYA olmasının sebebi geliştirme sunucusu: `uvicorn --reload`
    her `.py` kaydında süreci yeniden başlatıyor ve bellek içi sözlük siliniyor.
    Kullanıcı fotoğrafı gönderiyor, biri kodu kaydediyor, bir sonraki mesajda
    oturum "bulunamadı" oluyor ve asistan az önce aldığı fotoğrafı yeniden
    istiyor. Canlı kayıtların HEPSİNDE bu iz var: sessionId sabit kalıyor ama
    sessionKind ikinci turda None'a düşüyor
    (bkz. logs/limitini-sohbet-20260821-1412.json).

    Testler bunu `SESSION_STORE_PATH=""` ile kapatır: paketin diske oturum
    yazmasına gerek yok, tek süreçte koşuyor."""

    # --- Emsal fiyat araması (SerpAPI) -------------------------------------
    serpapi_api_key: str = ""
    """Boşsa ürün VE araç fiyatı canlı aranmaz; statik tablolara düşülür.

    DİKKAT: Bu, çalışma anında banka DIŞINA yapılan bir çağrıdır.

    Başlangıçta yalnızca ürün kolu vardı; gerekçe "araçta satılan model sayısı
    sınırlı olduğu için tablo önceden üretilebiliyor" idi. Canlı kayıt
    (logs/limitini-sohbet-20260821-1209.json) bu gerekçeyi çürüttü: araç
    evreni model değil, model × MODEL YILI. Tek satıra katlanmış "Mercedes-Benz
    B" 2005-2018 arası bütün kasaları kapsıyor ve 2017 model bir araca %40
    düşük fiyat veriyor. Araç kolu da bu yüzden canlı arıyor
    (bkz. price_service.resolve).

    Giden veri YALNIZCA metin sorgusudur ("Mercedes-Benz B Serisi 2017 model
    ikinci el fiyatları"); fotoğraf gönderilmez."""
    serpapi_lens_enabled: bool = True
    """Görsel arama (Google Lens) açık mı.

    Açıkken fotoğraf SerpAPI'ye YÜKLENİR ve tersine görsel aramayla AYNI ürünün
    ilanları bulunur. Metin sorgusu "benzer ürünler"in fiyatını veriyor, bu ise
    ürünün kendisininkini: ölçümde BOA BA0354 metinle 800-1.766 TL, Lens'le
    ilanın kendisi (1.500 TL) bulundu.

    Gizlilik: fotoğraf zaten her turda Gemini'ye gidiyor (bkz. gemini_client);
    bu, görselin gittiği İKİNCİ sağlayıcı demek. Herkese açık bir URL'de
    barındırma YOK — SerpAPI'ye yüklenir, dönen kimlik 10 dakikada düşer.
    Kapatmak için SERPAPI_LENS_ENABLED=false; o zaman metin sorgusuna düşülür."""
    serpapi_lens_min_results: int = 3
    """Tam eşleşmede daha az ilan yeterli: bunlar AYNI ürünün farklı satıcıları,
    "benzer ürün" değil. Metin aramasındaki 5 eşiği burada gereksiz katı."""
    serpapi_base_url: str = "https://serpapi.com"
    serpapi_timeout_seconds: float = 8.0
    serpapi_country: str = "tr"
    serpapi_language: str = "tr"
    serpapi_min_results: int = 5
    """Aralık üretmek için gereken en az ilan sayısı. Altında kalırsa emsal
    güvenilmez sayılır ve fiyat kullanıcıya sorulur — az sayıda ilandan
    persentil çıkarmak uydurmaktır."""
    serpapi_vehicle_min_results: int = 4
    """Araç kolunun eşiği. Ürününkinden düşük olması bilinçli: Google Shopping
    tek sayfada 60 kart döndürüyor, organik arama 20 sonuç ve bunların ancak
    yarısı ilan sitesi. Buna karşılık her fiyat noktası daha bilgili — örneklem
    "benzer ürünler" değil, AYNI marka + model + model yılının ilanları."""
    serpapi_cache_size: int = 256
    """Aynı sorgu tekrar aranmaz. Demo aynı fotoğrafları defalarca yüklüyor;
    önbellek olmadan her tekrar ücretli bir çağrı demek."""

    # --- Fiyat verisi ------------------------------------------------------
    vehicle_price_table_path: str = "contracts/price-data/vehicle_prices.json"
    """Önceden üretilmiş araç fiyat tablosu (repo köküne göre). Boş/yok ise
    koddaki küçük tablo kullanılır. Üretim: backend/scripts/fiyat_tablosu_uret.py
    — web-search'lü Gemini'yle TEK SEFER çalışır, çalışma anında dış çağrı yok."""

    # --- Upload / API ----------------------------------------------------
    max_upload_mb: int = 10
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    @field_validator("*", mode="before")
    @classmethod
    def _strip(cls, v):
        """Ortam değişkenlerine sızan boşluk/satır sonunu temizler.

        `echo "$X" | vercel env add` değere \n ekler. Bunun iki farklı yerde
        canını yaktığını gördük: anahtar sessizce reddedildi, model adı da
        URL'i bozdu (httpx.InvalidURL). Tek tek alan saymak yerine tüm metin
        ayarlarında temizliyoruz.
        """
        return v.strip() if isinstance(v, str) else v

    @property
    def uses_real_model(self) -> bool:
        return self.vlm_provider != "mock"

    @property
    def loan_annual_rate(self) -> float:
        """Bilgilendirme amaçlı basit yıllık oran (aylık x 12)."""
        return self.loan_monthly_rate * 12


@lru_cache
def get_settings() -> Settings:
    return Settings()
