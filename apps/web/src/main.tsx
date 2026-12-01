import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import { api, ApiError, post, sendTurn, stages, type Submission } from "./chat-api";
import { Cases, Finding, type Check } from "./cases";
import { caseListUrl, caseUrl, chatUrl, currentPage, navigate, PageLink, recordRun } from "./navigation";
import "./style.css";

type Message = { role: "user" | "assistant"; content: string; client_request_id?: string; tool_results?: Check[]; case_id?: string | null };
type Run = { run_id: string; preview: string };
type ChatMode = "live" | "offline";
type Auth = "checking" | "guest" | "signed-in";

function Mark() { return <span className="mark" aria-hidden="true"><i /></span>; }

function AssistantLabel() {
  return <div className="actor"><span className="aperture" aria-hidden="true">✳</span>Assistant</div>;
}

function CheckDetails({ checks, caseId }: { checks?: Check[]; caseId?: string | null }) {
  if (!checks?.length) return null;
  return <details className="evidence"><summary>View check details</summary>
    {checks.map((check, i) => {
      const result = check.result;
      const prediction = result?.prediction;
      const subject = prediction?.host || check.arguments?.url || "Message classifier";
      return <div className="check" key={i}><b>{subject}</b>
        <Finding result={result}/>
      </div>;
    })}{caseId && <PageLink href={caseUrl(caseId)}>View case</PageLink>}</details>;
}

function App() {
  const [mode, setMode] = useState<ChatMode>("offline");
  const [auth, setAuth] = useState<Auth>("checking");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  useEffect(() => {
    api("access").then(data => { setMode(data.chat_mode); setAuth("signed-in"); }).catch(e => {
      if (!(e instanceof ApiError && e.status === 401)) setError("Could not reach the workspace.");
      setAuth("guest");
    });
  }, []);

  async function login(event: FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    try {
      const data = await api("access", post({ passcode: password }));
      setMode(data.chat_mode);
      setPassword("");
      setAuth("signed-in");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Sign-in failed.");
    } finally { setSubmitting(false); }
  }

  const exit = useCallback(() => { setError(""); setAuth("guest"); }, []);
  return <main>
    <header><div className="wordmark"><Mark />Team 5</div><span>Shared workspace</span></header>
    {auth === "checking" ? <p className="workspace" role="status">Checking access…</p> :
      auth === "signed-in" ? <Workspace mode={mode} onExit={exit} /> :
      <section className="workspace login"><span className="kicker">Shared workspace</span><h1>Investigation chat</h1>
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

function Workspace({ onExit, mode }: { onExit: () => void; mode: ChatMode }) {
  const [page, setPage] = useState(currentPage);
  const [sending, setSending] = useState<string[]>([]);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const change = () => setPage(currentPage());
    window.addEventListener("popstate", change);
    return () => window.removeEventListener("popstate", change);
  }, []);
  const inFlight = useCallback((key: string, active: boolean) => {
    setSending(keys => active ? [...keys, key] : keys.filter(k => k !== key));
  }, []);
  const saved = useCallback(() => setRevision(n => n + 1), []);
  // Keep a submitting chat mounted even when a teammate opens another case's original run.
  const panels = [...new Set([page.chatKey, ...sending])];
  return <>
    <nav className="workspace-nav" aria-label="Workspace">
      <PageLink href={chatUrl(page.runId)} aria-current={!page.cases ? "page" : undefined}>Chat</PageLink>
      <PageLink href={caseListUrl} aria-current={page.cases ? "page" : undefined}>Saved cases</PageLink>
    </nav>
    {panels.map(key => <div key={key} hidden={page.cases || key !== page.chatKey}>
      <Chat mode={mode} onExit={onExit} chatKey={key} inFlight={inFlight} onSaved={saved}/>
    </div>)}
    {page.cases && <Cases key={page.caseId ?? "list"} id={page.caseId} revision={page.caseId ? 0 : revision} onExit={onExit}/>}
  </>;
}

function Chat({onExit, mode, chatKey, inFlight, onSaved}: {
  onExit: () => void; mode: ChatMode; chatKey: string; inFlight: (key: string, active: boolean) => void; onSaved: () => void;
}) {
  const [runs, setRuns] = useState<Run[]>([]);
  const [runId, setRunId] = useState<string | null>(() => chatKey.startsWith("draft:") ? sessionStorage.getItem(chatKey) : chatKey);
  const [messages, setMessages] = useState<Message[]>([]);
  const [pending, setPending] = useState<Submission | null>(null);
  const [stage, setStage] = useState<keyof typeof stages>("thinking");
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(true);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  const [health, setHealth] = useState("Checking…");
  const requestId = useRef<string | null>(null);
  const log = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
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
  const draftKey = "chatDraft:" + (runId ?? chatKey);
  const pendingKey = "chatPending:" + (runId ?? chatKey);
  async function open(id: string | null) {
    setBusy(true);
    setReady(false);
    setError("");
    try {
      const history = id ? (await api("runs/" + encodeURIComponent(id))).messages : [];

      setMessages(history);
      const saved = JSON.parse(sessionStorage.getItem(pendingKey) || sessionStorage.getItem("pendingChat") || "null");
      const completed = saved && history.some((m: Message) =>
        m.role === "assistant" && m.client_request_id === saved.client_request_id);
      const pending = saved?.run_id === id && !completed ? saved : null;
      if (completed) {
        sessionStorage.removeItem(pendingKey);
        sessionStorage.removeItem(draftKey);
      }
      if (saved?.run_id === id) {
        if (pending) sessionStorage.setItem(pendingKey, JSON.stringify(pending));
        sessionStorage.removeItem("pendingChat");
      }
      setDraft(pending?.message ?? sessionStorage.getItem(draftKey) ?? "");
      requestId.current = pending?.client_request_id ?? null;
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
  }, [messages, pending, stage]);

  async function send(event: FormEvent) {
    event.preventDefault();
    const message = draft;
    if (!message.trim() || busy || !ready) return;
    setBusy(true);
    setError("");
    inFlight(chatKey, true);
    requestId.current ??= crypto.randomUUID();
    try {
      const turn = { message, run_id: runId, client_request_id: requestId.current };
      sessionStorage.setItem(pendingKey, JSON.stringify(turn));
      setStage("thinking");
      setPending(turn);
      const data = await sendTurn(turn, setStage);
      setStage("restoring");
      setMessages((await api("runs/" + data.run_id)).messages);
      setPending(null);
      sessionStorage.removeItem(pendingKey);
      sessionStorage.removeItem(draftKey);
      setRunId(data.run_id);
      recordRun(chatKey, data.run_id);
      if (data.case_id) onSaved();
      setDraft("");
      requestId.current = null;
      await refreshRuns();
    } catch (e) { handleError(e); }
    finally { setPending(null); setBusy(false); inFlight(chatKey, false); }
  }
  async function logout() {
    try { await api("access", { method: "DELETE" }); onExit(); }
    catch (e) { handleError(e); }
  }

  const opening = messages.find(m => m.role === "user")?.content || pending?.message;
  const checks = messages.find(m => m.role === "assistant")?.tool_results;
  const host = checks?.length === 1 ? checks[0].result?.prediction?.host : undefined;
  const title = host ? host + " link check" : opening;
  const showPendingUser = pending && !messages.some(m =>
    m.role === "user" && m.client_request_id === pending.client_request_id);
  const samples = [
    ["Check a link", "https://example.org"],
    ["Check a message", "Is this a scam? “Claim your free prize”"],
    ["Search reports", "Have we seen example.org before?"],
  ];
  function edit(value: string) {
    setDraft(value);
    requestId.current = null;
    sessionStorage.removeItem(pendingKey);
    if (value) sessionStorage.setItem(draftKey, value);
    else sessionStorage.removeItem(draftKey);
  }

  return <section className="workspace chat">
    <div className="tools">
      <span className="kicker">Investigation chat</span>
      <div className="actions">
        <label className="sr-only" htmlFor="runs">Shared runs</label>
        <select id="runs" value={runId ?? ""} disabled={busy} onChange={e => navigate(chatUrl(e.target.value || null), !e.target.value)}>
          <option value="">Shared runs</option>
          {runs.map(run => <option key={run.run_id} value={run.run_id}>{run.preview}</option>)}
        </select>
        <button className="secondary" disabled={busy} onClick={() => navigate(chatUrl(null), true)}>＋ New run</button>
      </div>
    </div>
    <h1 className="run-title">{title ? (title.length > 78 ? title.slice(0, 75) + "…" : title) : "What would you like to check?"}</h1>
    <section className="conversation" aria-label="Chat">
      <div className="transcript" ref={log} role="log" aria-label="Run messages">
        {!messages.length && !pending && (busy ? <p className="empty">Loading run…</p> :
          <div className="welcome"><p>Check a link for phishing, a message for scams, or search earlier reports.</p>
            <div className="samples">{samples.map(([label, value]) =>
              <button key={label} className="secondary" onClick={() => { edit(value); composer.current?.focus(); }}>{label}</button>)}</div>
          </div>)}
        {messages.map((m, i) => <div className={"turn " + m.role} key={i}>
          {m.role === "assistant" ? <AssistantLabel /> : <span className="sr-only">You</span>}
          <p>{m.role === "assistant" ? m.content.split(/^(Current finding|Earlier reports)(?=\n)/m).map((part, n) =>
            n % 2 ? <strong key={n}>{part}</strong> : part) : m.content}</p>
          {m.role === "assistant" && <CheckDetails checks={m.tool_results} caseId={m.case_id} />}
        </div>)}
        {showPendingUser && <div className="user optimistic"><span className="sr-only">You</span><p>{pending.message}</p></div>}
        {pending && <div className="pending"><AssistantLabel /><div role="status" className="activity">
          <span className="signal" aria-hidden="true"><i/><i/><i/></span>{stages[stage]}</div></div>}
      </div>
      {error && <p role="alert" className="error">{error}</p>}
      <form onSubmit={send}><label className="sr-only" htmlFor="message">Message</label>
        <div className="compose"><textarea id="message" rows={2} ref={composer} value={pending ? "" : draft}
          readOnly={busy} maxLength={10000} onChange={e => edit(e.target.value)}
          onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault(); e.currentTarget.form?.requestSubmit();
          } }} placeholder={title ? "Ask a follow-up…" : "Paste a message or link…"} />
          <button className="send" aria-label="Send" disabled={!draft.trim() || busy || !ready}>↑</button></div>
      </form>
    </section>
    <footer><span>{mode === "live" ? "Live mode · GPT-6 Luna" : "Offline fixture mode"}</span>
      <details className="settings"><summary>Workspace settings</summary>
        <div><span>PostgreSQL · {health}</span><button className="secondary" onClick={checkHealth}>Check again</button>
        <button className="secondary" disabled={busy} onClick={logout}>Sign out</button></div></details></footer>
  </section>;
}

createRoot(document.getElementById("root")!).render(<App />);
