import { useEffect, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

type Message = { author: "You" | "FastAPI"; text: string };
type Health = "Checking…" | "Connected" | "Unavailable" | "API unreachable";

function App() {
  const [draft, setDraft] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [conversation, setConversation] = useState<string>();
  const [sending, setSending] = useState(false);
  const [chatError, setChatError] = useState("");
  const [health, setHealth] = useState<Health>("Checking…");
  const [healthHint, setHealthHint] = useState("");
  const log = useRef<HTMLDivElement>(null);

  async function checkDatabase() {
    setHealth("Checking…");
    setHealthHint("");
    try {
      const response = await fetch("/api/health/db", { cache: "no-store" });
      const data = await response.json();
      if (response.ok && data.status === "connected") {
        setHealth("Connected");
      } else if (response.status === 503) {
        setHealth("Unavailable");
        setHealthHint(data.detail);
      } else {
        throw new Error();
      }
    } catch {
      setHealth("API unreachable");
      setHealthHint("Start FastAPI, then check again.");
    }
  }

  useEffect(() => { void checkDatabase(); }, []);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [messages]);

  async function send(event: FormEvent) {
    event.preventDefault();
    const message = draft.trim();
    if (!message || sending) return;
    setSending(true);
    setChatError("");
    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message, conversation_id: conversation, client_request_id: crypto.randomUUID(),
        }),
      });
      if (!response.ok) throw new Error();
      const data = await response.json();
      setConversation(data.conversation_id);
      setMessages(previous => [...previous, { author: "You", text: message }, { author: "FastAPI", text: data.reply }]);
      setDraft("");
    } catch {
      setChatError("Message could not be sent. Check that FastAPI is running and try again.");
    } finally {
      setSending(false);
    }
  }

  return <main>
    <header><span className="mark" aria-hidden="true">↗</span> Team 5 <span className="divider">/</span> Phishing links</header>
    <section className="workspace">
      <h1>Investigation chat</h1>
      <p className="intro">Send a message to check your local FastAPI connection.</p>
      <section className="panel" aria-label="Chat">
        <div className="transcript" ref={log} role="log" aria-label="Conversation">
          {!messages.length && <p className="empty">Type “hello” to start.</p>}
          {messages.map((m, i) => <div className="turn" key={i}><strong>{m.author === "FastAPI" ? "FastAPI · Setup reply" : m.author}</strong><p>{m.text}</p></div>)}
        </div>
        <form onSubmit={send}><label htmlFor="message">Message</label>
          <div className="compose"><input id="message" value={draft} readOnly={sending} maxLength={10000}
            onChange={e => setDraft(e.target.value)} placeholder="Type a message…" autoComplete="off" />
          <button disabled={!draft.trim() || sending}>{sending ? "Sending…" : "Send"}</button></div>
          {chatError && <p className="error" role="alert">{chatError}</p>}
        </form>
      </section>
      <section className="database" aria-label="Database health"><div><h2>PostgreSQL</h2>
        <div role="status"><span className={'dot ' + (health === "Connected" ? "good" : "")}></span>{health}
        {healthHint && <p>{healthHint}</p>}</div></div>
        <button className="secondary" onClick={checkDatabase} disabled={health === "Checking…"}>Check again</button>
      </section>
    </section>
  </main>;
}

createRoot(document.getElementById("root")!).render(<App />);
