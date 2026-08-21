"""Araç analizi modelleri.

contracts/vehicle-analysis.schema.json dosyasının birebir Python karşılığı.
Şema değişirse burası ve frontend/src/types/contract.ts birlikte güncellenir.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, computed_field, model_validator

from app.models.decision import DecisionModel


class Confidence(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class VehicleCategory(str, Enum):
    SEDAN = "sedan"
    SUV = "suv"
    HATCHBACK = "hatchback"
    STATION_WAGON = "station_wagon"
    PICKUP = "pickup"
    COUPE = "coupe"
    VAN = "van"
    UNKNOWN = "unknown"


class ClarificationField(str, Enum):
    BRAND = "brand"
    MODEL = "model"
    YEAR = "year"
    """Orchestrator'ın kendi sorusu. Model yılı 2. el fiyatının EN belirleyici
    girdisi: aynı model 10 yıl satılır ve fiyatı 3 katına kadar açılır. VLM
    yılı kasadan çıkarabiliyorsa `modelYear` dolu gelir ve bu soru sorulmaz."""
    CONDITION = "condition"
    PRICE = "price"
    """Orchestrator'ın kendi sorusu (CONDITION gibi): elimizde bu modelin fiyatı
    yoksa uydurmak yerine kullanıcıdan istenir. VLM bu alanı kullanmaz."""


class PriceBasis(str, Enum):
    """Fiyat aralığının nereden geldiği — kullanıcıya nasıl sunulacağını belirler."""

    MARKET = "market"
    """Bugünün ilanlarından, marka+model+YIL için canlı aranmış aralık. Elimizdeki
    en iyi dayanak: tablodan farkı, tek bir model yılına ait olması."""
    MODEL = "model"
    """Bu marka+model için gerçek veri var ama YIL BİLGİSİZ: tablodaki satır
    modelin tüm üretim yıllarını tek banda katlar. Gösterilebilir, tutar yine
    kullanıcıya doğrulatılır (bkz. needs_confirmation)."""
    BRAND = "brand"
    """Model tabloda yok ama MARKANIN gerçek ilan dağılımı var. Gösterilebilir —
    uydurma değil — ama model belirsiz olduğu için fiyat yine kullanıcıya
    doğrulatılır: "bir Tofaş" çok geniş bir aralık."""
    CATEGORY = "category"
    """Yalnızca gövde tipinden kaba tahmin. Bu aracın fiyatı DEĞİLDİR; bilgi gibi
    sunulmaz, olsa olsa kullanıcıya sorarken ipucu olur."""


#: 2. el bandının kabul edilebilir en geniş hâli (üst / alt).
#:
#: Tablo bantlarının medyanı 1,35 kat; 2 katın üstünde 267 banttan 18'i var ve
#: hepsi aynı sebepten geniş — üretici script'i yeterli örneklem bulamayınca
#: 3-8 yaş penceresini bırakıp modelin BÜTÜN yıllarını (1950-2026) tek banda
#: katlıyor. Eşik oraya, kural ile istisnanın ayrıldığı yere konuldu: 1,5'te
#: tablonun üçte biri elenirdi, 2,5'te asıl sorunlu bantlar (BMW 7 Serisi
#: 2,75; Mercedes S 2,51; Audi A6 2,46) geçerdi.
_MAX_KABUL_EDILIR_YAYILIM = 2.0


class VehicleCondition(str, Enum):
    NEW = "new"
    USED = "used"


class VehicleAnalysis(BaseModel):
    """VLM'in döndürdüğü tek çıktı — serbest metin yok."""

    brand: str | None = None
    model: str | None = None
    modelYear: int | None = None
    """Kasadan/makyajdan okunan model yılı. 2. el fiyatının en belirleyici
    girdisi; None ise orchestrator kullanıcıya sorar (ClarificationField.YEAR)."""
    vehicleCategory: VehicleCategory = VehicleCategory.UNKNOWN
    confidence: Confidence = Confidence.LOW
    needsClarification: bool = True
    clarificationField: ClarificationField | None = None
    clarificationQuestion: str | None = None

    @model_validator(mode="after")
    def _clarification_fields_consistent(self) -> "VehicleAnalysis":
        """Şemadaki allOf kuralı: clarification alanları tutarlı olmalı."""
        if self.needsClarification:
            if self.clarificationField is None or not self.clarificationQuestion:
                raise ValueError(
                    "needsClarification=true ise clarificationField ve "
                    "clarificationQuestion dolu olmalı."
                )
        else:
            if self.clarificationField is not None or self.clarificationQuestion:
                raise ValueError(
                    "needsClarification=false ise clarification alanları null olmalı."
                )
        return self


class PriceRange(BaseModel):
    """Mock fiyat aralığı. Tek değer değil aralık — halüsinasyon yönetimi gereği."""

    newMin: float | None = None
    newMax: float | None = None
    usedMin: float | None = None
    usedMax: float | None = None
    currency: str = "TRY"
    source: str = "mock"
    basis: PriceBasis = PriceBasis.CATEGORY
    """Aralığın dayanağı. CATEGORY ise bu aracın fiyatı değil, gövde tipi ipucudur."""
    productionEndedYear: int | None = None
    """Üretimin bittiği yıl. Doluysa sıfır fiyatı yoktur; sıfır/2. el sorusu sorulmaz."""
    modelYear: int | None = None
    """Aralığın hangi model yılına ait olduğu. MARKET dayanağında dolu; tablo
    satırlarında None çünkü tablo yılları ayırmaz."""
    sampleSize: int | None = None
    """Aralığın türetildiği ilan sayısı (MARKET). İzleyici ve kart bunu yazar:
    "6 ilan" ile "600 ilan" aynı güvenle sunulmamalı."""
    query: str | None = None
    """Emsal aramasında kullanılan sorgu — panelde "neye baktık"ın cevabı."""

    @property
    def has_new(self) -> bool:
        return self.newMin is not None and self.newMax is not None

    @property
    def has_used(self) -> bool:
        return self.usedMin is not None and self.usedMax is not None

    @property
    def used_spread(self) -> float | None:
        """2. el bandının genişliği: üst / alt. 1.5 = "üst sınır altın 1,5 katı"."""
        if not self.has_used or not self.usedMin:
            return None
        return self.usedMax / self.usedMin

    @property
    def is_too_wide(self) -> bool:
        """Band o kadar geniş ki bir çıpa olarak bilgi taşımıyor mu?

        Genişlik dayanaktan bağımsız bir kalite ölçüsü: "BMW 7 Serisi 890.000 –
        2.450.000 TL" gerçek ilan verisidir ama kullanıcıya hiçbir şey
        söylemez — o bant 2005 model de 2020 model de içerdiği için üst sınır
        altın 2,75 katı. Tabloda 2 kattan geniş 18 bant var ve hepsinin sebebi
        aynı: satır modelin bütün üretim yıllarını tek banda katlıyor
        (bkz. `needs_confirmation`).

        `MARKET` bu denetimin DIŞINDA: o bant zaten tek bir model yılına ait,
        genişse gerçekten o yılın piyasası geniştir ve daraltmak bilgi saklamak
        olur.
        """
        if self.basis is PriceBasis.MARKET:
            return False
        yayilim = self.used_spread
        return yayilim is not None and yayilim > _MAX_KABUL_EDILIR_YAYILIM

    @computed_field
    @property
    def trustworthy(self) -> bool:
        """Kullanıcıya "bu aracın fiyatı" diye gösterilebilir mi?

        İki koşul: dayanak gerçek veriye dayanmalı VE bant bir çıpa olacak
        kadar dar olmalı. Genişlik denetimi olmadan gerçek-ama-işe-yaramaz
        bantlar kesin bilgi gibi sunuluyordu. Geniş bant tamamen atılmaz;
        fiyat sorusunun yanında "kabaca şu bandda" ipucu olarak kalır
        (bkz. conversation.build_vehicle_price_question).

        Zarfa YAZILIR (computed_field): kart aynı kuralı `basis` listesinden
        yeniden türetiyordu ve genişlik denetimi eklenince iki taraf ayrışırdı.
        Kural tek yerde.
        """
        if self.basis not in (PriceBasis.MARKET, PriceBasis.MODEL, PriceBasis.BRAND):
            return False
        return not self.is_too_wide

    @property
    def is_trustworthy(self) -> bool:
        """`trustworthy`nin Python tarafındaki adı — çağrı yerleri bunu kullanır."""
        return self.trustworthy

    def anchor_for(self, condition: "VehicleCondition | None") -> float | None:
        """Hesabın yürüyeceği tek rakam: emsal bandının ortası.

        Bant iki uçlu, kredi hesabı tek sayı istiyor; ortası ikisinin arasındaki
        en dürüst seçim. Aynı formül arayüzdeki kredi kartında da var
        (LoanSimulatorCard) — iki taraf ayrışmasın diye kural burada.

        Sıfır seçiliyse sıfır bandından okunur: iki bant da varken 2. el
        ortasından taksit hesaplamak sıfır araca yanlış rakam yazar.

        **Yalnızca `MARKET`.** Çıpa, "bu aracın fiyatı" diye kullanılacak bir
        rakam; o iddiayı taşıyabilen tek dayanak marka + model + MODEL YILI ile
        yapılmış emsal ilan araması. Diğerleri bu aracı değil bir kümeyi
        anlatıyor ve ortalarını almak 1209 kaydındaki hatanın ta kendisi olur:

        - `MODEL`: tablo satırı modelin bütün üretim yıllarını tek banda
          katlıyor. 2017 B-Class'a 2005-2018 bandının ortası yazılırsa
          1.500.000 TL'lik araç yine 885.500 TL'den hesaplanır.
        - `BRAND`: model belirsiz — "bir Tofaş"ın ortası diye bir şey yok.
        - `CATEGORY`: gövde tipi tahmini; bu aracın fiyatı hiç değil.

        Bu üçünde None döner ve fiyat kullanıcıya sorulur — orada soru hâlâ tek
        doğru davranış.

        `MARKET` bile MODEL YILI olmadan çıpa vermez. Emsal sorgusu yıl alanı
        boşken marka + modelle kuruluyor ve dönen bant modelin bütün yıllarını
        kapsıyor — kaynağı ilan olsa da bilgi değeri tablo satırıyla aynı.
        Yıl bilinmiyorsa akış zaten önce onu soruyor (`vehicle_next_step`).
        """
        if self.basis is not PriceBasis.MARKET or not self.is_trustworthy:
            return None
        if self.modelYear is None:
            return None
        if condition is VehicleCondition.NEW and self.has_new:
            return (self.newMin + self.newMax) / 2
        if self.has_used:
            return (self.usedMin + self.usedMax) / 2
        if self.has_new:
            return (self.newMin + self.newMax) / 2
        return None

    @property
    def anchor(self) -> float | None:
        """Seçim yapılmamışken kullanılacak çıpa (2. el önce)."""
        return self.anchor_for(None)

    @property
    def needs_confirmation(self) -> bool:
        """Tutar kullanıcıya sorulmalı mı? **Yalnızca elimizde çıpa yoksa.**

        Politikanın tek yeri burası; akış bunu okur (`flow.vehicle_next_step`).

        Bu kural iki kez ters yöne çevrildi; ikisinin de sebebi gerçek bir
        kayıt, o yüzden ikisi de burada duruyor.

        Önce `MODEL` eşleşmesi soruyu ATLIYORDU ve
        logs/limitini-sohbet-20260821-1209.json içinde 1.500.000 TL'lik bir 2017
        B-Class'a "720.000 – 1.051.000 TL" denip kredi o rakamdan kuruldu.
        Sebep tablonun kendisi: satır modelin bütün üretim yıllarını tek banda
        katlıyor. Karşılık olarak soru HER dayanakta soruldu.

        O da tersinden bozdu. logs/limitini-sohbet-20260821-1412.json: 2013 Jeep
        Wrangler, 5 gerçek ilandan 2.600.000 – 3.925.000 TL. Asistan bandı
        okuyup "baktığın aracın fiyatı ne kadar?" diye sordu. Fiyat tahmininin
        bütün amacı buydu; kullanıcıya sorunca geriye tahmin diye bir şey
        kalmıyor. Kullanıcı "fiyatı da o aralıkta" dediğinde de akış tıkandı,
        çünkü bekleyen soru bir SAYI bekliyordu.

        Bugünkü kural: bant çıpa olacak kadar sağlamsa (`is_trustworthy`) hesap
        `anchor` üzerinden yürür ve soru sorulmaz. 1209'daki tehlike sorunun
        kendisiyle değil, rakamın nasıl sunulduğuyla karşılanıyor — çıpa
        "tahmin" diye etiketlenir, kaç ilana dayandığı yazılır ve kullanıcı
        istediği anda kendi rakamını yazıp hesabı yeniletebilir
        (bkz. conversation.build_vehicle_anchor_note).

        Bant güvenilir değilse (kategori tahmini ya da çok geniş) çıpa yok:
        soru orada hâlâ tek doğru davranış.
        """
        return self.anchor is None

    @property
    def offers_both_conditions(self) -> bool:
        """Sıfır/2. el sorusunun anlamı var mı?"""
        return self.has_new and self.has_used


class VehicleAnalyzeResponse(BaseModel):
    """Frontend'in gördüğü zarf."""

    sessionId: str
    analysis: VehicleAnalysis
    price: PriceRange | None = None
    confirmedPrice: float | None = None
    """Kullanıcının doğruladığı araç fiyatı. Elimizde gerçek veri olmadığında
    kredi hesabı tahmin üzerinden değil, bu tutar üzerinden yapılır."""
    condition: VehicleCondition | None = None
    """Kullanıcının seçtiği sıfır/2. el tercihi. Arayüz kredi simülasyonunu
    bu tercihe göre fiyatlar; taşınmazsa 2. el varsayılıp yanlış tutar çıkıyordu."""
    message: str
    needsClarification: bool
    clarificationField: ClarificationField | None = None
    clarificationQuestion: str | None = None


class VehicleClarifyRequest(BaseModel):
    """Kullanıcının clarification sorusuna verdiği yanıt."""

    sessionId: str
    field: ClarificationField
    value: str = Field(min_length=1, max_length=100)


class VehicleEvaluateRequest(BaseModel):
    """Araç fiyatı ve peşinatla taşıt kredisi alabilirliği sorgusu."""

    sessionId: str | None = None
    profileId: str | None = None
    vehiclePrice: float = Field(gt=0)
    downPayment: float = Field(ge=0, default=0)


class VehicleEvaluateResponse(BaseModel):
    decision: DecisionModel
