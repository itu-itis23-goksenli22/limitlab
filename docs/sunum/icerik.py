# -*- coding: utf-8 -*-
"""Kurumsal sunumun içeriği — tek kaynak.

Şablonun gövde kutusu 6.88 x 2.79 inç / 16pt: kabaca 10 satır, satır başına
~55 karakter. Bu yüzden slaytta madde başına ~90 karakter, slayt başına en
fazla 5 madde hedefleniyor. Anlatılacak her şey `not` alanında (konuşmacı
notu) duruyor — slayt sunanın arkasında durur, yerine geçmez.

HTML sürümü (index.html) ayrıntılı hâliyle kalıyor; bu dosya yalnızca
kurumsal .pptx için.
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
        baslik="Ekran bir sayı gösteriyor,\nkullanıcı başka bir şey soruyor",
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
        maddeler=[
            "Ürün (Must) — mağazadaki ürünün fotoğrafı, tanıma ve alabilirlik.",
            "Restoran (Should) — mekân ve semt tahmini, kişi başı hesap.",
            "Araç (Could) — marka-model, sıfır/2. el fiyat, taşıt kredisi taksiti.",
            "Kullanıcı senaryo seçmiyor; asistan fotoğrafa bakıp kendisi anlıyor.",
            "Üçü de uçtan uca tamamlandı — 408 test, 53 commit, 4 hafta.",
        ],
        not_="""Brief üç referans senaryo tanımlamıştı ve öncelik sırasına koymuştu:
A must, B should, C could. Üçünü de bitirdik. Vurgulanacak nokta: ilk sürümde
kullanıcı bir menüden senaryo seçiyordu, bu asistanı kör gösteriyordu. Şimdi
önce yazılana bakılıyor, çıkmazsa fotoğrafa bakılıyor, o da olmazsa soruluyor.""",
    ),
    # ---------------------------------------------------------------- 4
    dict(
        tip="demo", sablon=8,
        baslik="Demo — Ürün senaryosu",
        maddeler=[
            "Fotoğraf yüklenir; model ürünü tanır ve gördüklerini geri gösterir.",
            "Fiyat tek sayı değil, aralık olarak verilir: 4.000 – 5.200 TL.",
            "Fiyat kullanıcıya doğrulatılır — hesap onaylanan fiyatla yapılır.",
            "Karar gerekçeleriyle döner: gelir, nefes payı, taksit/gelir oranı.",
            "Teklif sunulur; “ilgilenmiyorum” denirse ısrar edilmez.",
        ],
        gorsel="img/demo-urun.png",
        not_="""Buradaki kritik tasarım kararı üçüncü madde: model kendinden emin olsa
bile fiyat ayrı bir adımda kullanıcıya sorulur. Alabilirlik hesabı hiçbir zaman
modelin tahminiyle değil, kullanıcının onayladığı fiyatla yapılır. Bu,
halüsinasyon yönetiminin en güçlü katmanı.""",
    ),
    # ---------------------------------------------------------------- 5
    dict(
        tip="demo", sablon=8,
        baslik="Demo — Restoran senaryosu",
        maddeler=[
            "Model mekân tipini ve segmenti tahmin eder: restoran mı, kafe mi.",
            "Semt her zaman doğrulatılır — yanlış semt, yanlış fiyat demektir.",
            "Kişi sayısı sorulur; dış cephe fotoğrafında bu görünmez.",
            "Kişi başı tahmin × kişi sayısı = toplam, o da doğrulatılır.",
            "Bu akışta ihtiyaç kredisi teklif edilmez — bilinçli bir kısıt.",
        ],
        gorsel="img/demo-restoran.png",
        not_="""Bu senaryonun farkı, modelin bir konum tahmin etmesi. Aynı yemek Bebek'te
ve Üsküdar'da iki farklı fiyat. Semt yanlışsa kullanıcıya baştan sona yanlış bir
rakam gösterilir. Kullanıcı semti yazabilir ya da "Konumumu kullan" diyebilir;
tarayıcı izniyle alınan koordinat ilçeye çevrilir. Semt çıkarılamazsa
uydurulmaz. Son madde önemli: akşam yemeği için kullanıcıyı borçlandırmayı
doğru bulmuyoruz.""",
    ),
    # ---------------------------------------------------------------- 6
    dict(
        tip="demo", sablon=8,
        baslik="Demo — Araç senaryosu",
        maddeler=[
            "Marka ve model tahmin edilir; okunamıyorsa seçenekli soru sorulur.",
            "Sıfır ve ikinci el fiyat aralıkları ayrı gösterilir.",
            "Sıfır mı 2. el mi sorusu ayrı adım — fotoğraftan kilometre okunmaz.",
            "Vade eğrisi: vade uzadıkça taksit düşer, toplam faiz artar.",
            "Bütçe yetmiyorsa uzun vade değil, gereken peşinat önerilir.",
        ],
        gorsel="img/demo-arac.png",
        not_="""Araç, tutarların en büyük olduğu senaryo. Tek bir "alabilir misin" cevabı
yetmiyor; kullanıcının peşinatı ve vadeyi denemesi gerekiyor. Vade eğrisi bu
ödünleşimi grafikte gösteriyor. Son madde sorumlu bankacılık tarafı: bütçe
yetmediğinde çözüm kullanıcıyı daha uzun vadeye itmek değil.""",
    ),
    # ---------------------------------------------------------------- 7
    dict(
        tip="icerik", sablon=5,
        baslik="Aynı ürün, farklı kullanıcı, farklı cevap",
        maddeler=[
            "Elif · öğrenci (28.000 TL gelir) → dürüst ret + birikim planı.",
            "Can · yeni mezun (32.000 TL gelir, küçük limit) → limit artırımı.",
            "Zeynep · sigorta uzmanı (65.000 TL gelir) → hazır limitle rahat.",
            "Kısıt her profilde farklı: kimide gelir, kimide limitin kendisi.",
            "Yedi adlı persona; asistan müşteriye adıyla sesleniyor.",
        ],
        not_="""Kararın gerçekten hesaplandığını göstermenin en net yolu, aynı tutarı farklı
finansal profillerde denemek. Sunumda canlı olarak persona değiştirip aynı
ürünü tekrar sorabiliriz — ekrandaki her rakam ve verilen karar değişiyor.
"Can" (yeni mezun) özellikle iyi bir örnek: bütçe uygun ama limit henüz küçük,
yani cevap "alamazsın" değil "limit artırımıyla olur". Personaların adı ve
uzmanlığı olması sunumda da işe yarıyor: ekranda tablo değil, müşteri var —
asistan da ona adıyla sesleniyor.""",
    ),
    # ---------------------------------------------------------------- 8
    dict(
        tip="icerik", sablon=4,
        baslik="Brief ne istedi, ne teslim ettik",
        maddeler=[
            "Çalışan prototip — üç senaryo da uçtan uca, canlı adreste. ✓",
            "Kısa mimari doküman — bileşen diyagramı, veri akışı, gerekçeler. ✓",
            "Prompt ve akış tasarımı — 4 prompt, 28 test senaryosu. ✓",
            "Kapanış sunumu — bu belge. ✓",
            "408 otomatik test · 213 araç modeli · 7 persona · 53 commit",
        ],
        not_="""Brief "A senaryosu çalışsın, C mümkünse" diyordu; üçünü de bitirdik ve
canlıya aldık. Gerçek bir görsel dil modeli bağlı, mock'tan gerçeğe geçiş tek
ayarla yapılıyor. Testlerin 364'ü backend, 44'ü arayüz tarafında.""",
    ),
    # ---------------------------------------------------------------- 9
    dict(
        tip="icerik", sablon=6,
        baslik="Mimari — sözleşme önce, sağlayıcı sonra",
        maddeler=[
            "Dört kişi paralel çalışacaktı, gerçek model adresi henüz yoktu.",
            "Önce ortak JSON sözleşmesi sabitlendi; herkes ona karşı kod yazdı.",
            "Arayüz → yönlendirici → servisler: görsel model, fiyat, karar, konum.",
            "Model sağlayıcısı tek dosyanın arkasında; değiştirmek router'ı etkilemez.",
            "Kredi servisi saf Python — web çatısı bilmez, bağımsız test edilir.",
        ],
        gorsel="img/mimari.png",
        not_="""Sözleşme önce yaklaşımının somut faydası: kimse kimseyi beklemedi.
Kişi 3 promptu ve şemayı yazarken, Kişi 4 kredi servisini, Kişi 2 orchestrator'ı,
Kişi 1 arayüzü yaptı. Hepsi aynı JSON kontratına karşı çalıştı. Ayrıntılı
diyagram docs/mimari.md içinde.""",
    ),
    # ---------------------------------------------------------------- 10
    dict(
        tip="icerik", sablon=7,
        baslik="Senaryoyu kullanıcı değil, asistan seçiyor",
        maddeler=[
            "1. Önce yazılana bakılır — niyet varsa hiç model çağrısı yapılmaz.",
            "2. Çıkmazsa fotoğrafa bakılır: ucuz bir ön eleme çağrısı.",
            "3. Model emin değilse kullanıcıya sorulur.",
            "Yanlış kategoriye gitmek, sormaktan kötüdür: kullanıcı yanlış akışa girer.",
            "Kural her kademede aynı: emin değilsen tahmin etme, sor.",
        ],
        not_="""İlk sürümde kullanıcı menüden senaryo seçiyordu; apaçık bir araba
fotoğrafına bile "bu nedir?" diye soruluyordu. Eşleştirmede yakaladığımız ilginç
bir hata: kelime sınırı kullanılmadığı için "fotoğraf" kelimesinin içindeki
"oto" yüzünden mesajlar araç senaryosuna düşüyordu. Aynı şekilde "masaüstü"
içindeki "masa", "robot" içindeki "bot".""",
    ),
    # ---------------------------------------------------------------- 11
    dict(
        tip="icerik", sablon=6,
        baslik="İki model ekseni, ikisi de değiştirilebilir",
        maddeler=[
            "Görsel model — fotoğrafı okur. Şu an Gemini Flash.",
            "Sohbet modeli — cümleleri yazar. Şu an kalıp metin (dış çağrı yok).",
            "İkisi de mock / bulut / kendi sunucumuz arasında ayarla değişir.",
            "Modelden serbest metin değil, şemaya uyan JSON isteniyor.",
            "Sıcaklık 0.1 — burada tutarlılık, yaratıcılıktan değerli.",
        ],
        not_="""Hedef mimari bankanın kendi sunucusundaki model. Bu yüzden geçişi baştan
kolaylaştırdık: değişecek tek dosya vlm_client.py. Gemini şu an fotoğrafları
banka dışına gönderiyor; bunu gizlemiyoruz, sağlık kontrolünde
sendsDataOutsideBank alanıyla açıkça raporlanıyor ve sadece demo fotoğraflarıyla
kullanılıyor.""",
    ),
    # ---------------------------------------------------------------- 12
    dict(
        tip="icerik", sablon=5,
        baslik="Gerçekler kuraldan, cümleler modelden",
        maddeler=[
            "Kalıp cümleler asistanı “dinlemiyor” gibi gösteriyordu.",
            "Ama tutarları da modele emanet edemezdik.",
            "Çözüm: model yalnızca ifadeyi yazar, gerçekleri kural motoru üretir.",
            "Model yeni bir sayı uydurursa çıktı reddedilir, kalıp metne dönülür.",
            "Sonuç: model kapalıyken de sohbet çalışır, sadece daha kalıp konuşur.",
        ],
        not_="""Bu, sunumun en özgün mimari kararı. Kural motoru tutarı, oranı, vadeyi ve
kararı üretiyor; bunlar modele "değiştirme, yenisini uydurma" talimatıyla
veriliyor. Model sadece yeniden ifade ediyor. Çıktı denetleniyor: gerçeklerde
geçmeyen bir sayı belirirse metin reddediliyor. Böylece "halüsinasyon yönetimi"
iddiası modele emanet edilmiş olmuyor.""",
    ),
    # ---------------------------------------------------------------- 13
    dict(
        tip="icerik", sablon=6,
        baslik="Karar motoru — üç eşik, bir merdiven",
        maddeler=[
            "Taksit / gelir ≤ %30 · Toplam borç / gelir ≤ %50 · Nefes payı > 0",
            "Makine öğrenmesi değil kural motoru — brief “açıklanabilir” istiyordu.",
            "Merdiven: hazır limit → limit artırımı → ihtiyaç kredisi → birikim planı.",
            "Bütçeye uyan en kısa vade seçilir, gereksiz faize itilmez.",
            "Her karar gerekçe listesiyle döner; kullanıcı kuralı görebilir.",
        ],
        gorsel="img/merdiven.png",
        not_="""Merdivenin anlamı şu: limit ürünleri tutarı karşılamıyorsa cevap
"alamazsın" değil, "bu ürünle olur". Yalnızca bütçe de yetmiyorsa dürüst ret
veriliyor ve borç büyütülmüyor, birikim planı öneriliyor. İhtiyaç kredisi
basamağı aslında eksikti; test ederken 180.000 TL gelirli bir kullanıcıya
600.000 TL için "alamazsın" dendiğini fark edip ekledik.""",
    ),
    # ---------------------------------------------------------------- 14
    dict(
        tip="icerik", sablon=7,
        baslik="Dört sistem promptu, tek disiplin",
        maddeler=[
            "Ürün · Araç · Restoran · sahne ön elemesi — her senaryoya bir uzman.",
            "Promptlar kodda değil, contracts/ altında dosyalarda yaşıyor.",
            "“Emin olmadığın bilgiyi uydurma; null bırak ve soru sor.”",
            "“Fiyatı asla tek sayı verme; aralık ver, üst sınır alt sınırın 2 katını aşmasın.”",
            "28 senaryoluk kontrat test seti aynı dosyalardan besleniyor.",
        ],
        not_="""Promptların markdown dosyalarında yaşamasının faydası: sunulan doküman ile
çalışan prompt aynı şey, ikisi ayrışamıyor. Ürün promptu en sıkı kurallara sahip
çünkü fiyat isteyen tek prompt o — halüsinasyona en açık alan. Test setindeki
senaryolar hem mock veriyi besliyor hem de gerçek model bağlandığında
değerlendirme girdisi oluyor.""",
    ),
    # ---------------------------------------------------------------- 15
    dict(
        tip="icerik", sablon=6,
        baslik="Netleştirme akışları — hangi soru, hangi sırayla",
        maddeler=[
            "Ürün: modelin sorusu → her zaman fiyat doğrulaması.",
            "Restoran: modelin sorusu → semt → kişi sayısı → toplam hesap.",
            "Araç: modelin sorusu → sıfır mı 2. el mi.",
            "Model fiyattan emin değilse hiç tutar önerilmez, serbest yazdırılır.",
            "Soru sormak kusur değil, tasarımın kendisi.",
        ],
        not_="""Sıra önemli: eksik bilgiyle ilerlemek sonraki adımda yanlış rakam üretir.
Semt yanıtı fiyatı yeniden hesaplatıyor, yani doğrulama süs değil. Dördüncü
madde ince bir nokta: model fiyattan emin değilken bir tutar önerip kullanıcıya
"evet doğru" dedirtmek yanıltıcı olurdu.""",
    ),
    # ---------------------------------------------------------------- 16
    dict(
        tip="icerik", sablon=5,
        baslik="Halüsinasyonu dört katmanda engelliyoruz",
        maddeler=[
            "1. Şema kısıtı — model serbest metin değil, geçerli JSON döndürmek zorunda.",
            "2. Aralık zorunluluğu — tek sayı yasak; geniş aralık “emin değilim” demek.",
            "3. Kullanıcı doğrulaması — hesap onaylanan fiyatla yapılır.",
            "4. Güvenli geri dönüş — bozuk çıktıda marka/fiyat uydurulmaz, soru sorulur.",
            "Biri kaçırsa diğeri yakalıyor.",
        ],
        not_="""Ama burada bir tuzak vardı: güvenli geri dönüş, gerçek altyapı hatalarını da
"model anlamadı" gibi gösteriyordu. Gerçek bir restoran fotoğrafı analiz
edilemiyordu; sebep model değil, token sınırıydı — yanıt kesiliyor, JSON
bozuluyor, sistem sessizce geri dönüşe düşüyordu. Artık kesilme ayrıca tespit
ediliyor ve açık bir hata olarak yükseliyor.""",
    ),
    # ---------------------------------------------------------------- 17
    dict(
        tip="icerik", sablon=6,
        baslik="Cevap olumsuzken nasıl konuşuyoruz",
        maddeler=[
            "“Rahat ödeyebileceğini söyleyemem” — “alamazsın” değil.",
            "“Seni zorlayacak bir teklif sunmayı doğru bulmuyorum.”",
            "Eşik açıkça söylenir: “taksit/gelir %24, eşiğimiz %30”.",
            "Bağlayan kural adlandırılır: “kısıt gelirin değil, borç yükün”.",
            "Alternatif borç değil birikim: “faiz ödemeden”.",
        ],
        not_="""Bir bankacılık asistanının en kritik anı, cevabın hayır olduğu andır. İki
tuzak var: kullanıcıyı yargılamak ve onu daha büyük bir borca itmek. Dildeki
ince ayar şu: banka kullanıcı hakkında hüküm vermiyor, kendi iddiasını geri
çekiyor. Ret gerekçesinin son satırı üç olumsuz akışın üçünde de kelimesi
kelimesine aynı.""",
    ),
    # ---------------------------------------------------------------- 18
    dict(
        tip="icerik", sablon=7,
        baslik="Kullanıcı “hayır” dediğinde",
        maddeler=[
            "Parasal zorluk: hiçbir ürün önerilmez, fotoğraf istenmez.",
            "İtiraz: “Haklısın, amacım bir şey aldırmak değil.”",
            "Ret: yeniden davet edilmez — kullanıcının hayırı hayırdır.",
            "Restoran faturasında ihtiyaç kredisi hiç teklif edilmez.",
            "Kart avantajı yalnızca olumlu kararda görünür.",
        ],
        not_="""Bir alışveriş asistanının en kolay hatası, her mesajı satış fırsatı
sanmaktır. Başlangıçta eşleşmeyen her mesaj "ne almak istediğini yazabilirsin"e
düşüyordu — yani asistan, almak istemediğini söyleyen kullanıcıyı bile alışverişe
davet ediyordu. Üç niyet ekledik ve bunlar diğer her şeyin önüne geçiyor.""",
    ),
    # ---------------------------------------------------------------- 19
    dict(
        tip="icerik", sablon=4,
        baslik="Fiyat verisi nereden geliyor",
        maddeler=[
            "Başta elle yazılmış 13 satırlık bir tablo vardı.",
            "Şimdi 53.514 gerçek ilandan üretilmiş 180 model + 40 marka aralığı.",
            "Tablo önceden üretilir; çalışma anında web ya da model çağrısı yok.",
            "25–75. yüzdelik dilim: uç ilanlar aralığı anlamsız genişletiyordu.",
            "Restoranda aynı yöntem işlemez — doğru kaynak bankanın POS verisi.",
        ],
        gorsel="img/veri.png",
        not_="""Türkiye'de satılan araç modeli birkaç yüz, hepsi bir tabloya sığıyor.
Restoran ise yüz binlerce işletme; "hepsinin fiyatını kaydet" mümkün değil.
Gerçek üründe doğru cevap bankanın kendi kart ve POS verisi — banka o işyerinde
ortalama ne harcandığını zaten biliyor. Prototipte bu veriye erişimimiz yok,
o yüzden semt × segment tahmini kullanıyoruz ve bunu sunumda açıkça söylüyoruz.""",
    ),
    # ---------------------------------------------------------------- 20
    dict(
        tip="icerik", sablon=6,
        baslik="Testlerin yakalayamadığı üç hata",
        maddeler=[
            "İki test paketi yeşildi ama aynı soruya zıt cevap veriyordu.",
            "Arayüz testi yanlış davranışı doğruluyordu — hata görünmüyordu.",
            "Bir altyapı arızası (token sınırı) “model anlamadı” gibi göründü.",
            "“Veri sette yok” dedik; yanlıştı — script veriyi eliyordu. 18 → 180 model.",
            "Test yazmak yetmiyor; testin neyi doğruladığını da sorgulamak gerekiyor.",
        ],
        not_="""Bu slayt sunumun en dürüst kısmı ve en çok soru alacak yer. İlk madde:
arayüzün kendi karar motoru kopyası backend'den farklı cevap veriyordu. 350.000
TL için biri "uygun, ihtiyaç kredisiyle olur" derken diğeri "alamazsın" diyordu.
İki paket de yeşildi çünkü arayüz testi yanlış olanı doğruluyordu. Üçüncü
maddede benim kendi yanlış teşhisim var: veri sette vardı, bizim script'imiz
iki ayrı filtreyle eliyordu.""",
    ),
    # ---------------------------------------------------------------- 21
    dict(
        tip="icerik", sablon=7,
        baslik="Yapmadıklarımız ve nedenleri",
        maddeler=[
            "Site taraması yapmadık — kullanım şartları yasaklıyor, hukuki risk.",
            "Modelin internete bağlanmasını kapalı bıraktık — maliyet ve gizlilik.",
            "Değer kaybı eğrisi kurduk, sonra sildik — güncel veri gelince gereksizdi.",
            "Karmaşıklık bedava değil: bakım, hata yüzeyi, açıklama borcu getiriyor.",
        ],
        not_="""Bir prototipte neyi yapmadığınız, yaptıklarınız kadar anlamlı. Üçüncü madde
öğretici: eski veriyi düzeltmek için yaşa göre değer kaybı eğrisi ve marka bazlı
interpolasyon kurmuştuk, çalışıyordu da. Daha güncel bir veri seti bulununca
tamamen kaldırdık. Veri yeterince güncelse basit yaklaşım karmaşık olandan daha
sağlam.""",
    ),
    # ---------------------------------------------------------------- 22
    dict(
        tip="icerik", sablon=6,
        baslik="Bilinen sınırlar",
        maddeler=[
            "Oturumlar sunucu belleğinde — bulutta sohbet arada kopabiliyor.",
            "Restoran fiyatı örnek veri; gerçek kaynak POS verisi olmalı.",
            "155 modelde sıfır fiyatı yok — kaynak ikinci el ilan seti.",
            "Faiz sabit oranlı; KKDF ve BSMV hesaba katılmıyor.",
            "Görsel model fotoğrafları banka dışına gönderiyor — sadece demo görselleri.",
        ],
        not_="""Bu bir prototip, üretime hazır ürün değil. Hepsi bilinen ve kabul edilmiş
sınırlar; her biri için ne yapılması gerektiğini de biliyoruz. Oturum saklama
en öncelikli olan: kod tarafı hazır, tek eksik paylaşımlı bir bellek servisi
bağlamak. Son madde önemli çünkü sunumda mutlaka sorulur — bunu gizlemiyoruz,
sağlık kontrolünde açıkça raporlanıyor.""",
    ),
    # ---------------------------------------------------------------- 23
    dict(
        tip="kapanis", sablon=2,
        baslik="Teşekkürler",
        altbaslik="Limitini Konuştur · Staj Projesi",
        not_="""Sırada üç somut adım var. Bir: paylaşımlı oturum saklama — bulut
ortamındaki kopmaları bitirir, kod hazır. İki: sohbet modelini açmak — altyapı
ve koruma mekanizması hazır, gerçek modelle bir kez koşulması gerekiyor. Üç:
değerlendirme koşusu — 28 test senaryosunu gerçek fotoğraflarla çalıştırıp
"kaçını doğru tanıdı" tablosu çıkarmak.

Kapanış cümlesi: yaptığımız şey basit — limiti bir sayı olmaktan çıkarıp,
gerekçesini söyleyen bir cevaba dönüştürmek.""",
    ),
]


def ozet():
    """Karakter sayılarını raporlar — kutuya sığıyor mu kontrolü için."""
    for i, s in enumerate(SLAYTLAR, 1):
        m = s.get("maddeler", [])
        toplam = sum(len(x) for x in m)
        enuzun = max((len(x) for x in m), default=0)
        isaret = "  <-- UZUN" if toplam > 460 or enuzun > 95 else ""
        print(f"  {i:2d}. {s['tip']:8s} sablon={s['sablon']}  madde={len(m)}  "
              f"toplam={toplam:4d}  enuzun={enuzun:3d}{isaret}")


if __name__ == "__main__":
    ozet()
