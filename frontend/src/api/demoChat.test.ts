import { afterEach, describe, expect, it } from "vitest";
import { demoChat, resetDemoSession } from "./demoChat";
import { setActiveProfile } from "./demoEngine";

/**
 * Sahne ön elemesi: asistan "bu ne?" diye sormadan önce fotoğrafa bakmalı.
 * Soru yalnızca kadrajda gerçekten birden fazla konu varsa sorulmalı.
 */

const foto = (name: string) => new File([new Uint8Array([1])], name, { type: "image/png" });

describe("fotoğraf yönlendirme", () => {
  it.each([
    ["bmw_3series.png", "vehicle"],
    ["nike_air_force.png", "product"],
    ["kadikoy_restoran.png", "restaurant"],
    ["blurry_car.png", "vehicle"],
  ])("apaçık %s fotoğrafını sormadan yönlendirir", async (dosya, senaryo) => {
    const res = await demoChat({ image: foto(dosya) });

    expect(res.scenario).toBe(senaryo);
    expect(res.clarificationField).not.toBe("scenario");
  });

  it("kadrajda iki konu varsa gördüklerini isimlendirerek sorar", async () => {
    const res = await demoChat({ image: foto("ayakkabi_araba_karisik.jpg") });

    expect(res.needsClarification).toBe(true);
    expect(res.clarificationField).toBe("scenario");
    expect(res.quickReplies.map((q) => q.label)).toEqual(["araba", "spor ayakkabı"]);
    expect(res.quickReplies.map((q) => q.value)).toEqual(["araç", "ürün"]);
    expect(res.clarificationQuestion).toContain("ayakkabı");
    expect(res.message).toContain("kaputunda duran spor ayakkabı");
  });

  it("hiçbir senaryoya girmeyen fotoğrafta uydurmaz, sorar", async () => {
    const res = await demoChat({ image: foto("manzara.jpg") });

    expect(res.needsClarification).toBe(true);
    expect(res.clarificationField).toBe("scenario");
  });

  it("kullanıcı ne olduğunu yazdıysa ön elemeyi atlar", async () => {
    // Dosya adı araç senaryosuna işaret ediyor ama metin ürün diyor: metin kazanır.
    const res = await demoChat({ image: foto("bmw_3series.png"), message: "şu ayakkabıyı beğendim" });

    expect(res.scenario).toBe("product");
  });

  it("belirsiz fotoğrafın senaryosu yanıtlanınca fotoğrafı yeniden istemez", async () => {
    await demoChat({ image: foto("manzara.jpg") });
    const res = await demoChat({ message: "restoran" });

    expect(res.scenario).toBe("restaurant");
    expect(res.restaurantAnalysis).not.toBeNull();
  });
});


describe("alışverişten uzaklaşma", () => {
  it("parasal zorluk bildiren kullanıcıya ürün önermez", async () => {
    const res = await demoChat({
      message: "niye beni ürün almaya zorluyorsun zaten borçlarıma zor yetişiyorum",
    });

    expect(res.scenario).toBeNull();
    expect(res.message.toLowerCase()).not.toContain("fotoğraf");
    expect(res.message).toContain("satmaya çalışmıyorum");
  });

  it("almak istemeyene ısrar etmez", async () => {
    const res = await demoChat({ message: "ben bir şey almak istemiyorum" });

    expect(res.message).toContain("ısrar etmiyorum");
    expect(res.message.toLowerCase()).not.toContain("fotoğraf");
  });

  it("akış ortasındaki sıkıntı bildirimi bekleyen soruyu geçer", async () => {
    await demoChat({ image: new File([new Uint8Array([1])], "nike.png", { type: "image/png" }) });
    const res = await demoChat({ message: "açıkçası borçlarıma zor yetişiyorum" });

    expect(res.message).toContain("satmaya çalışmıyorum");
  });

  it("anlaşılmayan mesajda alışverişe davet etmez", async () => {
    const res = await demoChat({ message: "bugün hava çok güzel" });

    expect(res.message).not.toContain("ne almak istediğini");
    expect(res.message).toContain("bütçene");
  });
});

describe("yüksek öncelikli niyetler", () => {
  it("güvenlik olayını bekleyen soruya yanıt saymaz", async () => {
    await demoChat({ image: foto("kadikoy_restoran.png"), message: "restoran" });
    const res = await demoChat({ message: "kartım çalındı" });

    expect(res.message.toLowerCase()).toContain("güvenlik");
    expect(res.restaurantAnalysis?.district).not.toBe("kartım çalındı");
  });

  it("kumar harcamasını finanse etmez", async () => {
    const res = await demoChat({ message: "iddaa için limit lazım" });

    expect(res.message).toContain("yapmıyorum");
    expect(res.message).toContain("YEDAM");
  });

  it("kredi sorusunu karar motoruyla yanıtlar", async () => {
    const res = await demoChat({ message: "50000 TL kredi çekersem ne öderim" });

    expect(res.message).toContain("50.000 TL");
    expect(res.message).toContain("taksit");
  });

  it("vadeyi kredi tutarı sanmaz", async () => {
    const res = await demoChat({ message: "36 ay vade ile ne öderim" });

    expect(res.message).toContain("ne kadarlık");
  });
});

describe("onay ve nezaket", () => {
  it("evet önerilen ürün fiyatını onaylar", async () => {
    const ilk = await demoChat({ image: foto("nike_air_force.png"), message: "ayakkabı" });
    const res = await demoChat({ message: "evet" });

    expect(ilk.estimatedTotal).not.toBeNull();
    expect(res.decision).not.toBeNull();
    expect(res.estimatedTotal).toBe(ilk.estimatedTotal);
  });

  it("hayır soruyu tekrarlar, yanıt saymaz", async () => {
    await demoChat({ image: foto("nike_air_force.png"), message: "ayakkabı" });
    const res = await demoChat({ message: "hayır" });

    expect(res.decision).toBeNull();
    expect(res.needsClarification).toBe(true);
    expect(res.message).toContain("düzeltelim");
  });

  it("teşekkür bekleyen soruyu düşürmez", async () => {
    await demoChat({ image: foto("nike_air_force.png"), message: "ayakkabı" });
    const res = await demoChat({ message: "teşekkürler" });

    expect(res.message).toContain("Rica ederim");
    expect(res.clarificationQuestion).not.toBeNull();
  });

  it("evet tahmin edilen semti onaylar", async () => {
    await demoChat({ image: foto("kadikoy_restoran.png"), message: "restoran" });
    const res = await demoChat({ message: "evet" });

    expect(res.restaurantAnalysis?.district).not.toBe("evet");
    expect(res.clarificationField).not.toBe("district");
  });
});

describe("yeni oturum", () => {
  it("bekleyen soruyu ve senaryoyu temizler", async () => {
    // Sıfırlanmazsa "yeni sohbet" eski akışın ortasında devam ediyor: kullanıcı
    // hiç fotoğraf yüklemeden araç akışının bekleyen sorusuyla karşılaşıyordu.
    const once = await demoChat({ image: foto("bmw_3series.png") });
    expect(once.needsClarification).toBe(true);

    resetDemoSession();
    const sonra = await demoChat({ message: "merhaba" });

    expect(sonra.scenario).toBeNull();
    expect(sonra.needsClarification).toBe(false);
    expect(sonra.vehicleAnalysis).toBeNull();
  });

  it("sıfırlamadan sonra yüklenen fotoğraf yeni akışı başlatır", async () => {
    await demoChat({ image: foto("bmw_3series.png") });
    resetDemoSession();
    const res = await demoChat({ image: foto("nike_air_force.png") });

    expect(res.scenario).toBe("product");
    expect(res.productAnalysis?.brand).toBe("Nike");
  });
});

describe("müşteriye adıyla seslenme", () => {
  // Demo derlemesinde sunucu yok: hitap eden de, personayı bilen de bu motor.
  afterEach(() => {
    setActiveProfile("orta");
    resetDemoSession();
  });

  it("karşılama ve teşekkür seçili müşterinin adını kullanır", async () => {
    setActiveProfile("dar");

    expect((await demoChat({ message: "merhaba" })).message).toContain("Elif");
    expect((await demoChat({ message: "teşekkürler" })).message).toContain("Elif");
  });

  it("kararı adla açar ama karar kartının başlığına dokunmaz", async () => {
    setActiveProfile("genis");
    await demoChat({ image: foto("nike_air_force.png"), message: "ayakkabı" });

    const res = await demoChat({ message: "4500" });

    expect(res.message.startsWith("Ayla,")).toBe(true);
    expect(res.decision?.headline.startsWith("Ayla")).toBe(false);
  });

  it("persona değişince eski müşterinin adıyla seslenmez", async () => {
    setActiveProfile("emekli");
    const mehmet = await demoChat({ message: "merhaba" });

    setActiveProfile("serbest");
    const deniz = await demoChat({ message: "merhaba" });

    expect(mehmet.message).toContain("Mehmet");
    expect(deniz.message).toContain("Deniz");
    expect(deniz.message).not.toContain("Mehmet");
  });

  it("limit özeti seçili müşterinin adı ve rakamlarıyla okunur", async () => {
    setActiveProfile("dar");

    const res = await demoChat({ message: "limitim ne kadar" });

    expect(res.message.startsWith("Elif,")).toBe(true);
    expect(res.message).toContain("8.000 TL");
    expect(res.message).not.toContain("32.000 TL");
  });
});
