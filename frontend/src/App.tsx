import { useEffect, useRef, useState } from "react";
import { analyzeVehicle, clarifyVehicle, USE_MOCK } from "./api/client";
import { ClarificationPrompt } from "./components/ClarificationPrompt";
import { LoanSimulatorCard } from "./components/LoanSimulatorCard";
import { MessageBubble } from "./components/MessageBubble";
import { PhotoUpload } from "./components/PhotoUpload";
import { VehicleResultCard } from "./components/VehicleResultCard";
import type {
  ClarificationField,
  PriceRange,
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
  | {
      id: number;
      role: "assistant";
      kind: "clarify";
      field: ClarificationField;
      question: string;
    }
  | {
      id: number;
      role: "assistant";
      kind: "loan";
      price: PriceRange;
      condition: VehicleCondition;
    };

const GREETING =
  "Merhaba! Gözüne kestirdiğin bir aracın fotoğrafını yükle — hangi araç olduğunu tahmin edip " +
  "fiyat aralığını ve taşıt kredisi taksitini birlikte konuşalım.";

let nextId = 1;
const id = () => nextId++;

export default function App() {
  const [messages, setMessages] = useState<Message[]>([
    { id: id(), role: "assistant", kind: "text", text: GREETING },
  ]);
  const [sessionId, setSessionId] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const chatRef = useRef<HTMLElement>(null);
  const innerRef = useRef<HTMLDivElement>(null);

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
    // ve kendi kaydırmamızı kullanıcı hareketi sanardık. Bu yüzden doğrudan
    // kullanıcı girdisini dinliyoruz.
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

  /** Backend yanıtını sohbet mesajlarına çevirir. */
  const renderResponse = (res: VehicleAnalyzeResponse) => {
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
        field: res.clarificationField,
        question: res.clarificationQuestion,
      });
    }

    push(...yeni);
  };

  const handlePhoto = async (file: File) => {
    setError(null);
    push({
      id: id(),
      role: "user",
      kind: "image",
      imageUrl: URL.createObjectURL(file),
      fileName: file.name,
    });

    setBusy(true);
    try {
      renderResponse(await analyzeVehicle(file, sessionId));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleAnswer = async (
    field: ClarificationField,
    value: string,
    label: string,
  ) => {
    if (!sessionId) return;
    setError(null);
    push({ id: id(), role: "user", kind: "text", text: label });

    setBusy(true);
    try {
      const res = await clarifyVehicle(sessionId, field, value);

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
        renderResponse(res);
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  /** Sadece son clarification sorusu yanıtlanabilir. */
  const lastClarifyId = [...messages].reverse().find((m) => m.kind === "clarify")?.id;

  return (
    <div className="app">
      <header className="header">
        <div>
          <h1 className="header__title">Limitini Konuştur</h1>
          <p className="header__subtitle">Araç senaryosu · prototip</p>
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

            case "clarify":
              return (
                <MessageBubble key={m.id} role="assistant">
                  <ClarificationPrompt
                    field={m.field}
                    question={m.question}
                    disabled={busy || m.id !== lastClarifyId}
                    onAnswer={(value, label) => handleAnswer(m.field, value, label)}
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
        <PhotoUpload disabled={busy} onSelect={handlePhoto} />
      </footer>
    </div>
  );
}
