"""Niyet tespiti — kullanıcının hangi senaryoda olduğunu anlar.

Brief orchestrator'ın "ürün sorgusu / araç sorgusu / restoran sorgusu" ayrımını
kendisi yapmasını istiyor. Şu an kural tabanlı: anahtar kelime eşleşmesi.

Eşleşme **kelime sınırında** yapılır, ham `in` ile değil. Ham substring araması
sessizce yanlış senaryoya götürüyordu: "oto" kökü "fotoğraf" kelimesinin içinde
geçtiği için "fotoğrafı yükledim" mesajı araç senaryosuna düşüyor, asistan ürün
fotoğrafına "BMW 3 Series" diyordu. Aynı şekilde "masa" kökü "masaüstü"nün,
"bot" kökü "robot"un içinde geçiyordu.

Kural: metin kelimelere bölünür; bir kök, kelimenin **başına** uyuyorsa eşleşir
(Türkçe ekler için: "araba" -> "arabayı"). Kısa ve başka kelimelerin içinde
geçmeye müsait kökler `_EXACT_ONLY` içinde işaretlenir; onlar tam kelime olarak
aranır.

Küfür tespitinin bilinen sınırı: maskeleme yakalanmaz. "s*ktir" normalize
edilirken "s ktir" olarak iki kelimeye ayrılır ve hiçbir köke uymaz. Sohbet
modeli bağlandığında bu da onun işi olacak.

Neden kural tabanlı: sohbet modeli (GPT-OSS 120B) henüz bağlı değil. Arayüz
(`detect_intent`) aynı kalacak şekilde tasarlandı; model geldiğinde bu dosyanın
içi değişir, çağıran taraf değişmez.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from enum import Enum

logger = logging.getLogger(__name__)


class Intent(str, Enum):
    PRODUCT = "product"
    VEHICLE = "vehicle"
    RESTAURANT = "restaurant"
    LIMIT_QUESTION = "limit_question"
    """Kullanıcı limitini/bütçesini soruyor."""
    KNOWLEDGE_QUESTION = "knowledge_question"
    """Kullanıcı bir kavramı ya da kendi tablosundaki bir kalemi SORUYOR:
    "nefes payı nedir", "taksitlerim niye gidere dahil değil", "hazır limitle
    ön onaylı limitin farkı ne".

    `LIMIT_QUESTION`den farkı: o, tabloyu OKUR (rakamları listeler); bu, tabloyu
    AÇIKLAR. İkisi karışınca dört ayrı soruya aynı paragraf gidiyordu
    (bkz. logs/limitini-sohbet-20260821-1203.json).

    Eşleşme sözcük listesinden değil, `contracts/knowledge-base.json` içindeki
    yazılı cevapların köklerinden gelir: cevabı olmayan soruya bu niyeti vermek
    kullanıcıya boş bir söz vermek olurdu."""
    GREETING = "greeting"
    HELP = "help"

    # --- Alışverişten uzaklaşan niyetler --------------------------------
    # Bunlar olmadan her eşleşmeyen mesaj "ne almak istediğini yazabilirsin"e
    # düşüyordu; yani asistan, alışveriş istemediğini söyleyen kullanıcıyı bile
    # alışverişe davet ediyordu.

    FINANCIAL_STRESS = "financial_stress"
    """Kullanıcı parasal zorluk anlatıyor: "borçlarıma zor yetişiyorum".
    Her şeyin önünde gelir — bu mesaja ürün önerisiyle karşılık verilmez."""
    PUSHBACK = "pushback"
    """Kullanıcı asistanın kendisinden şikâyetçi: "beni almaya zorluyorsun"."""
    DECLINE = "decline"
    """Kullanıcı almak istemediğini söylüyor: "bir şey almak istemiyorum"."""
    PROFANITY = "profanity"
    """Mesajda küfür/hakaret var. Asistan aynı dille karşılık vermez, ders de
    vermez: sınırı bir cümleyle koyar ve kapıyı açık bırakır. Alışveriş
    niyetlerinin önünde gelir — küfreden kullanıcıya ürün önerilmez."""
    GAMBLING = "gambling"
    """Bahis/kumar harcaması: "iddaa için limit lazım". Finanse edilmez."""

    # --- Alışverişin dışına çıkan, ama yanıtı olan niyetler ---------------

    SECURITY_CONCERN = "security_concern"
    """Kart/hesap güvenliği: "kartım çalındı", "dolandırıldım". Her şeyin
    önünde gelir; sohbet devam ettirilmez, doğru kanala yönlendirilir."""
    AGENT_REQUEST = "agent_request"
    """Kullanıcı insan istiyor: "müşteri temsilcisine bağla"."""
    ACTION_REQUEST = "action_request"
    """Kullanıcı bir İŞLEM yapılmasını istiyor: "krediyi iptal et", "kartımı
    kapat", "parayı geri gönder".

    Asistanın yetkisi yok — burada tek doğru davranış talebi anladığını
    göstermek, yapamayacağını söylemek ve doğru kanala yönlendirmektir.
    Bu niyet olmadan "krediyi iptal et" cümlesi `LOAN_QUESTION`a düşüyordu
    (içinde "kredi" geçiyor) ve asistan iptal isteyen kullanıcıya "ne kadarlık
    bir tutar düşünüyorsun?" diye soruyordu. Canlı kayıtta kullanıcı dört kez
    iptal istedi, dördünde de aynı tutar sorusunu aldı
    (logs/limitini-sohbet-20260821-1451.json)."""
    DEBT_HELP = "debt_help"
    """Somut borç talebi: "borçlarımı birleştir", "yapılandırma".
    `FINANCIAL_STRESS` duyguyu yakalar, bu niyet talebi."""
    LOAN_QUESTION = "loan_question"
    """Fotoğrafsız kredi/taksit sorusu: "50000 çekersem aylık ne öderim"."""
    PRIVACY_QUESTION = "privacy_question"
    """"Fotoğrafım nereye gidiyor?" Yanıt yapılandırmadan okunur, uydurulmaz."""
    IMPULSE = "impulse"
    """Dürtüsel alım sinyali: "canım çekti", "hemen almalıyım"."""

    # --- Sohbet nezaketi --------------------------------------------------

    THANKS = "thanks"
    FAREWELL = "farewell"
    AFFIRM = "affirm"
    """"evet", "olur" — yalnızca bekleyen bir soru varken anlamlı."""
    NEGATE = "negate"
    """"hayır", "yanlış" — bekleyen sorunun önerisini reddeder."""


#: Fiyat tablosundaki araç markaları (contracts/price-data/vehicle_prices.json).
#: Tabloda 40 markanın fiyatı var ama niyet listesinde sekizi vardı: "Peugeot 3008
#: alsam mı" yazan kullanıcının mesajı, fiyatı elimizde dururken eşleşmeden düşüyordu.
#: Tek başına kısa ya da Türkçe bir kelimeye benzeyenler (mini, ds) marka adıyla
#: değil tamlamayla yazılı.
_VEHICLE_BRANDS: tuple[str, ...] = (
    "alfa romeo", "audi", "bmw", "chery", "chevrolet", "chrysler", "citroen",
    "citroën", "cupra", "dacia", "daewoo", "daihatsu", "fiat", "ford", "geely",
    "honda", "hyundai", "jaguar", "kia", "lada", "lancia", "mazda", "mercedes",
    "benz", "mini cooper", "mitsubishi", "nissan", "opel", "peugeot", "proton",
    "renault", "rover", "seat", "skoda", "subaru", "suzuki", "tata", "tofas",
    "tofaş", "toyota", "volkswagen", "vw", "volvo", "togg", "tesla",
)


#: Niyet -> tetikleyici kökler. Kelime başına uyan kök eşleşir (ek alabilir).
_KEYWORDS: dict[Intent, tuple[str, ...]] = {
    Intent.VEHICLE: _VEHICLE_BRANDS + (
        "araba", "arac", "araç", "otomobil", "oto", "tasit", "taşıt",
        "sifir km", "sıfır km", "ikinci el", "2. el",
        # Gövde tipi de konuyu belli eder: "suv bakiyorum" araç akışıdır.
        "suv", "sedan", "hatchback", "station wagon", "kamyonet", "minivan",
        "pickup", "motosiklet", "motorsiklet", "galeri", "ehliyet",
    ),
    Intent.RESTAURANT: (
        "restoran", "restaurant", "lokanta", "kafe", "cafe", "yemek", "yemeg", "yemeğ",
        "hesap", "hesabi", "hesabı", "hesaba",
        "aksam yemegi", "akşam yemeği", "kahvalti", "kahvaltı", "menu", "menü",
        "garson", "masa", "rezervasyon", "bar", "mekan", "mekân", "kafeterya",
        # Mutfak/mekân adları: kullanıcı "restoran" demeden "ocakbaşına gidelim"
        # yazıyor. "tatlı" bilerek yok — sıfat olarak her yerde geçiyor.
        "brunch", "iftar", "kahve", "pizza", "burger", "doner", "döner", "kebap",
        "sushi", "steakhouse", "meyhane", "ocakbasi", "ocakbaşı", "pastane",
        "bistro", "pub", "pideci", "cigkofte", "çiğköfte", "fast food",
        "disarida ye", "dışarıda ye", "yemege cik", "yemeğe çık",
    ),
    Intent.PRODUCT: (
        "ayakkabi", "ayakkabı", "sneaker", "spor ayakkabi", "bot", "canta", "çanta",
        "saat", "telefon", "laptop", "bilgisayar", "kiyafet", "kıyafet", "ceket",
        "urun", "ürün", "magaza", "mağaza", "vitrin", "alisveris", "alışveriş",
        # Kullanıcı ürünü kategori adıyla değil, kendi adıyla yazıyor: "kulaklık
        # bakıyorum" mesajı eşleşmediğinde "tam anlayamadım"a düşüyordu.
        "gozluk", "gözlük", "kulaklik", "kulaklık", "tablet", "televizyon", "tv",
        "buzdolab", "camasir makine", "çamaşır makine", "bulasik makine",
        "bulaşık makine", "supurge", "süpürge", "mobilya", "koltuk", "elbise",
        "pantolon", "gomlek", "gömlek", "mont", "kaban", "kazak", "tisort",
        "tişört", "esofman", "eşofman", "parfum", "parfüm", "kozmetik", "makyaj",
        "playstation", "ps5", "xbox", "konsol", "airpods", "iphone", "macbook",
        "samsung", "monitor", "monitör", "klavye", "bisiklet", "yuzuk", "yüzük",
        "kolye", "bileklik", "valiz", "bavul", "sirt cantasi", "sırt çantası",
        "oyuncak", "kamera", "drone", "fotograf makine", "fotoğraf makine",
    ),
    Intent.LIMIT_QUESTION: (
        "limit", "butce", "bütçe", "ne kadar param", "harcayabilir", "gelirim",
        "borcum", "taksitim", "odeyebilir", "ödeyebilir", "hesabim", "hesabım",
        "bakiye", "nakit avans", "param ne kadar", "birikimim", "maasim ne",
        "maaşım ne", "durumum ne", "ne kadarim var", "ne kadarım var",
    ),
    # Kökleri burada DEĞİL: `contracts/knowledge-base.json` içindeki cevapların
    # kendi kökleri var ve eşleşme oradan geliyor (bkz. detect_intent). İki yerde
    # tutulsalardı biri güncellenip diğeri unutulurdu — niyet "cevabım var" der,
    # bilgi tabanı cevabı bulamazdı.
    Intent.KNOWLEDGE_QUESTION: (),
    Intent.GREETING: (
        "merhaba", "selam", "gunaydin", "günaydın", "iyi aksamlar", "hey",
        "iyi sabahlar", "naber", "ne haber", "nasilsin", "nasılsın", "alo",
    ),
    Intent.FINANCIAL_STRESS: (
        "zor yetis", "zor yetiş", "yetisemiyorum", "yetişemiyorum",
        "odeyemiyorum", "ödeyemiyorum", "gecinemiyorum", "geçinemiyorum",
        "param yok", "paramiz yok", "param bitti", "maasim yetmiyor", "maaşım yetmiyor",
        "borc batag", "borç batağ", "borctan", "borçtan", "borcum cok", "borçlarım çok",
        "borclarim cok", "sikintidayim", "sıkıntıdayım", "zor durumda", "dar bogaz",
        "darbogaz", "darboğaz", "issizim", "işsizim", "zar zor", "iflas",
        "kira bile", "faturalari odeyem", "faturaları ödeyem",
    ),
    Intent.PUSHBACK: (
        "zorluyorsun", "zorlama", "baski yapiyorsun", "baskı yapıyorsun",
        "israr etme", "ısrar etme", "satmaya calis", "satmaya çalış",
        "reklam yapma", "kandirmaya", "kandırmaya", "niye beni",
    ),
    Intent.DECLINE: (
        "istemiyorum", "istemem", "almayacagim", "almayacağım", "almam",
        "gerek yok", "vazgectim", "vazgeçtim", "ilgilenmiyorum", "bosver", "boşver",
    ),
    Intent.HELP: (
        "yardim", "yardım", "nasil calis", "nasıl çalış", "ne yapabilir",
        "neler yapabilir", "kimsin", "nesin sen", "sen nesin", "ne ise yara",
        "ne işe yara", "nasil kullan", "nasıl kullan", "ne yapiyorsun",
    ),
    # Küfür ve hakaret. Liste bilerek "sik" gibi çıplak köklerden kaçınıyor:
    # normalize edilmiş metinde "şikâyet" -> "sikayet" olduğu için o kök masum
    # cümleleri yakalıyordu. Kısa olanlar (`got`, `bok`, `oc`, `aq`) tam kelime
    # aranır; yoksa "götür", "bokser", "aquapark" eşleşiyor.
    Intent.PROFANITY: (
        "amk", "aq", "amina koy", "amına koy", "amcik", "amcık", "aminakoy",
        "orospu", "oruspu", "kahpe", "pic", "piç", "pici", "piçi", "picler", "piçler",
        "puşt", "pust", "ibne",
        "siktir", "hasiktir", "hassiktir", "sikeyim", "sikerim", "sikim",
        "sokayim", "sokayım", "yarrak", "yarak",
        "got", "gotver", "götver", "gotune", "götüne", "gotunu", "götünü",
        "gotlek", "götlek", "gotveren", "götveren",
        "serefsiz", "şerefsiz", "bok", "boktan", "defol",
        # Çıplak "bok" tam kelime aranıyor ("bokser" masum); çekimli ve
        # tamlamalı hâlleri ayrıca yazılı, yoksa "ne bokuma yarıyor" hiç
        # eşleşmiyor ve mesaj bekleyen sorunun yanıtı sanılıyordu.
        "ne bok", "bokum", "bokun", "bok gibi", "bok ye", "bok yiy",
        "gerizekali", "gerizekalı", "gerzek", "salak", "aptal", "ahmak",
        "denyo", "yavsak", "yavşak", "mal misin", "mal mısın", "oc", "oç",
    ),
    # Kart/hesap güvenliği. Çıplak "kart" bilerek yok: "kredi kartı taksiti"
    # güvenlik olayı değil. Hep bir olayla birlikte aranır.
    Intent.SECURITY_CONCERN: (
        "kartim calindi", "kartım çalındı", "kartimi calmis", "kartımı çalmış",
        "kartimi kaybettim", "kartımı kaybettim", "kartim kayboldu", "kartım kayboldu",
        "dolandirildim", "dolandırıldım", "dolandirici", "dolandırıcı", "dolandirilmis",
        "supheli islem", "şüpheli işlem", "supheli harcama", "şüpheli harcama",
        "izinsiz cekim", "izinsiz çekim", "izinsiz harcama", "onaylamadigim islem",
        "onaylamadığım işlem", "benim yapmadigim", "benim yapmadığım",
        "hesabim hacklen", "hesabım hacklen", "hesabima girmis", "hesabıma girmiş",
        "kartimi bloke", "kartımı bloke", "kart bilgilerim", "sifremi caldilar",
        "şifremi çaldılar", "param cekilmis", "param çekilmiş",
    ),
    Intent.AGENT_REQUEST: (
        "musteri temsilci", "müşteri temsilci", "temsilci", "canli destek", "canlı destek",
        "operator", "operatör", "insanla gorus", "insanla görüş", "insana baglan",
        "insana bağlan", "birine baglan", "birine bağlan", "biriyle gorus", "biriyle görüş",
        "gercek biri", "gerçek biri",
        "yetkiliye", "musteri hizmetleri", "müşteri hizmetleri", "sube", "şube",
    ),
    # Kumar finanse edilmez. Marka adları (bilyoner, misli…) bilerek yok:
    # "iki misli" gibi masum kullanımları yakalıyorlar.
    Intent.GAMBLING: (
        "iddaa", "bahis", "kumar", "casino", "kazino", "rulet", "poker",
        "sans oyun", "şans oyun", "at yarisi", "at yarışı", "bet sitesi",
        "kupon yat", "banko mac", "banko maç",
    ),
    Intent.DEBT_HELP: (
        "borclarimi birlestir", "borçlarımı birleştir", "borc birlestir", "borç birleştir",
        "yapilandir", "yapılandır", "taksitlendir", "borc transferi", "borç transferi",
        "borcumu kapat", "borcumu ertele", "odemeyi ertele", "ödemeyi ertele",
        "asgari odeme", "asgari ödeme", "refinans", "borc danismanlig", "borç danışmanlığ",
    ),
    #: Yapılması istenen işlemler. Kökler "iptal/geri al/durdur/kapat" ekseninde
    #: dar tutuldu: `DECLINE` ("vazgeçtim", "ilgilenmiyorum") alışverişten
    #: çekilmedir, bu ise sistemde bir şeyin değiştirilmesi talebidir.
    Intent.ACTION_REQUEST: (
        "iptal", "geri al", "geri alabil", "geri alin", "geri alın",
        "durdur", "durdurab", "kapat",
        "para gonder", "para gönder", "havale", "eft", "transfer yap",
        "odeme yap", "ödeme yap",
    ),
    Intent.LOAN_QUESTION: (
        "kredi", "cekersem", "çekersem", "taksit hesapla", "kac taksit", "kaç taksit",
        "ne oderim", "ne öderim", "faiz oran", "vade secenek", "vade seçenek",
    ),
    # "veri" tek başına yok: "verildi" kelimesinin başına uyuyor.
    Intent.PRIVACY_QUESTION: (
        "verilerim", "veri guvenlig", "veri güvenliğ", "kvkk", "gizlilik",
        "fotograflarim nereye", "fotoğraflarım nereye", "fotografim nereye",
        "fotoğrafım nereye", "nereye gidiyor", "saklaniyor mu", "saklanıyor mu",
        "kaydediyor musun", "kaydediliyor mu", "paylasiyor musun", "paylaşıyor musun",
        "kim goruyor", "kim görüyor", "silinecek mi", "siliniyor mu",
    ),
    # "kaçırmak istemiyorum" bilerek yok: "istemiyorum" hem DECLINE'ı hem
    # olumsuzlamayı tetikliyor, niyet rete düşüyordu.
    Intent.IMPULSE: (
        "canim cekti", "canım çekti", "hemen almak", "hemen almali", "hemen almalı",
        "dayanamiyorum", "dayanamıyorum", "bayildim", "bayıldım", "asik oldum",
        "aşık oldum", "simdi almazsam", "şimdi almazsam", "son gun", "son gün",
        "indirim bitiyor", "gozum kaldi", "gözüm kaldı", "cok istiyorum", "çok istiyorum",
    ),
    Intent.THANKS: (
        "tesekkur", "teşekkür", "sagol", "sağol", "sag ol", "sağ ol",
        "eyvallah", "tsk", "thanks",
    ),
    # "iyi günler" bilerek yok: Türkçede hem selam hem veda.
    Intent.FAREWELL: (
        "gorusuruz", "görüşürüz", "hosca kal", "hoşça kal", "hoscakal", "hoşçakal",
        "bay bay", "baybay", "kendine iyi bak", "iyi geceler", "kapatiyorum", "kapatıyorum",
    ),
    Intent.AFFIRM: (
        "evet", "aynen", "dogru", "doğru", "tamam", "olur", "tabii", "tabi",
        "onayliyorum", "onaylıyorum", "kabul", "he", "oyle", "öyle", "peki",
    ),
    Intent.NEGATE: ("hayir", "hayır", "yok", "degil", "değil", "yanlis", "yanlış", "olmaz"),
}

#: Başka kelimelerin içinde geçebilen kısa kökler — tam kelime olarak aranır.
#: "oto" -> otomatik/fotoğraf değil; "masa" -> masaüstü değil; "bar" -> bardak değil.
#: Karşılaştırma normalize edilmiş biçim üzerinden yapılır (bkz. _EXACT_ONLY_NORM),
#: yoksa "hesabı" ile "hesabi" ayrı köklermiş gibi davranır.
_EXACT_ONLY: frozenset[str] = frozenset(
    {
        "oto", "bar", "masa", "bot", "hesap", "hesabı", "hesaba", "hey", "saat",
        # Küfür kökleri: "göt" -> "götür" değil, "bok" -> "bokser" değil,
        # "aq" -> "aquapark" değil, "oç" -> "ocak" değil, "piç" -> "picnic" değil.
        # Ek alan biçimler ("götüne", "piçler") listede ayrıca yazılı.
        "got", "bok", "aq", "oc", "oç", "pic", "piç",
        # Onay/ret sözcükleri kısa ve her yerde geçiyor: "tamam" -> "tamamen"
        # değil, "olur" -> "olursa" değil, "yok" -> "yokuş" değil.
        "tamam", "olur", "dogru", "doğru", "tabi", "tabii", "he", "oyle", "öyle",
        "peki", "yok", "hayir", "hayır", "kabul", "tsk",
        # Yeni köklerin kısa/çok anlamlı olanları: "mont" -> "montaj" değil,
        # "konsol" -> "konsolosluk" değil, "kahve" -> "kahverengi" değil,
        # "seat" -> "seattle" değil, "tata" -> "tatava" değil.
        "tv", "suv", "ps5", "kia", "seat", "tata", "lada", "vw", "benz",
        "mont", "konsol", "kahve", "pub", "alo",
    }
)

#: Alışveriş niyetini iptal eden ifadeler. "ürün almak istemiyorum" cümlesindeki
#: "ürün" kelimesi eskiden ürün senaryosunu başlatıyordu; olumsuzlama görülürse
#: alışveriş niyetleri düşürülür.
_NEGATION: tuple[str, ...] = (
    "istemiyorum", "istemem", "almayacagim", "almayacağım", "almam",
    "gerek yok", "vazgectim", "vazgeçtim", "ilgilenmiyorum",
)

#: Olumsuzlama ile düşürülecek niyetler.
_SHOPPING = frozenset({Intent.PRODUCT, Intent.VEHICLE, Intent.RESTAURANT})

#: Belirsizlikte hangi niyetin öncelikli olduğu.
#:
#: Parasal zorluk her şeyin önünde: "borçlarıma zor yetişiyorum" cümlesinde geçen
#: "ürün" kelimesi yüzünden asistanın ürün fotoğrafı istemesi kabul edilemez.
#: Şikâyet ve ret de alışverişin önünde gelir.
_PRIORITY = (
    # Güvenlik her şeyin önünde: kartı çalınan kullanıcıya bütçe konuşulmaz.
    Intent.SECURITY_CONCERN,
    # İnsan isteyen kullanıcı bota takılmaz — şikâyetin de sıkıntının da önünde.
    Intent.AGENT_REQUEST,
    # İşlem talebi kredi SORUSUNUN önünde: "krediyi iptal et" cümlesinde "kredi"
    # kökü de geçiyor ve arkada kalırsa talep hesap makinesine dönüşüyor.
    Intent.ACTION_REQUEST,
    Intent.FINANCIAL_STRESS,
    # Kumar sıkıntının arkasında: "iddaa borçlarım yüzünden zor durumdayım"
    # cümlesine doğru yanıt ret değil, bütçeye birlikte bakmak.
    Intent.GAMBLING,
    Intent.PUSHBACK,
    Intent.DECLINE,
    # Küfür alışverişin önünde ama şikâyetin/retin arkasında: "beni zorluyorsun
    # salak bot" cümlesine verilecek en iyi yanıt geri çekilmek, sınır koymak değil.
    Intent.PROFANITY,
    Intent.DEBT_HELP,
    Intent.PRIVACY_QUESTION,
    # Senaryolar dürtü sinyalinin önünde: "bu ayakkabıyı çok istiyorum" mesajı
    # ürün akışını başlatmalı. Dürtü yanıtı yalnızca ortada somut bir konu
    # yokken devreye girer ("canım çekti", "dayanamıyorum").
    Intent.VEHICLE,
    Intent.RESTAURANT,
    Intent.PRODUCT,
    Intent.IMPULSE,
    # "araç kredisi" -> araç senaryosu; çıplak "kredi çekersem" -> kredi sorusu.
    Intent.LOAN_QUESTION,
    # Yazılı cevabı olan soru, tabloyu okuyan özetin de kalıp yanıtların da
    # ÖNÜNDE: "nefes payı nedir" sorusuna limit özeti göndermek soruyu
    # yanıtlamak değil, konuyu değiştirmek. Aynı sebeple HELP'in de önünde —
    # "kalan limiti nasıl kullanırım" cümlesindeki "nasıl kullan" kökü
    # yüzünden kullanıcı "ürün fotoğrafı gönder" yanıtı alıyordu.
    Intent.KNOWLEDGE_QUESTION,
    Intent.LIMIT_QUESTION,
    Intent.HELP,
    Intent.GREETING,
    # Nezaket sözcükleri en sonda: başka bir şey eşleşmediyse anlamlılar.
    Intent.THANKS,
    Intent.FAREWELL,
    Intent.AFFIRM,
    Intent.NEGATE,
)

#: Güvenlik ağı: `_PRIORITY` dışında kalan niyet asla döndürülemez.
assert set(_PRIORITY) == set(Intent), "Her niyet _PRIORITY içinde olmalı."

#: Sohbeti alışverişten çıkaran niyetler — bekleyen soruyu bile bunlar geçer.
#: Küfür de burada: akışın ortasında küfreden kullanıcıya "Tutarı sayı olarak
#: yazar mısın?" demek asistanı sağır gösterir. Oturum silinmez; kullanıcı
#: devam etmek isterse bekleyen soru yerinde durur.
DISENGAGING = frozenset(
    {
        Intent.FINANCIAL_STRESS,
        Intent.PUSHBACK,
        Intent.DECLINE,
        Intent.PROFANITY,
        Intent.GAMBLING,
    }
)

#: Bekleyen soruyu geçen niyetler: yanıt hemen verilir, oturum silinmez.
#:
#: `DISENGAGING`e ek olarak "sorunun cevabını bekleyemeyecek" niyetler de burada.
#: `LOAN_QUESTION` da burada — bu yüzden kökleri dar tutuldu. Çıplak "vade" ve
#: "faiz" listede olsaydı "500.000, 36 ay vade düşünüyorum" cümlesi bekleyen
#: fiyat sorusunun yanıtı olmaktan çıkıp yeni bir kredi sorusuna dönüşürdü.
#: Bunlar olmadan mesaj bekleyen sorunun yanıtı sayılıyordu: "kartım çalındı"
#: restoran akışında **semt adı** olarak kaydediliyor, ürün akışında "Tutarı sayı
#: olarak yazar mısın?" 422'siyle karşılanıyordu.
INTERRUPTING = DISENGAGING | frozenset(
    {
        Intent.SECURITY_CONCERN,
        Intent.AGENT_REQUEST,
        Intent.ACTION_REQUEST,
        Intent.DEBT_HELP,
        Intent.LOAN_QUESTION,
        Intent.PRIVACY_QUESTION,
        Intent.FAREWELL,
    }
)

#: Bekleyen soru varken değer sayılmayan, soruyu tekrarlatan niyetler.
#: "teşekkürler" bir tutar değildir; "evet" ise ancak ortada bir öneri varsa
#: değere dönüşür (bkz. chat._answer_pending).
COURTESY = frozenset(
    {Intent.THANKS, Intent.GREETING, Intent.AFFIRM, Intent.NEGATE, Intent.IMPULSE}
)

_WORD_SPLIT = re.compile(r"[^0-9a-z]+")


def normalize(text: str) -> str:
    """Küçük harfe indirger ve Türkçe aksanları sadeleştirir.

    Kullanıcı "araç" da yazabilir "arac" da; ikisi de eşleşmeli.
    """
    lowered = text.casefold()
    decomposed = unicodedata.normalize("NFKD", lowered)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return stripped.replace("ı", "i").replace("ğ", "g").replace("ş", "s")


def _phrase(text: str) -> str:
    """Metni kelimelere bölüp tek boşlukla birleştirir — sınır aramasının zemini."""
    return " ".join(w for w in _WORD_SPLIT.split(normalize(text)) if w)


#: Soru sözcükleri ve soru eki — normalize edilmiş hâlleriyle (ı->i, ç->c, ü->u).
#: Tam kelime aranır: "ne" `neden`in, "mi" `mimar`ın içinde de geçiyor.
_QUESTION_WORDS = frozenset(
    {
        "ne", "neyi", "neye", "nedir", "nasil", "kac", "kaca", "hangi", "hangisi",
        "nerede", "nereye", "nereden", "niye", "neden", "kim", "kime", "kimin",
        "mi", "mu", "musun", "misin", "mudur", "midir",
    }
)


def reads_as_question(text: str) -> bool:
    """Metin bir SORU mu?

    Onay/ret köklerinin önüne geçmek için var. "peki taksit ne olur" cümlesindeki
    "peki" onay değil, söz başıdır; "tamam da bu ne kadar" da öyle. Onay sayıldığında
    bekleyen fiyat sorusu ONAYLANMIŞ kabul ediliyordu: kullanıcı soru sorduğu için
    önerilen tutar doğrulanıp kredi kararı üretiliyor, ekrana "bu alışverişi
    rahatlıkla yapabilirsin" yazıyordu. Bankacılıkta soruyu rıza saymak,
    yanıtsız kalmaktan daha kötüdür.
    """
    if "?" in text:
        return True
    return any(kelime in _QUESTION_WORDS for kelime in _phrase(text).split())


#: `_EXACT_ONLY` köklerinin normalize edilmiş hâli — modül yüklenirken bir kez.
_EXACT_ONLY_NORM: frozenset[str] = frozenset(_phrase(k) for k in _EXACT_ONLY)


def _matches(root: str, haystack: str) -> bool:
    """Kök, metinde kelime sınırında geçiyor mu?

    Kök `_EXACT_ONLY` içindeyse tam kelime aranır; değilse kelimenin başına
    uyması yeterlidir (Türkçe ekler: "limit" -> "limitim").
    """
    kok = _phrase(root)
    if not kok:
        return False
    son = r"(?: |$)" if kok in _EXACT_ONLY_NORM else ""
    return re.search(rf"(?:^| ){re.escape(kok)}{son}", haystack) is not None


#: Selamın ardından kaç kelime kalırsa mesaj "sadece selam" olmaktan çıkar.
#: İki kelimeye izin var: "merhaba ben Elif" hâlâ selamdır, cümle değil.
_GREETING_TAIL_LIMIT = 3

#: Kökü ÖNEK olan niyetler: kök cümlenin başında durur, mesajın kendisi arkadan
#: gelir. Selamda olduğu gibi, kökten sonra doğru dürüst bir cümle kaldıysa niyet
#: eşleşmemiş sayılır.
#:
#: Bunlar en çok yanlış eşleşen köklerdir çünkü Türkçenin bağlaç ve edatlarıyla
#: aynıdır: "tabi", "peki", "yok", "değil". Canlı kayıtta
#: (logs/limitini-sohbet-20260821-1203.json) iki gerçek soru bu yüzden yutuldu —
#: "Tabi soruma cevap verirsen sakin devam edebilirim" `affirm`, "Aylık giderime
#: niye taksitlerim dahil değil ki taksitlerim de gider değil mi" `negate`
#: sayılıp ikisi de kalıp "bu konuda sana yardımcı olamam" cevabını aldı.
#:
#: `None` dönmek doğru davranış: kural motoru "bilmiyorum" deyince sıra model
#: sınıflandırıcısına geçiyor (bkz. intent_classifier), o da bilemezse mesaj
#: bilgi tabanına ve genel akışa düşüyor. Yanlış niyet ikisini de atlıyordu.
_PREFIX_INTENTS = frozenset({Intent.AFFIRM, Intent.NEGATE, Intent.THANKS})


def _strip_roots(haystack: str, intent: Intent) -> str:
    """Bir niyetin köklerini metinden düşürür — geriye kalan asıl konudur."""
    kalan = f" {haystack} "
    # Uzun kökler önce: "iyi sabahlar" tek parça düşsün, "iyi" ondan arta kalmasın.
    for kok in sorted((_phrase(k) for k in _KEYWORDS[intent]), key=len, reverse=True):
        if not kok:
            continue
        son = r"(?= |$)" if kok in _EXACT_ONLY_NORM else r"\S*"
        kalan = re.sub(rf" {re.escape(kok)}{son}", " ", kalan)
    return " ".join(kalan.split())


def detect_intent(text: str) -> Intent | None:
    """Metinden niyet çıkarır; hiçbiri eşleşmezse None."""
    if not text or not text.strip():
        return None

    haystack = _phrase(text)
    if not haystack:
        return None

    eslesen = {
        intent
        for intent, kokler in _KEYWORDS.items()
        if any(_matches(kok, haystack) for kok in kokler)
    }

    # Bilgi tabanının kökleri sözcük listesinde değil, sözleşmede duruyor.
    # İçe aktarma fonksiyonun İÇİNDE: `knowledge_service` modül düzeyinde bu
    # dosyanın `_phrase`/`_matches` yardımcılarını kullanıyor, karşılıklı
    # bağımlılık yükleme sırasında döngüye girerdi. Çağrı anında iki modül de
    # yüklü olduğu için burada sorun olmuyor.
    from app.services import knowledge_service

    if knowledge_service.has_answer(text):
        eslesen.add(Intent.KNOWLEDGE_QUESTION)

    # "araba almak istemiyorum" -> araç senaryosu başlatılmaz.
    if any(_matches(kok, haystack) for kok in _NEGATION):
        eslesen -= _SHOPPING

    for intent in _PRIORITY:
        if intent not in eslesen:
            continue
        # Selam bir ÖNEKTİR, mesajın kendisi değil: "merhaba toplumsal sorunlar
        # üzerine düşünüyorum" yazan kullanıcıya kalıp selamla karşılık verilince
        # asistan cümlenin yarısını duymamış oluyordu. Selamdan sonra doğru
        # dürüst bir cümle kaldıysa niyeti eşleşmemiş sayarız; yanıt da
        # kullanıcının gerçekten yazdığına göre kurulur.
        # Onay/ret kökü bir SORUNUN içindeyse söz başıdır, yanıt değil.
        # `continue` yeterli: bu iki niyet `_PRIORITY`nin sonunda, dolayısıyla
        # ikisi de elenince niyet "eşleşme yok"a düşer.
        if intent in (Intent.AFFIRM, Intent.NEGATE) and reads_as_question(text):
            logger.info("Onay/ret kökü soru içinde, sayılmadı: '%s'", text[:40])
            continue
        if intent is Intent.GREETING or intent in _PREFIX_INTENTS:
            kalan = _strip_roots(haystack, intent)
            if len(kalan.split()) >= _GREETING_TAIL_LIMIT:
                logger.info(
                    "'%s' kökünden sonra konu var, niyet sayılmadı: '%s'",
                    intent.value,
                    text[:40],
                )
                return None
        logger.info("Niyet: '%s' -> %s", text[:40], intent.value)
        return intent

    return None


def suppressed_prefix_intent(text: str) -> Intent | None:
    """Kuyruk denetimi yüzünden ELENEN onay/ret/teşekkür niyetini söyler.

    `detect_intent` bu cümlelere None döner ve bu doğru: "Tabi soruma cevap
    verirsen sakin devam edebilirim" bir onay değil, bir taleptir; akışta onay
    gibi işlenirse bekleyen soruya "evet" sayılır.

    Ama YANITI kurarken bu bilgi işe yarıyor. Niyetsiz mesajın kalıp karşılığı
    "bu konuda sana yardımcı olamam" ve kullanıcı cümlesine "tabi" ile başlamışsa
    o cevap sağır duruyor — konu alan dışı değil, biz anlamadık. İkisi farklı
    şeyler ve kullanıcıya farklı söylenmeli.
    """
    haystack = _phrase(text)
    if not haystack:
        return None
    for intent in _PRIORITY:
        if intent not in _PREFIX_INTENTS:
            continue
        if any(_matches(kok, haystack) for kok in _KEYWORDS[intent]):
            return intent
    return None


#: `ACTION_REQUEST` mesajının hangi işlemden söz ettiği. Yanıtın talebi ADIYLA
#: anması için: "anladım ama yapamam" cümlesi, neyi anladığını söylemediğinde
#: kullanıcıya kalıp bir ret gibi okunuyor.
_ACTION_KINDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("kapatma", ("kapat",)),
    ("transfer", ("para gonder", "para gönder", "havale", "eft", "transfer yap",
                  "odeme yap", "ödeme yap")),
    ("iptal", ("iptal", "geri al", "geri alabil", "geri alin", "geri alın",
               "durdur", "durdurab")),
)


def action_request_kind(text: str) -> str | None:
    """`ACTION_REQUEST` mesajındaki işlem türü; ayırt edilemezse None."""
    haystack = _phrase(text)
    for tur, kokler in _ACTION_KINDS:
        if any(_matches(kok, haystack) for kok in kokler):
            return tur
    return None


#: Fotoğraf geldiğinde niyet çıkarılamazsa sorulacak soru.
SCENARIO_QUESTION = "Fotoğrafta ne var — bir ürün mü, araç mı, yoksa bir mekân mı?"
