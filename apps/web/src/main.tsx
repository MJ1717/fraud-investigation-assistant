import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

type Message = { role: "user" | "assistant"; content: string };
type Run = { run_id: string; preview: string };
type Auth = "checking" | "guest" | "signed-in";

async function api(path: string, options?: RequestInit) {
  const response = await fetch("/api/" + path, { cache: "no-store", ...options });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    let message = typeof data.detail === "string" ? data.detail : "Request failed. Please try again.";
    if (response.status === 429) message = "Too many attempts. Try again in " + response.headers.get("Retry-After") + " seconds.";
    throw new ApiError(message, response.status);
  }
  return response.json();
}

class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

function post(body: unknown): RequestInit {
  return { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

function App() {
  const [auth, setAuth] = useState<Auth>("checking");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  useEffect(() => {
    api("access").then(() => setAuth("signed-in")).catch(e => {
      if (!(e instanceof ApiError && e.status === 401)) setError("Could not reach the workspace.");
      setAuth("guest");
    });
  }, []);

  async function login(event: FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    try {
      await api("access", post({ passcode: password }));
      setPassword("");
      setAuth("signed-in");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Sign-in failed.");
    } finally { setSubmitting(false); }
  }

  return <main>
    <header><span className="mark" aria-hidden="true">↗</span> Team 5 <span className="divider">/</span> Phishing links</header>
    {auth === "checking" ? <p className="workspace" role="status">Checking access…</p> :
      auth === "signed-in" ? <Workspace onExit={() => { setError(""); setAuth("guest"); }} /> :
      <section className="workspace login"><h1>Shared workspace</h1>
        <p className="intro">Enter the team password to open the investigation chat.</p>
        <form className="panel" onSubmit={login}>
          <label htmlFor="password">Password</label>
          <div className="compose"><input id="password" type="password" autoComplete="current-password"
            required value={password} onChange={e => setPassword(e.target.value)} />
            <button disabled={submitting || !password}>Sign in</button></div>
          {error && <p role="alert" className="error">{error}</p>}
        </form>
      </section>}
  </main>;
}

function Workspace({ onExit }: { onExit: () => void }) {
  const [runs, setRuns] = useState<Run[]>([]);
  const [runId, setRunId] = useState<string | null>(() => new URLSearchParams(location.search).get("run"));
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(true);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  const [health, setHealth] = useState("Checking…");
  const requestId = useRef<string | null>(null);
  const log = useRef<HTMLDivElement>(null);
  const handleError = useCallback((e: unknown) => {
    if (e instanceof ApiError && e.status === 401) onExit();
    else setError(e instanceof Error ? e.message : "Could not reach the workspace.");
  }, [onExit]);

  async function refreshRuns() { setRuns((await api("runs")).runs); }
  async function checkHealth() {
    try { await api("health/db"); setHealth("Connected"); }
    catch (e) {
      setHealth("Unavailable");
      if (e instanceof ApiError && e.status === 401) handleError(e);
    }
  }
  function select(id: string | null) {
    const url = new URL(location.href);
    if (id) url.searchParams.set("run", id); else url.searchParams.delete("run");
    history.replaceState(null, "", url);
    setRunId(id);
  }

  async function open(id: string | null) {
    setBusy(true);
    setReady(false);
    setError("");
    try {
      const history = id ? (await api("runs/" + encodeURIComponent(id))).messages : [];
      select(id);
      setMessages(history);
      setDraft("");
      requestId.current = null;
      setReady(true);
    } catch (e) { handleError(e); }
    finally { setBusy(false); }
  }

  useEffect(() => {
    void open(runId);
    void refreshRuns().catch(handleError);
    void checkHealth();
    const refresh = () => { void refreshRuns().catch(handleError); };
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, []);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [messages]);

  async function send(event: FormEvent) {
    event.preventDefault();
    const message = draft.trim();
    if (!message || busy || !ready) return;
    setBusy(true);
    setError("");
    requestId.current ??= crypto.randomUUID();
    try {
      const data = await api("chat", post({ message, run_id: runId, client_request_id: requestId.current }));
      select(data.run_id);
      setDraft("");
      requestId.current = null;
      setMessages((await api("runs/" + data.run_id)).messages);
      await refreshRuns();
    } catch (e) { handleError(e); }
    finally { setBusy(false); }
  }
  async function logout() {
    try { await api("access", { method: "DELETE" }); onExit(); }
    catch (e) { handleError(e); }
  }

  return <section className="workspace">
    <div className="toolbar"><h1>Investigation chat</h1><button className="secondary" onClick={logout}>Sign out</button></div>
    <section aria-label="Shared runs" className="run-selector">
      <div><label htmlFor="runs">Shared runs</label>
        <select id="runs" value={runId ?? ""} disabled={busy} onChange={e => void open(e.target.value || null)}>
          <option value="">New run</option>
          {runs.map(run => <option key={run.run_id} value={run.run_id}>{run.preview}</option>)}
        </select></div>
      <button type="button" className="secondary" disabled={busy} onClick={() => void open(null)}>New run</button>
    </section>
    {error && <p role="alert" className="error">{error}</p>}
    <section className="panel" aria-label="Chat">
      <div className="transcript" ref={log} role="log" aria-label="Run messages">
        {!messages.length && <p className="empty">{busy ? "Loading…" : "Type a message to start a shared run."}</p>}
        {messages.map((m, i) => <div className="turn" key={i}><strong>
          {m.role === "user" ? "Team" : "FastAPI · Setup reply"}</strong><p>{m.content}</p></div>)}
      </div>
      <form onSubmit={send}><label htmlFor="message">Message</label>
        <div className="compose"><input id="message" value={draft} readOnly={busy} maxLength={10000}
          onChange={e => { setDraft(e.target.value); requestId.current = null; }} placeholder="Type a message…" autoComplete="off" />
          <button disabled={!draft.trim() || busy || !ready}>Send</button></div>
      </form>
    </section>
    <section className="database" aria-label="Database health"><div><h2>PostgreSQL</h2>
      <div role="status"><span className={"dot " + (health === "Connected" ? "good" : "")} />{health}</div></div>
      <button className="secondary" onClick={checkHealth}>Check again</button></section>
  </section>;
}

createRoot(document.getElementById("root")!).render(<App />);
