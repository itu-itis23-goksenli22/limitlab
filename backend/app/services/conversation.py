"""Asistanın kullanıcıya gösterdiği Türkçe metinler.

Router'ı ince tutmak ve Kişi 3'ün "teklif sunum dili" çalışmasına tek bir yer
bırakmak için ayrıldı. Sorumlu bankacılık tonu burada korunur: kesin konuşma yok,
fiyatlar aralık olarak, borçlanmaya yönlendirme yok.
"""

from __future__ import annotations

from app.models.product import ProductAnalysis, ProductPriceBasis, ProductPriceRange
from app.models.vehicle import PriceBasis, PriceRange, VehicleAnalysis, VehicleCondition
from app.services.decision_service import AffordabilityDecision, OfferType

CONDITION_QUESTION = "Sıfır mı, ikinci el mi düşünüyorsun?"


def address(name: str | None, sentence: str) -> str:
    """Cümleyi kullanıcının adıyla açar: "Zeynep, bu alışverişi rahatlıkla yapabilirsin."

    Ad yoksa cümle olduğu gibi döner — kalıp metinler personasız da çalışmalı.
    Türkçe küçültme elle yapılıyor: Python'un `"İ".lower()` çağrısı birleşik
    noktalı "i̇" üretiyor, `"I".lower()` da "ı" yerine "i" veriyor.

    Yalnızca kendi yazdığımız cümlelerde kullanılır: baş harfi küçülttüğü için
    özel adla açılan metinlerde ("Nike Air Force 1 olarak tanıdım") kullanılmaz.
    """
    if not name:
        return sentence
    if not sentence:
        return name
    ilk, kalan = sentence[0], sentence[1:]
    kucuk = {"I": "ı", "İ": "i"}.get(ilk, ilk.lower())
    return f"{name}, {kucuk}{kalan}"


def format_try(amount: float | None) -> str:
    if amount is None:
        return "-"
    return f"{amount:,.0f} TL".replace(",", ".")


def format_range(low: float | None, high: float | None) -> str:
    if low is None or high is None:
        return "-"
    return f"{format_try(low)} – {format_try(high)}"


def _genislik_sebebi(price: PriceRange, analysis: VehicleAnalysis) -> str:
    """Bandın neden geniş olduğunu dayanağına göre söyler.

    İki sebep birbirine karıştırılmamalı: MODEL bandı tek bir modelin bütün
    üretim YILLARINI katlıyor, BRAND bandı ise markanın bütün MODELLERİNİ.
    Tek bir cümleyle ikisini birden anlatmak yanlış sebep söylemek olurdu.
    """
    if price.basis is PriceBasis.BRAND:
        marka = analysis.brand or "markanın"
        return f"{marka} ilanlarının tamamını, bütün modelleri birden kapsıyor"
    return "modelin bütün üretim yıllarını kapsıyor"


def build_analysis_message(analysis: VehicleAnalysis, price: PriceRange | None) -> str:
    """Fotoğraf analizinden sonra gösterilecek ilk mesaj."""
    if analysis.brand and analysis.model:
        # Yıl biliniyorsa başlıkta durur: aşağıdaki aralık o yılın ilanlarından
        # geliyor ve hangi araca ait olduğu görünmezse aralık "bir B-Class'ın
        # fiyatı" diye okunuyor.
        yil = f"{analysis.modelYear} " if analysis.modelYear else ""
        baslik = f"{yil}{analysis.brand} {analysis.model} olarak tahmin edildi."
    elif analysis.brand:
        baslik = f"{analysis.brand} marka bir araç olarak tahmin edildi."
    else:
        baslik = "Fotoğraftaki aracı net olarak tanıyamadım."

    if analysis.confidence.value == "medium":
        baslik += " Emin olmak için bir sorum var."
    elif analysis.confidence.value == "low":
        baslik += " Bu tahminden emin değilim."

    if price is None:
        return baslik

    # Gerçek veri VAR ama bant çıpa olamayacak kadar geniş. Burada "elimde
    # fiyat verisi yok" demek yalan olurdu — sayı duruyor, yalnızca o kadar
    # geniş ki tek başına bir şey söylemiyor. Aralığı saklamadan söylüyoruz.
    if price.is_too_wide and price.has_used:
        return (
            f"{baslik}\nElimdeki aralık {format_range(price.usedMin, price.usedMax)} — "
            f"bu araç için çok geniş, çünkü {_genislik_sebebi(price, analysis)}. "
            "Çıpa diye sunmak yerine fiyatı sana sorayım."
        )

    # Elimizde bu modelin fiyatı yoksa gövde tipi tahminini "bu aracın fiyatı"
    # diye sunmuyoruz — sıradaki adım zaten kullanıcıya sormak.
    if not price.is_trustworthy:
        return baslik + "\nBu model için elimde fiyat verisi yok; tahmin uydurmak istemiyorum."

    if price.basis is PriceBasis.BRAND:
        return (
            f"{baslik}\nBu modeli tabloda bulamadım; {analysis.brand} ilanlarının genel "
            f"aralığı {format_range(price.usedMin, price.usedMax)}. "
            "Model bazında değişebilir, o yüzden fiyatı senden alayım."
        )

    if price.basis is PriceBasis.MARKET:
        # Emsal aralığı hangi model yılına ait olduğunu SÖYLEYEREK sunulur.
        # Yıl yazılmazsa aralık yine "bir B-Class'ın fiyatı" gibi okunuyor —
        # düzeltilmeye çalışılan hatanın ta kendisi.
        kapsam = f"{price.modelYear} model, satıştaki" if price.modelYear else "Satıştaki"
        return (
            f"{baslik}\n{kapsam} {price.sampleSize} ilana göre 2. el aralığı: "
            f"{format_range(price.usedMin, price.usedMax)}.\n"
            + build_vehicle_anchor_note(price)
        )

    satirlar = [baslik]
    if price.has_new:
        satirlar.append(f"Sıfır fiyat aralığı: {format_range(price.newMin, price.newMax)}")
    elif price.productionEndedYear:
        satirlar.append(
            f"Bu model {price.productionEndedYear} yılında üretimden kalkmış, "
            "sıfırı bulunmuyor."
        )
    if price.has_used:
        satirlar.append(f"2. el fiyat aralığı: {format_range(price.usedMin, price.usedMax)}")
    satirlar.append(
        "Bu aralık modelin bütün yıllarını kapsıyor; model yılına göre değişir."
    )
    return "\n".join(satirlar)


def build_vehicle_price_question(analysis: VehicleAnalysis, price: PriceRange | None) -> str:
    """Fiyat her koşulda kullanıcıya doğrulatılır — ürün akışındaki kuralın aynısı.

    Aralığın dayanağı sorunun DİLİNİ belirler. Emsal ilanlardan gelen bir bandı
    "elimde veri yok" diye sunmak bilgiyi saklardı; kategori tahminini "şu
    bandda mı?" diye sunmak ise yanlış bir çıpayı onaylatırdı.
    """
    arac = " ".join(filter(None, [analysis.brand, analysis.model])) or "Bu araç"

    if price is not None and price.basis is PriceBasis.MARKET:
        return (
            f"İlanlar {format_range(price.usedMin, price.usedMax)} bandında. "
            "Baktığın aracın fiyatı ne kadar?"
        )

    if price is not None and price.is_trustworthy and price.has_used:
        return (
            f"{arac} ilanları genelde {format_range(price.usedMin, price.usedMax)} "
            "bandında ama bu aralık bütün model yıllarını kapsıyor — "
            "sen ne kadara bakıyorsun?"
        )

    # Gerçek veri var ama bant geniş: sayıyı ipucu olarak veriyoruz, "verim
    # yok" demiyoruz. İkisini ayırmazsak ya bilgiyi saklıyoruz ya da elimizde
    # olmayan bir kesinliği ima ediyoruz.
    if price is not None and price.is_too_wide and price.has_used:
        ipucu = format_range(price.usedMin, price.usedMax)
        return (
            f"{arac} için elimdeki aralık {ipucu} gibi çok geniş — "
            f"{_genislik_sebebi(price, analysis)}. Sen ne kadara bakıyorsun?"
        )

    if price is not None and price.has_used:
        ipucu = format_range(price.usedMin, price.usedMax)
        return (
            f"{arac} için elimde fiyat verisi yok. Benzer gövde tipindeki araçlar "
            f"kabaca {ipucu} bandında — sen ne kadara bakıyorsun?"
        )
    return f"{arac} için elimde fiyat verisi yok. Ne kadara bakıyorsun?"


def build_vehicle_anchor_note(
    price: PriceRange, condition: VehicleCondition | None = None
) -> str:
    """Hesabın hangi rakamdan yürüdüğünü söyler ve düzeltme kapısını açık bırakır.

    Fiyat sorusunun yerini bu cümle aldı. Soru, tahminin kendisini iptal
    ediyordu (bkz. `PriceRange.needs_confirmation`); ama rakamı sessizce
    kullanmak da 1209 kaydındaki hatanın tekrarı olurdu. İkisinin ortası:
    rakamı SÖYLE, neye dayandığını söyle, düzeltilebileceğini söyle.

    Kilometre/hasar uyarısı duruyor — kaybolmaması gereken şey oydu, soru değil.
    """
    cipa = price.anchor_for(condition)
    if cipa is None:
        return "Bu bir çıpa; kilometre ve hasar kaydı fiyatı değiştirir."

    dayanak = (
        f"{price.sampleSize} ilanın ortası"
        if price.basis is PriceBasis.MARKET and price.sampleSize
        else "bu bandın ortası"
    )
    return (
        f"Hesabı {format_try(cipa)} üzerinden yaptım ({dayanak}); kilometre ve "
        "hasar kaydı fiyatı değiştirir. Baktığın aracın fiyatı farklıysa yaz, "
        "hesabı ona göre yenileyeyim."
    )


def build_vehicle_price_updated_message(price: float) -> str:
    """Kullanıcı çıpayı kendi rakamıyla değiştirdiğinde."""
    return (
        f"{format_try(price)} olarak aldım; hesabı bu tutardan yeniledim."
    )


def build_vehicle_range_accepted_message(price: PriceRange, anchor: float) -> str:
    """Kullanıcı "fiyatı da o aralıkta" dediğinde.

    Canlı kayıtta (logs/limitini-sohbet-20260821-1412.json) bu cümle bekleyen
    fiyat sorusuna verilmiş bir yanıttı ama sayı içermediği için akış tıkandı ve
    kullanıcıdan yeniden fotoğraf istendi. Aralığı onaylamak geçerli bir yanıt:
    ortasını alıp hesabı yürütürüz.
    """
    return (
        f"Tamam, aralığın ortasını — {format_try(anchor)} — esas aldım. "
        "Kesin fiyatı öğrenirsen yaz, hesabı yenileyeyim."
    )


def build_vehicle_resume_message(session) -> str:
    """Araç oturumu açıkken kullanıcı yine araçtan söz etti: nerede kaldığımızı söyleriz.

    "Aracın fotoğrafını yükleyebilirsin" demek burada asistanı sağır gösteriyor —
    fotoğraf zaten yüklendi ve hesap ekranda duruyor.
    """
    a = session.analysis
    arac = " ".join(filter(None, [str(a.modelYear) if a.modelYear else "", a.brand, a.model]))
    baslik = f"{arac} üzerinden ilerliyoruz." if arac.strip() else "Aynı araç üzerinden ilerliyoruz."

    if session.confirmed_price is not None:
        return f"{baslik} Hesap {format_try(session.confirmed_price)} üzerinden kurulu."
    cipa = session.price.anchor_for(session.condition) if session.price else None
    if cipa is not None:
        return (
            f"{baslik} Hesabı {format_try(cipa)} üzerinden kurdum; "
            "başka bir rakam düşünüyorsan yaz, yenileyeyim."
        )
    return f"{baslik} Fiyatı yazarsan hesabı çıkarırım."


def build_resume_message() -> str:
    """Ürün/mekân oturumu açıkken aynı konu tekrar açıldı."""
    return "Aynı konu üzerinden ilerliyoruz — kaldığımız yerden devam edelim."


def build_session_expired_message() -> str:
    """İstemcinin taşıdığı oturum sunucuda yok: TTL doldu ya da süreç yenilendi.

    Sessizce sıfırdan başlamak kullanıcıya "beni duymadı" gibi görünüyor —
    canlı kayıtta (logs/limitini-sohbet-20260821-1412.json) fotoğrafını yükleyen
    kullanıcı "yükledim ya" demek zorunda kaldı. Sebebi söylemek, hatayı
    kullanıcının üstünde bırakmaktan iyi.
    """
    return (
        "Önceki sohbetin bağlamını kaybettim — fotoğrafı yeniden gönderirsen "
        "kaldığımız yerden devam ederiz."
    )


def build_condition_assumed_message() -> str:
    """Sıfır/2. el sorusuna seçim gelmedi: varsayım söylenir, soru düşer."""
    return (
        "Sıfır mı 2. el mi seçmedin, ben 2. el üzerinden ilerliyorum. "
        "Sıfır düşünüyorsan yazman yeterli."
    )


def build_price_rejected_message() -> str:
    """Kullanıcı önerilen fiyata "değil" dedi.

    "Tamam, düzeltelim" demek ve aynı rakamı yeniden sormak düzeltmek değildir;
    canlı kayıtta bu üç turluk bir döngü kurdu. Düzeltmenin tek yolu rakamı
    kullanıcıdan almak, o yüzden cümle doğrudan onu istiyor.
    """
    return "Tamam, o rakamı bırakalım — doğru fiyatı sen yazar mısın?"


def build_price_retry_message() -> str:
    """Fiyat soruldu ama gelen yanıtta rakam yok — soru yerinde duruyor.

    `build_loan_amount_retry_message`in ürün/araç karşılığı. Eskiden bu durum
    422 dönüyordu: sohbetin ortasında hata zarfı.
    """
    return "Tutarı rakamla yazarsan hesabı çıkarırım — örneğin 850.000."


def build_price_given_up_message() -> str:
    """Fiyat sorusu iki kez rakamsız yanıtlandı: soru düşer, sohbet kilitlenmez."""
    return (
        "Fiyatı sonra da konuşabiliriz; aklına bir rakam geldiğinde yazman yeterli. "
        "Bu arada limitini ya da taksit hesabını sorabilirsin."
    )


def build_vehicle_year_question(analysis: VehicleAnalysis) -> str:
    """Model yılı sorusu — fiyat aralığını en çok bu yanıt değiştirir."""
    arac = " ".join(filter(None, [analysis.brand, analysis.model])) or "Bu araç"
    return (
        f"{arac} kaç model? Fiyat en çok model yılına göre değişiyor, "
        "o yüzden aralığı yıla göre çıkarayım."
    )


def build_vehicle_year_updated_message(
    analysis: VehicleAnalysis, price: PriceRange | None
) -> str:
    """Kullanıcı yılı yazdıktan sonraki mesaj: yeni aralık hemen görünsün."""
    arac = " ".join(filter(None, [analysis.brand, analysis.model])) or "Araç"
    baslik = f"{analysis.modelYear} {arac} olarak aldım."
    if price is None or not price.is_trustworthy or not price.has_used:
        return baslik
    if price.basis is PriceBasis.MARKET:
        # Yıl gelince emsal bandı bu aracın bandına dönüşüyor, yani çıpa da
        # burada doğuyor: hesabın hangi rakamdan yürüdüğü aynı mesajda yazmalı.
        return (
            f"{baslik}\nSatıştaki {price.sampleSize} ilana göre 2. el aralığı: "
            f"{format_range(price.usedMin, price.usedMax)}.\n"
            + build_vehicle_anchor_note(price)
        )
    return (
        f"{baslik}\nO yıl için emsal ilan bulamadım; elimdeki genel aralık "
        f"{format_range(price.usedMin, price.usedMax)}."
    )


def build_condition_message(
    analysis: VehicleAnalysis, price: PriceRange, condition: VehicleCondition
) -> str:
    """Kullanıcı sıfır/2. el seçtikten sonraki mesaj."""
    if condition is VehicleCondition.NEW:
        aralik = format_range(price.newMin, price.newMax)
        etiket = "Sıfır"
    else:
        aralik = format_range(price.usedMin, price.usedMax)
        etiket = "2. el"

    arac = " ".join(filter(None, [analysis.brand, analysis.model])) or "Bu araç"
    return (
        f"{etiket} {arac} için tahmini aralık: {aralik}.\n"
        "Peşinat ve vadeyi seçersen taksitini hesaplayabilirim."
    )


def build_brand_updated_message(analysis: VehicleAnalysis) -> str:
    if analysis.model:
        return f"Teşekkürler — {analysis.brand} {analysis.model} olarak güncelledim."
    return f"Teşekkürler — {analysis.brand} olarak güncelledim."


# --- Senaryo A: ürün ---------------------------------------------------


def build_product_message(
    analysis: ProductAnalysis, price: ProductPriceRange | None = None
) -> str:
    """Ürün fotoğrafı analizinden sonraki ilk mesaj.

    Fiyat satırı `analysis.estimatedPrice*` alanından GELMEZ — o, modelin
    hafızasından çıkan tahmindir. Gösterilen aralık emsal ilanlara ya da statik
    segment tablosuna dayanır ve yalnızca dayanağı sağlamsa yazılır
    (`ProductPriceRange.is_trustworthy`). Araç akışındaki kuralın aynısı:
    "bir spor ayakkabının" aralığı, bu ayakkabının fiyatı diye sunulmaz.
    """
    if analysis.brand and analysis.productName:
        baslik = f"{analysis.brand} {analysis.productName} olarak tanıdım."
    elif analysis.brand:
        baslik = f"{analysis.brand} marka bir ürün olarak tanıdım."
    else:
        baslik = "Fotoğraftaki ürünü net olarak tanıyamadım."

    satirlar = [baslik]

    if analysis.attributes:
        # En fazla üç özellik: beş maddelik liste tek cümleyi okunmaz yapıyordu
        # ("hakiki deri malzeme, el yapımı dikişli taban, farklı renk seçenekleri,
        # geleneksel çarık / yemeni tasarımı, düz taban").
        satirlar.append("Gördüklerim: " + ", ".join(analysis.attributes[:3]) + ".")

    if price is None or not price.is_trustworthy:
        satirlar.append(
            "Bu ürün için elimde güvenilir bir fiyat yok; tahmin uydurmak istemiyorum."
        )
        return "\n".join(satirlar)

    if price.basis is ProductPriceBasis.EXACT:
        satirlar.append(
            f"Aynı ürünü satan {price.sampleSize} ilan buldum; fiyat aralığı: "
            f"{format_range(price.min, price.max)}."
        )
    elif price.basis is ProductPriceBasis.MARKET:
        satirlar.append(
            f"Satıştaki benzer {price.sampleSize} ilana göre fiyat aralığı: "
            f"{format_range(price.min, price.max)}."
        )
    else:
        satirlar.append(f"Tahmini fiyat aralığı: {format_range(price.min, price.max)}.")

    return "\n".join(satirlar)


def build_price_question(
    analysis: ProductAnalysis, price: ProductPriceRange | None = None
) -> str:
    """Fiyat her koşulda kullanıcıya doğrulatılır — halüsinasyon yönetimi.

    Aralık güvenilir değilse kullanıcıya "şu fiyat doğru mu?" DENMEZ: yanlış bir
    çıpayı onaylatmak hiç sormamaktan kötüdür. O durumda fiyatı kendisi yazar.
    """
    if price is None or not price.is_trustworthy:
        return "Bu ürünün fiyatını biliyor musun? Etiket fiyatını yazabilirsin."
    return f"{analysis.display_name} yaklaşık {format_try(price.point)}, doğru mu?"


#: Brief'in "ödeme çözümleri: hazır limit, taksit, kart avantajları vb." maddesi.
#: Gerçek kampanya verisi değildir — kategoriye göre tipik World kartı avantajı örneği;
#: sadece hazır limit/taksit teklifi varken gösterilir, ret durumunda borçlanmaya
#: yönlendirme olmasın diye eklenmez.
_RESTAURANT_CARD_PERKS: dict[str, str] = {
    "fine_dining": "World kartınla bu segmentte taksit kampanyaları öne çıkabilir; ekstrende güncel oranı görebilirsin.",
    "restaurant": "Restoran kategorisinde World kartıyla ekstra puan kazanımı olabilir.",
    "cafe": "Kafe kategorisinde World kartıyla ekstra puan kazanımı olabilir.",
    "bar": "Bu kategoride World kartıyla ekstra puan kazanımı olabilir.",
    "street_food": "Küçük tutarlı harcamalarda da World puanın birikmeye devam eder.",
}


def card_perk_line(venue_type) -> str | None:
    """Restoran akışı için kategoriye göre kısa kart avantajı metni."""
    return _RESTAURANT_CARD_PERKS.get(getattr(venue_type, "value", venue_type))


def build_decision_message(
    analysis: ProductAnalysis,
    decision: AffordabilityDecision,
    card_perk: str | None = None,
    name: str | None = None,
) -> str:
    """Alabilirlik değerlendirmesinin sohbet metni.

    Karar sohbetin en kişisel anı: "alabilirsin" ya da "alamazsın" cümlesi
    kullanıcının adıyla açılır (bkz. `address`).
    """
    satirlar = [address(name, decision.headline), ""]
    satirlar += [f"• {gerekce}" for gerekce in decision.reasons]
    if card_perk and any(
        o.type in (OfferType.READY_LIMIT, OfferType.INSTALLMENT) for o in decision.offers
    ):
        satirlar += ["", f"💳 {card_perk}"]
    return "\n".join(satirlar)


_OFFER_ACCEPT_MESSAGES = {
    OfferType.READY_LIMIT: (
        "Harika — hazır limitini bu alışveriş için kullanıma hazırladım. "
        "Onay adımını mobil uygulamadan tamamlayabilirsin."
    ),
    OfferType.LIMIT_INCREASE: (
        "Limit artırım talebini aldım. Onaylandığında sana bildirim göndereceğim."
    ),
    OfferType.INSTALLMENT: (
        "Taksitli ödeme tercihini kaydettim. Kasada kartını kullanman yeterli."
    ),
    OfferType.SAVINGS_PLAN: (
        "Birikim planını kurdum. Her ay otomatik aktarım yapacağım, dilediğinde durdurabilirsin."
    ),
}


def build_offer_accepted_message(offer_type: str, name: str | None = None) -> str:
    try:
        return address(name, _OFFER_ACCEPT_MESSAGES[OfferType(offer_type)])
    except ValueError:
        return address(name, "Tercihini kaydettim.")


def build_offer_rejected_message() -> str:
    """Reddedilen teklifte ısrar yok — sorumlu bankacılık."""
    return (
        "Anlaşıldı, bu teklifi kapatıyorum. Fikrin değişirse ya da başka bir ürüne "
        "bakmak istersen buradayım."
    )


# --- Senaryo B: restoran -----------------------------------------------

DISTRICT_QUESTION_TEMPLATE = "{semt}'desin gibi görünüyor — doğru mu?"


def build_restaurant_message(analysis, total: float | None) -> str:
    """Restoran fotoğrafı analizinden sonraki ilk mesaj."""
    if analysis.venueName and analysis.district:
        baslik = f"{analysis.venueName} — {analysis.district} olarak tanıdım."
    elif analysis.venueName:
        baslik = f"{analysis.venueName} olarak tanıdım."
    elif analysis.venueType.value != "unknown":
        tipler = {
            "restaurant": "Bir restoran",
            "cafe": "Bir kafe",
            "bar": "Bir bar",
            "street_food": "Ayaküstü bir mekân",
            "fine_dining": "Üst segment bir restoran",
        }
        baslik = f"{tipler.get(analysis.venueType.value, 'Bir mekân')} gibi görünüyor."
    else:
        baslik = "Fotoğraftaki mekânı net olarak tanıyamadım."

    satirlar = [baslik]

    if analysis.clues:
        satirlar.append("Baktıklarım: " + ", ".join(analysis.clues) + ".")

    if analysis.perPersonMin is not None and analysis.perPersonMax is not None:
        satirlar.append(
            "Kişi başı tahmini: "
            f"{format_range(analysis.perPersonMin, analysis.perPersonMax)}."
        )

    if analysis.peopleCount and total is not None:
        satirlar.append(
            f"{analysis.peopleCount} kişi için toplam yaklaşık {format_try(total)}."
        )

    return "\n".join(satirlar)


def build_bill_question(analysis, total: float | None) -> str:
    """Hesap her koşulda kullanıcıya doğrulatılır."""
    if total is None:
        return "Hesap yaklaşık ne kadar tuttu? Rakamı yazabilirsin."
    return f"Toplam yaklaşık {format_try(total)}, doğru mu?"


# --- Alışverişten uzaklaşan mesajlar -----------------------------------
#
# Brief'in sorumlu bankacılık kuralı yalnızca "olumsuz kararı dürüstçe söyle"
# değil; asistanın kullanıcıyı harcamaya İTMEMESİ de gerekiyor. Eskiden
# eşleşmeyen her mesaj "ne almak istediğini yazabilirsin"e düşüyordu, yani
# almak istemediğini söyleyen kullanıcı bile alışverişe davet ediliyordu.


def build_financial_stress_message(profile) -> str:
    """Kullanıcı parasal zorluk anlattığında verilecek yanıt.

    Kural: bu mesaja ürün/araç/mekân önerisiyle karşılık verilmez. Fotoğraf
    istenmez. Bunun yerine mevcut tablo gösterilir ve borç büyütmeyen seçenekler
    sunulur.
    """
    return address(
        profile.first_name,
        "sana bir şey satmaya çalışmıyorum, tam tersi.\n"
        f"Şu an aylık {format_try(profile.monthly_income)} gelire karşılık "
        f"{format_try(profile.monthly_expenses)} gider ve "
        f"{format_try(profile.existing_monthly_debt)} taksit var; ay sonunda "
        f"{format_try(profile.disposable_income)} kalıyor.\n"
        "İstersen taksitlerine birlikte bakarız; alışveriş konuşmak zorunda değiliz.",
    )


def build_pushback_message() -> str:
    """Kullanıcı asistanın kendisinden şikâyetçiyse: savunma değil, geri çekilme."""
    return (
        "Haklısın, öyle görünmüş olabilir. Bir şey almak zorunda değilsin — "
        "istersen sadece bütçene bakarız, istersen burada bırakırız."
    )


def build_decline_message() -> str:
    """Kullanıcı almak istemediğini söyledi: ısrar yok."""
    return (
        "Tamam, ısrar etmiyorum. İstersen bütçene bakarız, istemezsen de buradayım."
    )


def build_profanity_message() -> str:
    """Mesajda küfür/hakaret varsa.

    Kural: aynı dille karşılık verilmez, ahlak dersi verilmez, sohbet
    kapatılmaz. Bir cümlelik sınır + devam etme daveti. Kullanıcı kızgınsa
    sebebini duymak, onu susturmaktan daha iyi bir bankacılık davranışı.
    """
    return (
        "Kızdıysan anlarım ama bu dille ilerlemeyelim. "
        "Bir aksilik olduysa yaz, düzeltmeye çalışayım."
    )


# --- Alışverişin dışına çıkan, ama yanıtı olan niyetler ----------------


def build_security_concern_message() -> str:
    """Kart/hesap güvenliği. Sohbet devam ettirilmez, doğru kanala yönlendirilir.

    Prototip gerçek bir işlem yapamaz; yapabiliyormuş gibi davranmak burada en
    tehlikeli hata olurdu. Telefon numarası da uydurulmaz.
    """
    return (
        "Bu bir güvenlik konusu, benim halledebileceğim bir şey değil ve beklemeye gelmez.\n"
        "Kartını uygulamanın kart ayarlarından hemen kapat, sonra müşteri hizmetleri "
        "hattından işlem itirazını başlat.\n"
        "Burada yazdıkların bir işlem başlatmaz."
    )


def build_agent_request_message() -> str:
    """Kullanıcı insan istiyor. Oyalamak yerine sınırı söyler."""
    return (
        "Seni buradan bir temsilciye bağlayamıyorum; ben yalnızca harcama planlaması "
        "yapıyorum. Uygulamadaki müşteri hizmetlerinden ya da şubeden gerçek bir "
        "kişiye ulaşabilirsin."
    )


#: İşlem talebinin türüne göre: nasıl anılacağı ve uygulamada nereye bakılacağı.
#: Yer adları uydurulmuyor; güvenlik metnindeki ("kart ayarları") ile aynı dil.
#: Talep adı CÜMLE BAŞI hâliyle yazılı: `str.capitalize()` Türkçede "iptal"i
#: "Iptal" yapıyor, noktalı İ'yi kaybediyor.
_ACTION_COPY: dict[str, tuple[str, str]] = {
    "iptal": ("İptal talebini", "işlemlerim"),
    "kapatma": ("Kapatma talebini", "kart ayarları"),
    "transfer": ("Para transferi talebini", "para transferi"),
}


def build_action_request_message(kind: str | None = None) -> str:
    """Kullanıcı bir işlem yapılmasını istedi; asistanın yetkisi yok.

    Üç şey aynı anda söylenmeli, sırası da önemli: (1) talebin ANLAŞILDIĞI —
    yoksa cümle kalıp bir ret gibi okunuyor, (2) yetkinin olmadığı, (3) işin
    gerçekten nerede yapılacağı. Üçüncüsü olmadan kullanıcı aynı şeyi tekrar
    yazıyor; canlı kayıtta iptal isteği dört kez tekrarlandı
    (logs/limitini-sohbet-20260821-1451.json).

    Son satır kasıtlı: iptal isteyen kullanıcı bir işlemin başlamış olmasından
    korkuyor. Sohbetin hiçbir şey başlatmadığını söylemek asıl endişeyi
    karşılıyor.
    """
    ad, yer = _ACTION_COPY.get(kind or "", ("Talebini", "işlemlerim"))
    return (
        f"{ad} anladım ama bunu buradan yapamam — ben harcama ve bütçe "
        "tarafındayım, işlem yetkim yok.\n"
        f"Uygulamadaki {yer} bölümünden kendin yapabilir ya da müşteri hizmetleri "
        "hattından yetkili birine iletebilirsin.\n"
        "Burada yazdıkların bir işlem başlatmaz; ortada tamamlanmış bir işlem yok."
    )


def build_gambling_message() -> str:
    """Kumar finanse edilmez. Ret açık, dil yargılayıcı değil."""
    return (
        "Bahis ya da kumar harcaması için planlama yapmıyorum — seni yargıladığım "
        "için değil.\n"
        "Zorlandığını düşünüyorsan Yeşilay'ın YEDAM merkezi ücretsiz destek veriyor. "
        "Bütçene bakmak istersen buradayım."
    )


def build_debt_help_message(profile) -> str:
    """Somut borç talebi: mevcut tablo + dürüst sınır.

    Yapılandırma gerçek bir başvuru; prototip başvuru açamaz. Söz vermek yerine
    elimizdeki tabloyu gösterir.
    """
    return address(
        profile.first_name,
        f"şu an aylık {format_try(profile.existing_monthly_debt)} taksit yükün var; "
        f"gelirin {format_try(profile.monthly_income)}, ay sonunda "
        f"{format_try(profile.disposable_income)} kalıyor.\n"
        "Yapılandırma gerçek bir başvuru gerektiriyor, onu buradan başlatamam — "
        "uygulamadaki başvuru adımlarından ilerleyebilirsin.\n"
        "Bir tutar ve vade söyle, aylık ne ödeyeceğini birlikte görelim.",
    )


#: Kredi akışının bekleyen sorusu. Metnin İÇİNDE değil, `clarificationQuestion`
#: alanında taşınır: düz yanıtın gövdesine gömülen soruyu metin üretici kendi
#: `question` alanına ayırıyor ve soru arayüze hiç ulaşmıyordu (bkz. composer 6. kural).
LOAN_AMOUNT_QUESTION = "Ne kadarlık bir tutar düşünüyorsun? Rakamı yazman yeterli."


def build_loan_amount_message() -> str:
    """Kredi sorusunda tutar yoksa söylenen cümle; soru ayrı alanda gider."""
    return "Kredi tutarını senin için hesaplayabilirim."


def build_loan_amount_retry_message() -> str:
    """Tutar soruldu ama gelen yanıtta rakam yok.

    "Bu konuda yardımcı olamam" demek burada yanlış: bir cümle önce hesaplamayı
    biz teklif ettik. Soru yerinde duruyor, yalnızca biçim hatırlatılıyor.
    """
    return "Tutarı rakamla yazarsan hesabı hemen çıkarırım — örneğin 25.000."


def build_loan_amount_too_small_message(minimum: float) -> str:
    """Rakam geldi ama kredi tutarı sayılmayacak kadar küçük.

    Ayrı metin: "rakamla yazar mısın?" demek burada kullanıcıyı yanıltır,
    rakamı zaten yazmıştır.
    """
    return (
        f"Kredi hesabını en az {format_try(minimum)} tutarından çıkarabiliyorum. "
        "Daha küçük bir harcamayı konuşmak istersen fotoğrafını gönderebilirsin."
    )


def build_loan_amount_given_up_message() -> str:
    """Tutar sorusu iki kez rakamsız yanıtlandı: soru düşer, sohbet kilitlenmez."""
    return (
        "Kredi tutarını sonra da konuşabiliriz — aklına bir rakam geldiğinde yazman "
        "yeterli. Dilersen almak istediğin şeyin fotoğrafını gönder, hesabı onun "
        "üzerinden çıkaralım."
    )


def build_loan_question_message(
    amount: float, decision: AffordabilityDecision, name: str | None = None
) -> str:
    """Fotoğrafsız kredi sorusunun yanıtı: karar motorunun kendi gerekçeleriyle.

    Ürün akışındaki metnin aynısı değil — ortada bir ürün yok, tutar kullanıcının
    kendi verdiği rakam. Gerekçeler yine kural motorundan gelir; burada uydurma yok.
    Teklifler bu metne YAZILMAZ: karar kartıyla birlikte ayrı kartlar olarak
    çiziliyor (bkz. chat._decide_loan).
    """
    satirlar = [address(name, f"{format_try(amount)} için hesap şöyle:"), "", decision.headline]
    satirlar += [f"• {gerekce}" for gerekce in decision.reasons]
    return "\n".join(satirlar)


def build_privacy_message(vlm_provider: str, session_ttl_hours: int) -> str:
    """Veri sorusu yapılandırmadan yanıtlanır — pazarlama cümlesi kurulmaz.

    Sağlayıcı değiştiğinde cevabın da değişmesi şart: `gemini` seçiliyken
    "fotoğrafın banka dışına çıkmıyor" demek doğrudan yalan olurdu.
    """
    nereye = {
        "mock": (
            "Şu anki kurulumda fotoğrafın hiçbir yere gitmiyor: model çağrısı kapalı, "
            "yanıtlar hazır demo verisinden geliyor."
        ),
        "vllm": (
            "Fotoğrafın yalnızca bankanın kendi sunucusundaki görüntü modeline gidiyor; "
            "banka ağının dışına çıkmıyor."
        ),
        "gemini": (
            "Şu anki kurulumda fotoğrafın tanıma için banka dışındaki bir model "
            "sağlayıcısına (Google Gemini) gönderiliyor — bu kurulum demo içindir."
        ),
    }.get(vlm_provider, "Fotoğrafın tanıma için bir görüntü modeline gönderiliyor.")

    return (
        f"{nereye}\n"
        f"Fotoğrafın saklanmıyor; yalnızca tanıma sonucu oturumda {session_ttl_hours} "
        "saat duruyor, sonra siliniyor.\n"
        "Bu bir prototip: gerçek hesap bilgisi kullanmıyor."
    )


def build_impulse_message() -> str:
    """Dürtüsel alım sinyali: satmak yerine soğuma önerisi."""
    return (
        "Çok istediğin belli, bunda yanlış bir şey yok.\n"
        "Yine de bu harcamayı 24 saat bekletmeyi dene; ertesi gün hâlâ istiyorsan "
        "hesabı birlikte yaparız. Şimdi bakmak istersen fiyatı söylemen yeterli."
    )


def build_thanks_message(name: str | None = None) -> str:
    hitap = f"Rica ederim {name}." if name else "Rica ederim."
    return f"{hitap} Başka bir şeye bakmak istersen buradayım."


def build_farewell_message(name: str | None = None) -> str:
    """Veda: son bir teklif iliştirilmez."""
    return f"Görüşürüz {name}, kendine iyi bak." if name else "Görüşürüz, kendine iyi bak."


def build_fallback_message() -> str:
    """Konu asistanın alanı dışında kaldığında.

    "Tam anlayamadım" her zaman doğru değildi: "toplumsal sorunlar üzerine
    düşünüyorum" yazan kullanıcının cümlesinde anlaşılmayacak bir şey yok, konu
    bizim alanımız değil. Anlamamış gibi yapmak yerine sınırı bir kez söyleriz;
    alışveriş daveti şart değil, koşullu bir kapı açık kalır.
    """
    return (
        "Bu konuda sana yardımcı olamam — ben harcama, bütçe ve limit tarafındayım. "
        "Aklında bir alışveriş varsa hesabını birlikte çıkarabiliriz."
    )


# --- Bilgi soruları ----------------------------------------------------


def build_knowledge_message(answer: str, name: str | None = None) -> str:
    """Bilgi tabanından gelen cevap — metin sözleşmede yazılı, burada uydurulmaz.

    Cevabın kendisi `contracts/knowledge-base.json` içinde durur ve rakamları
    aktif personadan doldurulmuş hâlde gelir (bkz. knowledge_service.render).
    Burada yalnızca hitap eklenir.
    """
    return address(name, answer)


def build_no_knowledge_message() -> str:
    """Soru alanın İÇİNDE ama yazılı cevabı yok.

    `build_fallback_message` burada yanlış olurdu: o cümle "ben harcama, bütçe ve
    limit tarafındayım" diyerek konuyu alan dışına atıyor. Kullanıcı tam da o
    alanı sorduğunda bunu duymak, sorusunun duyulmadığı anlamına geliyor —
    logdaki kullanıcı aynı soruyu üç kez sordu, ikisinde bu cümleyi aldı
    (logs/limitini-sohbet-20260821-1203.json).

    Bilmediğini söylemek ile alan dışı ilan etmek farklı şeyler; burada
    birincisini yapıyoruz ve neyi anlatabildiğimizi söylüyoruz.
    """
    return (
        "Bunu tam olarak yanıtlayacak bilgim yok, uydurmak istemiyorum.\n"
        "Limitini, nefes payını, taksitlerin nasıl hesaba katıldığını ya da bir "
        "alışverişin bütçene uyup uymadığını sorarsan anlatabilirim."
    )


def build_unprompted_affirm_message() -> str:
    """Ortada bekleyen soru yokken gelen "evet"/"tamam"/"tabi".

    Eskiden `build_fallback_message`e düşüyordu: kullanıcı "tabi soruma cevap
    verirsen sakin devam edebilirim" yazdığında "bu konuda sana yardımcı olamam"
    yanıtını aldı. Onay bir konu değil; anlamadığımızı söyleyip devam ederiz.
    """
    return "Onayını aldım ama neyi onayladığımız net değil — neye bakalım?"


def build_unprompted_negate_message() -> str:
    """Ortada bekleyen soru yokken gelen "hayır"/"değil".

    Ret de bir konu değil. Kullanıcı büyük ihtimalle bir şeyi düzeltiyor;
    kapıyı kapatmak yerine neyi düzelttiğini sorarız.
    """
    return "Anladım — neyi düzeltmem gerekiyor?"
