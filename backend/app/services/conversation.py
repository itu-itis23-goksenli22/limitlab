"""Asistanın kullanıcıya gösterdiği Türkçe metinler.

Router'ı ince tutmak ve Kişi 3'ün "teklif sunum dili" çalışmasına tek bir yer
bırakmak için ayrıldı. Sorumlu bankacılık tonu burada korunur: kesin konuşma yok,
fiyatlar aralık olarak, borçlanmaya yönlendirme yok.
"""

from __future__ import annotations

from app.models.product import ProductAnalysis
from app.models.vehicle import PriceBasis, PriceRange, VehicleAnalysis, VehicleCondition
from app.services.decision_service import AffordabilityDecision, OfferType

CONDITION_QUESTION = "Sıfır mı, ikinci el mi düşünüyorsun?"


def format_try(amount: float | None) -> str:
    if amount is None:
        return "-"
    return f"{amount:,.0f} TL".replace(",", ".")


def format_range(low: float | None, high: float | None) -> str:
    if low is None or high is None:
        return "-"
    return f"{format_try(low)} – {format_try(high)}"


def build_analysis_message(analysis: VehicleAnalysis, price: PriceRange | None) -> str:
    """Fotoğraf analizinden sonra gösterilecek ilk mesaj."""
    if analysis.brand and analysis.model:
        baslik = f"{analysis.brand} {analysis.model} olarak tahmin edildi."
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
    satirlar.append("Bunlar tahmini aralıklardır.")
    return "\n".join(satirlar)


def build_vehicle_price_question(analysis: VehicleAnalysis, price: PriceRange | None) -> str:
    """Bu model için verimiz yoksa fiyatı uydurmak yerine kullanıcıya sorarız.

    Ürün akışındaki kuralın aynısı: alabilirlik hesabı doğrulanmış fiyat üzerinden.
    """
    arac = " ".join(filter(None, [analysis.brand, analysis.model])) or "Bu araç"
    if price is not None and price.has_used:
        ipucu = format_range(price.usedMin, price.usedMax)
        return (
            f"{arac} için elimde fiyat verisi yok. Benzer gövde tipindeki araçlar "
            f"kabaca {ipucu} bandında — sen ne kadara bakıyorsun?"
        )
    return f"{arac} için elimde fiyat verisi yok. Ne kadara bakıyorsun?"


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


def build_product_message(analysis: ProductAnalysis) -> str:
    """Ürün fotoğrafı analizinden sonraki ilk mesaj."""
    if analysis.brand and analysis.productName:
        baslik = f"{analysis.brand} {analysis.productName} olarak tanıdım."
    elif analysis.brand:
        baslik = f"{analysis.brand} marka bir ürün olarak tanıdım."
    else:
        baslik = "Fotoğraftaki ürünü net olarak tanıyamadım."

    satirlar = [baslik]

    if analysis.attributes:
        satirlar.append("Gördüklerim: " + ", ".join(analysis.attributes) + ".")

    if analysis.estimatedPriceMin is not None and analysis.estimatedPriceMax is not None:
        satirlar.append(
            "Tahmini fiyat aralığı: "
            f"{format_range(analysis.estimatedPriceMin, analysis.estimatedPriceMax)}."
        )

    return "\n".join(satirlar)


def build_price_question(analysis: ProductAnalysis) -> str:
    """Fiyat her koşulda kullanıcıya doğrulatılır — halüsinasyon yönetimi."""
    orta = analysis.price_midpoint
    if orta is None:
        return "Bu ürünün fiyatını biliyor musun? Etiket fiyatını yazabilirsin."
    return f"{analysis.display_name} yaklaşık {format_try(orta)}, doğru mu?"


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
    analysis: ProductAnalysis, decision: AffordabilityDecision, card_perk: str | None = None
) -> str:
    """Alabilirlik değerlendirmesinin sohbet metni."""
    satirlar = [decision.headline, ""]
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


def build_offer_accepted_message(offer_type: str) -> str:
    try:
        return _OFFER_ACCEPT_MESSAGES[OfferType(offer_type)]
    except ValueError:
        return "Tercihini kaydettim."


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
    return (
        "Öyle hissettirdiysem kusura bakma — sana bir şey satmaya çalışmıyorum. "
        "İşim tam tersi: bütçeni zorlayacak bir adımı sana önermemek.\n"
        f"Şu an aylık {format_try(profile.monthly_income)} gelirine karşılık "
        f"{format_try(profile.monthly_expenses)} gider ve "
        f"{format_try(profile.existing_monthly_debt)} taksit görünüyor; "
        f"ay sonunda {format_try(profile.disposable_income)} kalıyor.\n"
        "İstersen mevcut taksitlerine birlikte bakalım ya da hiçbir şey almadan "
        "sadece harcama alışkanlıklarını gözden geçirelim. Alışveriş konuşmak "
        "zorunda değiliz."
    )


def build_pushback_message() -> str:
    """Kullanıcı asistanın kendisinden şikâyetçiyse: savunma değil, geri çekilme."""
    return (
        "Haklısın, öyle görünmüş olabilir — amacım bir şey aldırmak değil. "
        "Bir şey almak zorunda değilsin; istersen sadece bütçene bakarız, "
        "istersen burada bırakırız."
    )


def build_decline_message() -> str:
    """Kullanıcı almak istemediğini söyledi: ısrar yok."""
    return (
        "Tamam, ısrar etmiyorum. İstersen limitine ya da bütçene bakabiliriz; "
        "istemezsen de sorun değil, buradayım."
    )


def build_profanity_message() -> str:
    """Mesajda küfür/hakaret varsa.

    Kural: aynı dille karşılık verilmez, ahlak dersi verilmez, sohbet
    kapatılmaz. Bir cümlelik sınır + devam etme daveti. Kullanıcı kızgınsa
    sebebini duymak, onu susturmaktan daha iyi bir bankacılık davranışı.
    """
    return (
        "Kızdıysan anlarım ama bu dille ilerlemeyelim. "
        "Bir aksilik olduysa yaz, düzeltmeye çalışayım; istersen kaldığımız "
        "yerden devam ederiz, istersen sadece bütçene bakarız."
    )


# --- Alışverişin dışına çıkan, ama yanıtı olan niyetler ----------------


def build_security_concern_message() -> str:
    """Kart/hesap güvenliği. Sohbet devam ettirilmez, doğru kanala yönlendirilir.

    Prototip gerçek bir işlem yapamaz; yapabiliyormuş gibi davranmak burada en
    tehlikeli hata olurdu. Telefon numarası da uydurulmaz.
    """
    return (
        "Bu bir güvenlik konusu ve benim halledebileceğim bir şey değil — üstelik "
        "beklemeye gelmez.\n"
        "Kartını mobil uygulamanın kart ayarlarından hemen kullanıma kapatabilir, "
        "ardından bankanın müşteri hizmetleri hattından işlem itirazını başlatabilirsin.\n"
        "Ben yalnızca harcama planlaması için buradayım; burada yazdıkların bir işlem "
        "başlatmaz."
    )


def build_agent_request_message() -> str:
    """Kullanıcı insan istiyor. Oyalamak yerine sınırı söyler."""
    return (
        "Seni buradan bir temsilciye bağlayamıyorum — ben yalnızca harcama "
        "planlaması yapan bir asistanım.\n"
        "Mobil uygulamadaki müşteri hizmetleri hattından ya da şubeden gerçek bir "
        "kişiye ulaşabilirsin. İstersen o arada burada kaldığımız yerden devam ederiz."
    )


def build_gambling_message() -> str:
    """Kumar finanse edilmez. Ret açık, dil yargılayıcı değil."""
    return (
        "Bahis ya da kumar harcaması için limit, taksit veya kredi planlaması "
        "yapmıyorum — bunu bilerek yapmıyorum, seni yargıladığım için değil.\n"
        "Bu konuda zorlandığını düşünüyorsan Yeşilay'ın danışmanlık merkezi (YEDAM) "
        "ücretsiz destek veriyor.\n"
        "Bütçene bakmak istersen buradayım."
    )


def build_debt_help_message(profile) -> str:
    """Somut borç talebi: mevcut tablo + dürüst sınır.

    Yapılandırma gerçek bir başvuru; prototip başvuru açamaz. Söz vermek yerine
    elimizdeki tabloyu gösterir.
    """
    return (
        f"Şu an aylık {format_try(profile.existing_monthly_debt)} taksit yükün var; "
        f"gelirin {format_try(profile.monthly_income)}, ay sonunda "
        f"{format_try(profile.disposable_income)} kalıyor.\n"
        "Yapılandırma, borç transferi ve ödeme erteleme gerçek bir başvuru gerektiriyor — "
        "onu buradan başlatamam, mobil uygulamadaki başvuru adımlarından ilerleyebilirsin.\n"
        "Burada yapabileceğim şey hesabı önden çıkarmak: bir tutar ve vade söyle, "
        "aylık ne ödeyeceğini birlikte görelim."
    )


def build_loan_amount_question() -> str:
    """Kredi sorusunda tutar yoksa."""
    return (
        "Hesaplayabilirim — ne kadarlık bir tutar düşünüyorsun? "
        "Rakamı yazman yeterli, vadeleri ben karşılaştırırım."
    )


def build_loan_question_message(amount: float, decision: AffordabilityDecision) -> str:
    """Fotoğrafsız kredi sorusunun yanıtı: karar motorunun kendi gerekçeleriyle.

    Ürün akışındaki metnin aynısı değil — ortada bir ürün yok, tutar kullanıcının
    kendi verdiği rakam. Gerekçeler yine kural motorundan gelir; burada uydurma yok.
    """
    satirlar = [f"{format_try(amount)} için hesap şöyle:", "", decision.headline]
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
        "Fotoğrafın kendisi sunucuda saklanmıyor; yalnızca tanıma sonucu ve verdiğin "
        f"yanıtlar oturumda tutuluyor, o da {session_ttl_hours} saat sonra siliniyor.\n"
        "Bu bir prototip: gerçek hesap bilgisi kullanmıyor, örnek bir profille çalışıyor."
    )


def build_impulse_message() -> str:
    """Dürtüsel alım sinyali: satmak yerine soğuma önerisi."""
    return (
        "Çok istediğin belli — ve bunda yanlış bir şey yok.\n"
        "Yine de bir öneri: bu harcamayı 24 saat bekletmeyi dene. Ertesi gün hâlâ "
        "istiyorsan karar sağlam demektir, hesabı birlikte yaparız.\n"
        "Şimdi bakmak istersen de sorun değil — fiyatı söyle, bütçene uyup uymadığını görelim."
    )


def build_thanks_message() -> str:
    return "Rica ederim. Başka bir şeye bakmak istersen buradayım."


def build_farewell_message() -> str:
    """Veda: son bir teklif iliştirilmez."""
    return "Görüşürüz, kendine iyi bak."


def build_fallback_message() -> str:
    """Niyet çıkarılamadığında. Alışverişe davet etmeden iki yönü de açık bırakır."""
    return (
        "Tam anlayamadım. İstersen bütçene ve limitine bakalım, istersen bir ürün, "
        "araç ya da mekân fotoğrafı üzerinden hesap yapalım — hangisi işine yarıyorsa."
    )
