# -*- coding: utf-8 -*-
"""Kurumsal sunumun içeriği — tek kaynak.

10 slayt. Ağırlık demoda: üç senaryonun üçü de gerçek fotoğraf ve gerçek
model çıktısıyla gösteriliyor.

Şablonun gövde kutusu 6.88 x 2.79 inç / 16pt: kabaca 10 satır, satır başına
~55 karakter. Bu yüzden madde başına ~90 karakter, slayt başına en fazla 5
madde hedefleniyor. Anlatılacak her şey `not_` alanında (konuşmacı notu)
duruyor — slayt sunanın arkasında durur, yerine geçmez.
"""

MAVI = "0C65FF"          # Yapı Kredi Teknoloji kurumsal mavisi
BASLIK_FONT = "Tahoma"

SLAYTLAR = [
    # ---------------------------------------------------------------- 1
    dict(
        tip="kapak", sablon=1,
        baslik="Limitini Konuştur",
        altbaslik="Staj Projesi · Kapanış Sunumu · Ağustos 2026",
        not_="""Dört haftalık staj projesinin kapanışı. Mobil bankacılıktaki statik
"Hazır Limitim" ekranını, fotoğraf ve metinle konuşulabilen bir alabilirlik
asistanına dönüştürdük. Üç senaryo da uçtan uca çalışıyor ve canlı bir adreste
yayında: proje-xi-five.vercel.app""",
    ),
    # ---------------------------------------------------------------- 2
    dict(
        tip="icerik", sablon=6,
        baslik="Ekran bir sayı gösteriyor, kullanıcı başka bir şey soruyor",
        maddeler=[
            "“Hazır Limitim” ekranı tek bir rakam söyler: 32.000 TL.",
            "Kullanıcının aklındaki soru bu değil: “Şu ayakkabıyı alabilir miyim?”",
            "Aradaki mesafeyi bugün kullanıcı kendi kapatmak zorunda.",
            "Biz bunu bir sohbete dönüştürdük: fotoğraf → tanıma → gerekçeli karar.",
        ],
        not_="""Bugün kullanıcı ürünün fiyatını kendi buluyor, bütçesine uyup uymadığını
kendi hesaplıyor, hangi ödeme seçeneğinin uygun olduğuna kendi karar veriyor.
Banka bu adımların hiçbirinde yanında değil, sadece limiti gösteriyor.
Bizim kurduğumuz akışta kullanıcı fotoğrafı gönderiyor; asistan ürünü tanıyor,
fiyatı kullanıcıya doğrulatıyor ve gelir-gider dengesine bakarak gerekçeli bir
cevap veriyor. Cevap olumsuzsa bu dürüstçe söyleniyor ve borç yerine birikim
planı öneriliyor.""",
    ),
    # ---------------------------------------------------------------- 3
    dict(
        tip="icerik", sablon=7,
        baslik="Üç senaryo, tek sohbet penceresi",
        not_="""Brief üç referans senaryo tanımlamıştı ve öncelik sırasına koymuştu:
A must, B should, C could. Üçünü de bitirdik. Vurgulanacak nokta: kullanıcı
senaryo seçmiyor. İlk sürümde bir menüden seçiliyordu, bu asistanı kör
gösteriyordu. Şimdi önce yazılana bakılıyor, çıkmazsa fotoğrafa bakılıyor,
o da olmazsa soruluyor. Testlerin 364'ü backend, 44'ü arayüz tarafında.""",
    ),
    # ---------------------------------------------------------------- 4
    dict(
        tip="demo", sablon=8,
        baslik="Demo — Araç",
        gorsel="img/demo-arac.png",
        maddeler=[
            "Gerçek bir ilan fotoğrafı; model Opel Astra olarak tanıdı.",
            "Sıfır ve ikinci el aralıkları ayrı — gerçek ilan verisinden.",
            "Fiyat tek sayı değil aralık; “tahmini” olduğu ekranda yazıyor.",
            "Sıfır mı 2. el mi ayrı adımda sorulur — fotoğraftan kilometre okunmaz.",
        ],
        not_="""Bu gerçek bir sahibinden.com ilan fotoğrafı ve arkada gerçek Gemini
çağrısı var — hazır bir cevap değil. Sağdaki geliştirici panelinde iki model
çağrısı görünüyor: önce ucuz sahne ön elemesi, sonra araç analizi.
Fiyat aralığı 53.514 gerçek ilandan üretilmiş tablodan geliyor; çalışma anında
hiçbir web araması yapılmıyor.""",
    ),
    # ---------------------------------------------------------------- 5
    dict(
        tip="demo", sablon=8,
        baslik="Demo — Restoran",
        gorsel="img/demo-restoran.png",
        maddeler=[
            "Mekânı tabelasından tanıdı: Huqqa.",
            "Neye bakarak karar verdiğini söylüyor — tabela, vale, cephe aydınlatması.",
            "Kişi başı tahmin veriyor, sonra semti doğrulatıyor.",
            "Yanlış semt yanlış fiyat demektir; bu yüzden her zaman sorulur.",
        ],
        not_="""Bu fotoğraf projenin hikâyesinde özel bir yer tutuyor: bir ara analiz
edilemiyordu ve "model anlamadı" sanıyorduk. Sebep model değil, token
sınırıydı — yanıt kesiliyor, JSON bozuluyor, sistem sessizce güvenli geri
dönüşe düşüyordu. Kesilmeyi ayrı tespit edince gerçek sebep ortaya çıktı.
Şimdi mekânı tabelasından tanıyor ve gerekçesini sayıyor.""",
    ),
    # ---------------------------------------------------------------- 6
    dict(
        tip="demo", sablon=8,
        baslik="Demo — Ürün",
        gorsel="img/demo-urun-karar.png",
        gorsel2="img/demo-urun-tanima.png",
        maddeler=[
            "Fotoğraf bir çizimdi; model uydurmadı, “tanıyamadım” dedi.",
            "Ürün adı verilince fiyatı sordu — hesap onaylanan fiyatla yapılır.",
            "Karar gerekçesiyle döner: taksit/gelir %2, eşiğimiz %30.",
            "Teklif ve vade seçenekleri sunulur; kısa vade daha az faiz demektir.",
        ],
        not_="""Soldaki ekran kasıtlı: yüklediğimiz görsel gerçek bir ürün fotoğrafı
değil, düz bir çizim. Model bunu fark etti ve marka uydurmak yerine sordu.
Bir bankacılık asistanında en değerli davranış bu. Sağdaki ekranda ise karar
var: eşikler çubuklarla gösteriliyor, kullanıcı hangi kurala göre
değerlendirildiğini görüyor.""",
    ),
    # ---------------------------------------------------------------- 7
    dict(
        tip="icerik", sablon=6,
        baslik="Nasıl çalışıyor",
        not_="""Dört kişi paralel çalışacaktı ve elimizde gerçek model adresi yoktu.
Bu yüzden önce ortak JSON sözleşmesini sabitledik: herkes aynı kontrata karşı
kod yazdı, kimse diğerini beklemedi. Model sağlayıcısı tek bir dosyanın
arkasında; bankanın kendi sunucusuna geçiş o dosyayı değiştirmekle oluyor.
Kredi servisi saf Python — web çatısını bilmediği için bağımsız test edilebiliyor.
İki ayrı model ekseni var: fotoğrafı okuyan görsel model ve cümleleri yazan
sohbet modeli. Şu an görsel için Gemini bağlı, cümleler kalıp metin.""",
    ),
    # ---------------------------------------------------------------- 8
    dict(
        tip="icerik", sablon=5,
        baslik="Sorumlu bankacılık — “hayır” diyebilmek",
        not_="""Bir bankacılık asistanının en kritik anı, cevabın hayır olduğu andır.
İki tuzak var: kullanıcıyı yargılamak ve onu daha büyük bir borca itmek.
Dildeki ince ayar şu: "alamazsın" demiyoruz, "rahat ödeyebileceğini
söyleyemem" diyoruz — banka kullanıcı hakkında hüküm vermiyor, kendi iddiasını
geri çekiyor. Merdivenin anlamı da bu: limit ürünleri yetmiyorsa cevap
"alamazsın" değil "bu ürünle olur"; yalnızca bütçe de yetmiyorsa dürüst ret
veriliyor ve borç büyütülmüyor.

Ayrıca: restoran faturasında ihtiyaç kredisi hiç teklif edilmiyor, kart
avantajı yalnızca olumlu kararda görünüyor, kullanıcı "almak istemiyorum"
derse yeniden davet edilmiyor.""",
    ),
    # ---------------------------------------------------------------- 9
    dict(
        tip="icerik", sablon=6,
        baslik="Testlerin yakalayamadığı üç hata",
        not_="""Bu slayt sunumun en dürüst kısmı ve en çok soru alacak yer.
Birinci hata en öğreticisi: arayüzün kendi karar motoru kopyası backend'den
farklı cevap veriyordu. 350.000 TL için biri "uygun, ihtiyaç kredisiyle olur"
derken diğeri "alamazsın" diyordu. İki test paketi de yeşildi, çünkü arayüz
testi yanlış davranışı doğruluyordu.

İkincisi: güvenli geri dönüş mekanizması gerçek bir altyapı arızasını
maskeliyordu. Üçüncüsünde benim kendi yanlış teşhisim var: "veri sette yok"
dedim, oysa 687 ilan sette duruyordu, bizim script'imiz iki ayrı filtreyle
eliyordu. Düzeltince gerçek veriden gelen model sayısı 18'den 180'e çıktı.

Ders: test yazmak yetmiyor, testin neyi doğruladığını da sorgulamak gerekiyor.""",
    ),
    # ---------------------------------------------------------------- 10
    dict(
        tip="kapanis", sablon=2,
        baslik="Teşekkürler",
        altbaslik="Limitini Konuştur · Staj Projesi · proje-xi-five.vercel.app",
        not_="""Sırada üç somut adım var. Bir: paylaşımlı oturum saklama — bulut
ortamındaki kopmaları bitirir, kod hazır, tek eksik bağlamak. İki: sohbet
modelini açmak — altyapı ve koruma mekanizması hazır, gerçek modelle bir kez
koşulması gerekiyor. Üç: değerlendirme koşusu — 28 test senaryosunu gerçek
fotoğraflarla çalıştırıp "kaçını doğru tanıdı" tablosu çıkarmak.

Kapanış cümlesi: yaptığımız şey basit — limiti bir sayı olmaktan çıkarıp,
gerekçesini söyleyen bir cevaba dönüştürmek.""",
    ),
]


def ozet():
    for i, s in enumerate(SLAYTLAR, 1):
        m = s.get("maddeler", [])
        toplam = sum(len(x) for x in m)
        enuzun = max((len(x) for x in m), default=0)
        gorsel = " +görsel" if s.get("gorsel") else ""
        isaret = "  <-- UZUN" if toplam > 460 or enuzun > 95 else ""
        print(f"  {i:2d}. {s['tip']:8s} sablon={s['sablon']}  madde={len(m)}  "
              f"toplam={toplam:4d}  enuzun={enuzun:3d}{gorsel}{isaret}")


if __name__ == "__main__":
    ozet()
