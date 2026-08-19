import { useEffect, useRef, useState } from "react";
import {
  analyzeProduct,
  analyzeVehicle,
  clarifyProduct,
  clarifyVehicle,
  confirmPrice,
  decideOffer,
  fetchUserProfile,
  USE_MOCK,
} from "./api/client";
import { ClarificationPrompt } from "./components/ClarificationPrompt";
import { DecisionCard } from "./components/DecisionCard";
import { LoanSimulatorCard } from "./components/LoanSimulatorCard";
import { MessageBubble } from "./components/MessageBubble";
import { OfferList } from "./components/OfferList";
import { PhotoUpload } from "./components/PhotoUpload";
import { PriceConfirmPrompt } from "./components/PriceConfirmPrompt";
import { ProductResultCard } from "./components/ProductResultCard";
import { ScenarioPicker, type Scenario } from "./components/ScenarioPicker";
import { VehicleResultCard } from "./components/VehicleResultCard";
import { formatTL } from "./format";
import type {
  ClarificationField,
  Decision,
  Offer,
  OfferAction,
  OfferType,
  PriceRange,
  ProductAnalysis,
  ProductAnalyzeResponse,
  ProductClarificationField,
  UserProfile,
  VehicleAnalysis,
  VehicleAnalyzeResponse,
  VehicleCondition,
} from "./types/contract";

type Message =
  | { id: number; role: "user"; kind: "text"; text: string }
  | { id: number; role: "user"; kind: "image"; imageUrl: string; fileName: string }
  | { id: number; role: "assistant"; kind: "text"; text: string }
  | {
      id: number;
      role: "assistant";
      kind: "vehicle";
      text: string;
      analysis: VehicleAnalysis;
      price: PriceRange | null;
    }
  | { id: number; role: "assistant"; kind: "product"; text: string; analysis: ProductAnalysis }
  | {
      id: number;
      role: "assistant";
      kind: "clarify";
      scenario: Scenario;
      field: ClarificationField | ProductClarificationField;
      question: string;
    }
  | {
      id: number;
      role: "assistant";
      kind: "priceConfirm";
      question: string;
      suggestedPrice: number | null;
    }
  | { id: number; role: "assistant"; kind: "decision"; text: string; decision: Decision }
  | { id: number; role: "assistant"; kind: "offers"; offers: Offer[] }
  | {
      id: number;
      role: "assistant";
      kind: "loan";
      price: PriceRange;
      condition: VehicleCondition;
    };

const GREETING =
  "Merhaba! Gözüne kestirdiğin bir ürünün ya da aracın fotoğrafını yükle — ne olduğunu " +
  "tahmin edip fiyatını konuşalım, sonra bütçene uyup uymadığına birlikte bakalım.";

let nextId = 1;
const id = () => nextId++;

export default function App() {
  const [messages, setMessages] = useState<Message[]>([
    { id: id(), role: "assistant", kind: "text", text: GREETING },
  ]);
  const [scenario, setScenario] = useState<Scenario>("product");
  const [sessionId, setSessionId] = useState<string | undefined>();
  const [offerOutcome, setOfferOutcome] = useState<{
    type: OfferType;
    action: OfferAction;
  } | null>(null);
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const chatRef = useRef<HTMLElement>(null);
  const innerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetchUserProfile().then(setProfile).catch(() => setProfile(null));
  }, []);

  /**
   * Sohbeti sona kaydırır. Kart içerikleri (kredi tablosu, fotoğraf) sonradan
   * yüklendiği için sadece mesaj sayısını dinlemek yetmiyor — içerik yüksekliği
   * her değiştiğinde tekrar kaydırıyoruz. Kullanıcı yukarı kaydırdıysa karışmayız.
   */
  useEffect(() => {
    const el = chatRef.current;
    const inner = innerRef.current;
    if (!el || !inner) return;

    // Not: "scroll" olayını dinleyemiyoruz — smooth kaydırma sırasında da tetiklenir
    // ve kendi kaydırmamızı kullanıcı hareketi sanardık.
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
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  // --- Araç senaryosu --------------------------------------------------

  const renderVehicle = (res: VehicleAnalyzeResponse) => {
    setSessionId(res.sessionId);
    const yeni: Message[] = [
      {
        id: id(),
        role: "assistant",
        kind: "vehicle",
        text: res.message,
        analysis: res.analysis,
        price: res.price,
      },
    ];
    if (res.needsClarification && res.clarificationField && res.clarificationQuestion) {
      yeni.push({
        id: id(),
        role: "assistant",
        kind: "clarify",
        scenario: "vehicle",
        field: res.clarificationField,
        question: res.clarificationQuestion,
      });
    }
    push(...yeni);
  };

  // --- Ürün senaryosu --------------------------------------------------

  const renderProduct = (res: ProductAnalyzeResponse) => {
    setSessionId(res.sessionId);
    const yeni: Message[] = [];

    if (res.decision) {
      yeni.push(
        {
          id: id(),
          role: "assistant",
          kind: "decision",
          text: res.message,
          decision: res.decision,
        },
        { id: id(), role: "assistant", kind: "offers", offers: res.decision.offers },
      );
    } else {
      yeni.push({
        id: id(),
        role: "assistant",
        kind: "product",
        text: res.message,
        analysis: res.analysis,
      });

      if (res.clarificationField === "price") {
        yeni.push({
          id: id(),
          role: "assistant",
          kind: "priceConfirm",
          question: res.clarificationQuestion ?? "Bu ürünün fiyatı ne kadardı?",
          suggestedPrice: res.suggestedPrice,
        });
      } else if (res.needsClarification && res.clarificationField && res.clarificationQuestion) {
        yeni.push({
          id: id(),
          role: "assistant",
          kind: "clarify",
          scenario: "product",
          field: res.clarificationField,
          question: res.clarificationQuestion,
        });
      }
    }

    push(...yeni);
  };

  // --- Kullanıcı eylemleri ---------------------------------------------

  const handlePhoto = (file: File) => {
    push({
      id: id(),
      role: "user",
      kind: "image",
      imageUrl: URL.createObjectURL(file),
      fileName: file.name,
    });
    setOfferOutcome(null);

    return run(async () => {
      if (scenario === "vehicle") {
        renderVehicle(await analyzeVehicle(file, sessionId));
      } else {
        renderProduct(await analyzeProduct(file));
      }
    });
  };

  const handleAnswer = (
    msgScenario: Scenario,
    field: ClarificationField | ProductClarificationField,
    value: string,
    label: string,
  ) => {
    if (!sessionId) return;
    push({ id: id(), role: "user", kind: "text", text: label });

    return run(async () => {
      if (msgScenario === "product") {
        renderProduct(
          await clarifyProduct(sessionId, field as ProductClarificationField, value),
        );
        return;
      }

      const res = await clarifyVehicle(sessionId, field as ClarificationField, value);
      if (field === "condition" && res.price) {
        push(
          { id: id(), role: "assistant", kind: "text", text: res.message },
          {
            id: id(),
            role: "assistant",
            kind: "loan",
            price: res.price,
            condition: value as VehicleCondition,
          },
        );
      } else {
        renderVehicle(res);
      }
    });
  };

  const handlePriceConfirm = (price: number, label: string) => {
    if (!sessionId) return;
    push({ id: id(), role: "user", kind: "text", text: label });
    return run(async () => renderProduct(await confirmPrice(sessionId, price)));
  };

  const handleOffer = (offer: Offer, action: OfferAction) => {
    if (!sessionId) return;
    push({
      id: id(),
      role: "user",
      kind: "text",
      text: action === "accept" ? `${offer.title} — kabul` : "İlgilenmiyorum",
    });
    setOfferOutcome({ type: offer.type, action });

    return run(async () => {
      const res = await decideOffer(sessionId, offer.type, action);
      push({ id: id(), role: "assistant", kind: "text", text: res.message });
    });
  };

  /** Sadece son soru yanıtlanabilir; eskiler pasifleşir. */
  const lastPromptId = [...messages]
    .reverse()
    .find((m) => m.kind === "clarify" || m.kind === "priceConfirm")?.id;

  return (
    <div className="app">
      <header className="header">
        <div>
          <h1 className="header__title">Limitini Konuştur</h1>
          <p className="header__subtitle">
            {profile
              ? `Kullanılabilir limit ${formatTL(profile.availableLimit)}`
              : "Prototip"}
          </p>
        </div>
        {USE_MOCK && <span className="header__flag">mock veri</span>}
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

              case "vehicle":
                return (
                  <MessageBubble key={m.id} role="assistant" text={m.text}>
                    <VehicleResultCard analysis={m.analysis} price={m.price} />
                  </MessageBubble>
                );

              case "product":
                return (
                  <MessageBubble key={m.id} role="assistant" text={m.text}>
                    <ProductResultCard analysis={m.analysis} />
                  </MessageBubble>
                );

              case "clarify":
                return (
                  <MessageBubble key={m.id} role="assistant">
                    <ClarificationPrompt
                      field={m.field}
                      question={m.question}
                      disabled={busy || m.id !== lastPromptId}
                      onAnswer={(value, label) =>
                        handleAnswer(m.scenario, m.field, value, label)
                      }
                    />
                  </MessageBubble>
                );

              case "priceConfirm":
                return (
                  <MessageBubble key={m.id} role="assistant">
                    <PriceConfirmPrompt
                      question={m.question}
                      suggestedPrice={m.suggestedPrice}
                      disabled={busy || m.id !== lastPromptId}
                      onConfirm={handlePriceConfirm}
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

              case "loan":
                return (
                  <MessageBubble key={m.id} role="assistant">
                    <LoanSimulatorCard price={m.price} condition={m.condition} />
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

      {error && <p className="error">{error}</p>}

      <footer className="footer">
        <ScenarioPicker value={scenario} disabled={busy} onChange={setScenario} />
        <PhotoUpload disabled={busy} onSelect={handlePhoto} scenario={scenario} />
      </footer>
    </div>
  );
}
