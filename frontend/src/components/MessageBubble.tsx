import type { ReactNode } from "react";

interface Props {
  role: "user" | "assistant";
  text?: string;
  children?: ReactNode;
}

export function MessageBubble({ role, text, children }: Props) {
  return (
    <div className={`row row--${role}`}>
      {role === "assistant" && <div className="avatar">A</div>}
      <div className={`bubble bubble--${role}`}>
        {text && <p className="bubble__text">{text}</p>}
        {children}
      </div>
    </div>
  );
}
