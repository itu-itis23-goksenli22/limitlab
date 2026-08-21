import { useEffect, useRef, useState } from "react";
import {
  UnauthorizedError,
  decideOffer,
  fetchProfiles,
  getActiveProfileId,
  setActiveProfileId,
  dismissNotification,
  fetchPendingNotification,
  fetchUserProfile,
  sendChat,
  sendLocation,
  setAccessToken,
  USE_MOCK,
} from "./api/client";
import { Composer } from "./components/Composer";
import { DecisionCard } from "./components/DecisionCard";
import { LoanSimulatorCard } from "./components/LoanSimulatorCard";
import { MessageBubble } from "./components/MessageBubble";
import { NotificationBanner } from "./components/NotificationBanner";
import { OfferList } from "./components/OfferList";
import { ProductResultCard } from "./components/ProductResultCard";
import { TokenGate } from "./components/TokenGate";
import { RestaurantResultCard } from "./components/RestaurantResultCard";
import { VehicleResultCard } from "./components/VehicleResultCard";
import { YapiKrediMark } from "./components/YapiKrediMark";
import { AgentTracker } from "./dev/AgentTracker";
import { PersonaPanel } from "./dev/PersonaPanel";
import { SessionPanel } from "./dev/SessionPanel";
import { formatTL } from "./format";
import type {
  ChatResponse,
  Decision,
  Offer,
  OfferAction,
  OfferType,
  PendingNotification,
  PriceRange,
  ProductAnalysis,
  QuickReply,
  RestaurantAnalysis,
  TurnTrace,
  UserProfile,
  VehicleAnalysis,
  VehicleCondition,
} from "./types/contract";

type Message =
  | { id: number; role: "user"; kind: "text"; text: string }
  | { id: number; role: "user"; kind: "image"; imageUrl: string; fileName: string }
  | { id: number; role: "assistant"; kind: "text"; text: string }
  | { id: number; role: "assistant"; kind: "product"; text: string; analysis: ProductAnalysis }
  | {
      id: number;
      role: "assistant";
      kind: "vehicle";
      text: string;
      analysis: VehicleAnalysis;
      price: PriceRange | null;
    }
  | {
      id: number;
      role: "assistant";
      kind: "restaurant";
      text: string;
      analysis: RestaurantAnalysis;
      estimatedTotal: number | null;
    }
  | { id: number; role: "assistant"; kind: "decision"; text: string; decision: Decision }
  | { id: number; role: "assistant"; kind: "offers"; offers: Offer[] }
  | { id: number; role: "assistant"; kind: "quickReplies"; replies: QuickReply[] }
  | { id: number; role: "assistant"; kind: "locate" }
  | {
      id: number;
      role: "assistant";
      kind: "loan";
      price: PriceRange;
      condition: VehicleCondition;
      confirmedPrice: number | null;
    };

const GREETING =
  "Merhaba! Gözüne kestirdiğin bir ürünün, aracın ya da oturduğun mekânın fotoğrafını " +
  "yükle — ya da ne düşündüğünü yaz. Ne olduğunu tahmin edip bütçene uyup uymadığına bakalım.";

let nextId = 1;
const id = () => nextId++;
const idNext = id;

export default function App() {
  const [messages, setMessages] = useState<Message[]>([
    { id: id(), role: "assistant", kind: "text", text: GREETING },
  ]);
  const [sessionId, setSessionId] = useState<string | undefined>();
  const [offerOutcome, setOfferOutcome] = useState<{
    type: OfferType;
    action: OfferAction;
  } | null>(null);
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [profiles, setProfiles] = useState<UserProfile[]>([]);
  /** Tur izleri — ürün akışına girmez, yalnızca kenar rayındaki izleyiciye. */
  const [traces, setTraces] = useState<TurnTrace[]>([]);
  const [activeProfileId, setActiveProfileIdState] = useState(getActiveProfileId());
  const [notification, setNotification] = useState<PendingNotification | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [needsToken, setNeedsToken] = useState(false);

  const chatRef = useRef<HTMLElement>(null);
  const innerRef = useRef<HTMLDivElement>(null);
  /** Yüklenen fotoğrafların blob adresleri — sohbet kapanınca serbest bırakılır. */
  const objectUrls = useRef<string[]>([]);

  useEffect(() => {
    const urls = objectUrls.current;
    return () => urls.forEach(URL.revokeObjectURL);
  }, []);

  /**
   * Senaryosu henüz bilinmeyen fotoğraf. Sunucu durumsuz (serverless) olduğu
   * için fotoğrafı saklamıyor; "ürün mü, araç mı, mekân mı?" sorusuna yanıt
   * gelince dosyayı yanıtla birlikte BİZ tekrar göndeririz. Kullanıcı fark etmez.
   */
  const pendingPhotoRef = useRef<File | null>(null);

  useEffect(() => {
    fetchUserProfile()
      .then((p) => {
        setProfile(p);
        setNeedsToken(false);
      })
      .catch((err) => {
        if (err instanceof UnauthorizedError) setNeedsToken(true);
        else setProfile(null);
      });
    fetchProfiles().then(setProfiles).catch(() => setProfiles([]));
  }, []);

  /** Demo personası değişince limitler ve sonraki kararlar ona göre. */
  const handleProfileChange = (id: string) => {
    setActiveProfileId(id);
    setActiveProfileIdState(id);
    fetchUserProfile().then(setProfile).catch(() => undefined);
    const secilen = profiles.find((p) => p.profileId === id);
    if (secilen) {
      push({
        id: idNext(),
        role: "assistant",
        kind: "text",
        text:
          `Profil değişti: ${secilen.displayName}. ` +
          `Kullanılabilir limit ${formatTL(secilen.availableLimit)}, ` +
          `aylık gelir ${formatTL(secilen.monthlyIncome)}. ` +
          "Bundan sonraki değerlendirmeler bu profille yapılır.",
      });
    }
  };

  /**
   * Teklif sunulup yanıtsız kalırsa bir süre sonra hatırlatır.
   * Gerçek push yerine mock: arayüz sunucuyu yokluyor. Tek seferlik olması
   * backend'de garanti — aynı oturum ikinci kez bildirilmiyor.
   */
  useEffect(() => {
    if (!sessionId || offerOutcome || notification) return;

    const timer = setTimeout(() => {
      fetchPendingNotification(sessionId)
        .then((n) => n && setNotification(n))
        .catch(() => undefined);
    }, 20_000);

    return () => clearTimeout(timer);
  }, [sessionId, offerOutcome, notification]);

  /**
   * Sohbeti sona kaydırır. Kart içerikleri sonradan yüklendiği için sadece mesaj
   * sayısını dinlemek yetmiyor. Kullanıcı yukarı kaydırdıysa karışmayız.
   */
  useEffect(() => {
    const el = chatRef.current;
    const inner = innerRef.current;
    if (!el || !inner) return;

    let pinned = true;
    const onUserScroll = () => {
      pinned = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
    };
    el.addEventListener("wheel", onUserScroll, { passive: true });
    el.addEventListener("touchmove", onUserScroll, { passive: true });

    const observer = new ResizeObserver(() => {
      if (pinned) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
    });
    observer.observe(inner);

    return () => {
      el.removeEventListener("wheel", onUserScroll);
      el.removeEventListener("touchmove", onUserScroll);
      observer.disconnect();
    };
  }, []);

  const push = (...items: Message[]) => setMessages((prev) => [...prev, ...items]);

  const run = async (work: () => Promise<void>) => {
    setError(null);
    setBusy(true);
    try {
      await work();
    } catch (err) {
      if (err instanceof UnauthorizedError) setNeedsToken(true);
      else setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  /** Backend'in tek zarfını sohbet mesajlarına çevirir. */
  const render = (res: ChatResponse) => {
    if (res.sessionId) setSessionId(res.sessionId);
    if (res.trace) setTraces((prev) => [...prev, res.trace!]);

    const yeni: Message[] = [];
    const metin = res.message;

    if (res.decision) {
      yeni.push(
        { id: id(), role: "assistant", kind: "decision", text: metin, decision: res.decision },
        { id: id(), role: "assistant", kind: "offers", offers: res.decision.offers },
      );
      setOfferOutcome(null);
    } else if (res.productAnalysis) {
      yeni.push({
        id: id(), role: "assistant", kind: "product",
        text: metin, analysis: res.productAnalysis,
      });
    } else if (res.restaurantAnalysis) {
      yeni.push({
        id: id(), role: "assistant", kind: "restaurant",
        text: metin, analysis: res.restaurantAnalysis, estimatedTotal: res.estimatedTotal,
      });
    } else if (res.vehicleAnalysis) {
      yeni.push({
        id: id(), role: "assistant", kind: "vehicle",
        text: metin, analysis: res.vehicleAnalysis, price: res.price,
      });
    } else {
      yeni.push({ id: id(), role: "assistant", kind: "text", text: metin });
    }

    // Araç akışında sıfır/2. el seçildiyse kredi kartını aç.
    // Tercih backend'den geliyor; sabit "used" yazmak sıfır araçta yanlış
    // fiyattan taksit hesaplatıyordu.
    if (res.scenario === "vehicle" && !res.needsClarification && res.price) {
      yeni.push({
        id: id(), role: "assistant", kind: "loan",
        price: res.price, condition: res.condition ?? "used",
        confirmedPrice: res.confirmedPrice,
      });
    }

    // Senaryo sorusu dışındaki her yanıtta bekleyen fotoğraf düşer.
    if (res.clarificationField !== "scenario") {
      pendingPhotoRef.current = null;
    }

    if (res.needsClarification && res.clarificationQuestion) {
      yeni.push({ id: id(), role: "assistant", kind: "text", text: res.clarificationQuestion });
    }

    if (res.quickReplies.length > 0) {
      yeni.push({ id: id(), role: "assistant", kind: "quickReplies", replies: res.quickReplies });
    }

    // Semt sorusunda konum kısayolu: izin tarayıcıda, butona basınca istenir (KVKK).
    if (res.scenario === "restaurant" && res.clarificationField === "district") {
      yeni.push({ id: id(), role: "assistant", kind: "locate" });
    }

    push(...yeni);
  };

  const handleSend = (text: string) => {
    push({ id: id(), role: "user", kind: "text", text });
    // Senaryo sorusu bekliyorsa fotoğraf yanıtla birlikte gider.
    const image = pendingPhotoRef.current ?? undefined;
    return run(async () => render(await sendChat({ message: text, image, sessionId })));
  };

  const handlePhoto = (file: File) => {
    push({
      id: id(), role: "user", kind: "image",
      imageUrl: URL.createObjectURL(file), fileName: file.name,
    });
    pendingPhotoRef.current = file;    return run(async () => render(await sendChat({ image: file, sessionId })));
  };

  const handleLocate = () => {
    if (!sessionId || !navigator.geolocation) return;
    push({ id: id(), role: "user", kind: "text", text: "📍 Konumumu kullan" });

    setBusy(true);
    navigator.geolocation.getCurrentPosition(
      (poz) => {
        run(async () =>
          render(await sendLocation(sessionId, poz.coords.latitude, poz.coords.longitude)),
        );
      },
      () => {
        setBusy(false);
        push({
          id: id(), role: "assistant", kind: "text",
          text: "Konum iznine erişemedim — semtini yazman yeterli.",
        });
      },
      { timeout: 8000 },
    );
  };

  const handleOffer = (offer: Offer, action: OfferAction) => {
    if (!sessionId) return;
    push({
      id: id(), role: "user", kind: "text",
      text: action === "accept" ? `${offer.title} — kabul` : "İlgilenmiyorum",
    });
    setOfferOutcome({ type: offer.type, action });
    setNotification(null);

    return run(async () => {
      const res = await decideOffer(sessionId, offer.type, action);
      push({ id: id(), role: "assistant", kind: "text", text: res.message });
    });
  };

  /** Sadece son hızlı yanıt grubu tıklanabilir. */
  const lastQuickId = [...messages].reverse().find((m) => m.kind === "quickReplies")?.id;

  if (needsToken) {
    return (
      <TokenGate
        error={error}
        onSubmit={(token) => {
          setAccessToken(token);
          setError(null);
          fetchUserProfile()
            .then((p) => {
              setProfile(p);
              setNeedsToken(false);
            })
            .catch(() => setError("Anahtar kabul edilmedi, tekrar dener misin?"));
        }}
      />
    );
  }
  /* Başlıktaki ölçer: kullanılabilir limitin toplam limite oranı. */
  const limitDoluluk =
    profile && profile.totalLimit > 0
      ? Math.round((profile.availableLimit / profile.totalLimit) * 100)
      : 0;

  return (
    /* Sahne üç sütun: kenarlarda demo/test kontrolleri, ortada ürünün
       kendisi. Kontroller bilerek `.app` ağacının DIŞINDA — ekranın
       ortasındaki sütun sevk edilecek arayüzün birebir kendisi olsun. */
    <div className="stage">
      <aside className="lab lab--left" aria-label="Demo kontrolleri">
        <PersonaPanel
          profiles={profiles}
          activeId={activeProfileId}
          disabled={busy}
          onSelect={handleProfileChange}
        />
      </aside>

      <div className="app">
        <header className="header">
          <div className="header__bar">
            <YapiKrediMark className="header__mark" />
            <div className="header__id">
              <h1 className="header__title">Limitini Konuştur</h1>
              <p className="header__subtitle">Yapı Kredi alışveriş asistanı</p>
            </div>
          </div>

          {profile && (
            <div className="header__limit">
              <div className="header__limit-head">
                <span className="header__limit-label">Kullanılabilir limit</span>
                <span className="header__limit-value">
                  {formatTL(profile.availableLimit)}
                  <span className="header__limit-total">
                    {" / "}
                    {formatTL(profile.totalLimit)}
                  </span>
                </span>
              </div>
              <div
                className="header__meter"
                role="img"
                aria-label={`Toplam limitin %${limitDoluluk} kadarı kullanılabilir`}
              >
                <span className="header__meter-fill" style={{ width: `${limitDoluluk}%` }} />
              </div>
            </div>
          )}
        </header>

        <main className="chat" ref={chatRef}>
          <div className="chat__inner" ref={innerRef}>
            {messages.map((m) => {
              switch (m.kind) {
                case "text":
                  return <MessageBubble key={m.id} role={m.role} text={m.text} />;

                case "image":
                  return (
                    <MessageBubble key={m.id} role="user">
                      <img className="photo" src={m.imageUrl} alt={m.fileName} />
                    </MessageBubble>
                  );

                case "product":
                  return (
                    <MessageBubble key={m.id} role="assistant" text={m.text}>
                      <ProductResultCard analysis={m.analysis} />
                    </MessageBubble>
                  );

                case "vehicle":
                  return (
                    <MessageBubble key={m.id} role="assistant" text={m.text}>
                      <VehicleResultCard analysis={m.analysis} price={m.price} />
                    </MessageBubble>
                  );

                case "restaurant":
                  return (
                    <MessageBubble key={m.id} role="assistant" text={m.text}>
                      <RestaurantResultCard
                        analysis={m.analysis}
                        estimatedTotal={m.estimatedTotal}
                      />
                    </MessageBubble>
                  );

                case "decision":
                  return (
                    <MessageBubble key={m.id} role="assistant">
                      <DecisionCard decision={m.decision} />
                    </MessageBubble>
                  );

                case "offers":
                  return (
                    <MessageBubble key={m.id} role="assistant">
                      <OfferList
                        offers={m.offers}
                        outcome={offerOutcome}
                        disabled={busy}
                        onDecide={handleOffer}
                      />
                    </MessageBubble>
                  );

                case "quickReplies":
                  return (
                    <MessageBubble key={m.id} role="assistant">
                      <div className="chips chips--replies">
                        {m.replies.map((r) => (
                          <button
                            key={r.value}
                            type="button"
                            className="chip"
                            disabled={busy || m.id !== lastQuickId}
                            onClick={() => handleSend(r.value)}
                          >
                            {r.label}
                          </button>
                        ))}
                      </div>
                    </MessageBubble>
                  );

                case "locate":
                  return (
                    <MessageBubble key={m.id} role="assistant">
                      <button
                        type="button"
                        className="chip"
                        disabled={busy}
                        onClick={handleLocate}
                      >
                        📍 Konumumu kullan
                      </button>
                    </MessageBubble>
                  );

                case "loan":
                  return (
                    <MessageBubble key={m.id} role="assistant">
                      <LoanSimulatorCard
                        price={m.price}
                        condition={m.condition}
                        confirmedPrice={m.confirmedPrice}
                      />
                    </MessageBubble>
                  );
              }
            })}

            {busy && (
              <MessageBubble role="assistant">
                <span className="typing"><i /><i /><i /></span>
              </MessageBubble>
            )}
          </div>
        </main>

        {notification && (
          <NotificationBanner
            notification={notification}
            onOpen={() => {
              setNotification(null);
              chatRef.current?.scrollTo({
                top: chatRef.current.scrollHeight,
                behavior: "smooth",
              });
            }}
            onDismiss={() => {
              void dismissNotification(notification.sessionId);
              setNotification(null);
            }}
          />
        )}

        {error && <p className="error">{error}</p>}

        <footer className="footer">
          <Composer disabled={busy} onSend={handleSend} onPhoto={handlePhoto} />
        </footer>
      </div>

      <aside className="lab lab--right" aria-label="Demo durumu">
        <SessionPanel
          useMock={USE_MOCK}
          sessionId={sessionId}
          profile={profile}
          messageCount={messages.length}
          busy={busy}
        />
        <AgentTracker traces={traces} />
      </aside>
    </div>
  );
}
