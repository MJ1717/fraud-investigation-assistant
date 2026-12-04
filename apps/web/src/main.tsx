import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import { api, ApiError, post, sendTurn, stages, type Submission } from "./chat-api";
import { Cases, type Check } from "./cases";
import { caseListUrl, chatUrl, currentPage, navigate, PageLink, recordRun } from "./navigation";
import { AssistantReply, type ReportSnapshot } from "./assistant-reply";
import "./style.css";

type Message = { role: "user" | "assistant"; content: string; related_reports?: ReportSnapshot[]; client_request_id?: string; tool_results?: Check[]; case_id?: string | null };
type Run = { run_id: string; preview: string; updated_at: string };
type Auth = "checking" | "guest" | "signed-in";

function AssistantLabel() {
  return <div className="actor"><span className="aperture" aria-hidden="true">✳</span>Assistant</div>;
}

const activityDate = new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short"});
const allowMotion = "(prefers-reduced-motion: no-preference)";

function RunHistory({runs, current, disabled}: {runs: Run[]; current: string | null; disabled: boolean}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const heading = useId();
  const [query, setQuery] = useState("");
  const matches = runs.filter(run => run.preview.toLowerCase().includes(query.trim().toLowerCase()));
  useEffect(() => {
    const close = () => dialog.current?.close();
    window.addEventListener("popstate", close);
    return () => window.removeEventListener("popstate", close);
  }, []);
  return <>
    <button className="history-trigger" disabled={disabled} aria-haspopup="dialog" onClick={() => {
      dialog.current?.showModal();
      search.current?.focus();
    }}><span className="history-icon" aria-hidden="true"/>Run history</button>
    <dialog ref={dialog} className="history-dialog" aria-labelledby={heading} onClose={() => setQuery("")}>
      <div className="history-head"><h2 id={heading}>Run history</h2>
        <button className="close-history" aria-label="Close run history" onClick={() => dialog.current?.close()}>×</button>
      </div>
      <input ref={search} className="history-search" type="text" role="searchbox" aria-label="Search shared runs"
        placeholder="Search shared runs…" value={query} onChange={e => setQuery(e.target.value)}/>
      <ul className="history-list">{matches.map(run => <li key={run.run_id}>
        <button aria-current={current === run.run_id ? "true" : undefined} onClick={() => {
          dialog.current?.close();
          navigate(chatUrl(run.run_id));
        }}>
          <span>{run.preview}</span>
          <small>{current === run.run_id && "Current · "}<time dateTime={run.updated_at}>{activityDate.format(new Date(run.updated_at))}</time></small>
        </button>
      </li>)}</ul>
      {!matches.length && <p className="history-empty" role="status">{runs.length ? "No matching runs." : "No runs yet."}</p>}
    </dialog>
  </>;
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

  const exit = useCallback(() => { setError(""); setAuth("guest"); }, []);
  return <main>
    <header><div className="wordmark">Team 5</div><span>Shared workspace</span></header>
    {auth === "checking" ? <p className="workspace" role="status">Checking access…</p> :
      auth === "signed-in" ? <Workspace onExit={exit} /> :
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

function Workspace({ onExit }: { onExit: () => void }) {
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
    {panels.map(key => <div key={key} className="chat-page" hidden={page.cases || key !== page.chatKey}>
      <Chat onExit={onExit} chatKey={key} inFlight={inFlight} onSaved={saved}/>
    </div>)}
    {page.cases && <Cases key={page.caseId ?? "list"} id={page.caseId} revision={page.caseId ? 0 : revision} onExit={onExit}/>}
  </>;
}

function Chat({onExit, chatKey, inFlight, onSaved}: {
  onExit: () => void; chatKey: string; inFlight: (key: string, active: boolean) => void; onSaved: () => void;
}) {
  const [runs, setRuns] = useState<Run[]>([]);
  const [runId, setRunId] = useState<string | null>(() => chatKey.startsWith("draft:") ? sessionStorage.getItem(chatKey) : chatKey);
  const [messages, setMessages] = useState<Message[]>([]);
  const [arrivingReply, setArrivingReply] = useState<string | null>(null);
  const [pending, setPending] = useState<Submission | null>(null);
  const [stage, setStage] = useState<keyof typeof stages>("thinking");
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

  useEffect(() => {
    const preference = window.matchMedia(allowMotion);
    const onChange = (event: MediaQueryListEvent) => {
      if (!event.matches) setArrivingReply(null);
    };
    preference.addEventListener("change", onChange);
    return () => preference.removeEventListener("change", onChange);
  }, []);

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
      const history = (await api("runs/" + data.run_id)).messages;
      setArrivingReply(window.matchMedia(allowMotion).matches ? turn.client_request_id : null);
      setMessages(history);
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

  const firstReply = messages.find(m => m.role === "assistant");
  const checks = firstReply?.tool_results ?? [];
  const hasMessage = checks.some(check => check.tool === "analyze_message");
  const hasLinks = checks.some(check => check.tool === "analyze_url");
  const reports = firstReply?.related_reports ?? [];
  const hosts = [...new Set([...checks.map(c => c.result?.prediction?.host), ...reports.map(r => r.arguments.hostname)].filter(Boolean))];
  const started = Boolean(runId || pending || messages.length);
  let title = started ? "Conversation" : "New conversation";
  if (hasLinks) title = hasMessage ? "Message and link check" : "Phishing link check";
  else if (hasMessage) title = "Message scam check";
  else if (reports.length) title = "Saved report search";
  const showPendingUser = pending && !messages.some(m =>
    m.role === "user" && m.client_request_id === pending.client_request_id);
  function edit(value: string) {
    setDraft(value);
    requestId.current = null;
    sessionStorage.removeItem(pendingKey);
    if (value) sessionStorage.setItem(draftKey, value);
    else sessionStorage.removeItem(draftKey);
  }

  return <section className="workspace chat">
    <div className="chat-toolbar">
      <div className="chat-heading"><h1 className="run-title">{title}</h1>
        {!!hosts.length && <p>{hosts.join(" · ")}</p>}
      </div>
      <div className="chat-actions">
      <RunHistory runs={runs} current={runId} disabled={busy}/>
      <button className="secondary" disabled={busy} onClick={() => navigate(chatUrl(null), true)}><span aria-hidden="true">＋ </span>New run</button>
      </div>
    </div>
    <section className="conversation" aria-label="Chat">
      <div className="transcript" ref={log} role="log" aria-label="Run messages">
        {!messages.length && !pending && busy && <p className="empty">Loading run…</p>}
        {messages.map((m, i) => <div className={"turn " + m.role}
          key={m.client_request_id ? m.role + ":" + m.client_request_id : i}
          data-arriving={(arrivingReply !== null && m.role === "assistant" && m.client_request_id === arrivingReply) || undefined}
          onAnimationEnd={e => {
            if (e.animationName === "reply-arrival" && e.target === e.currentTarget) setArrivingReply(null);
          }}>
          {m.role === "assistant" ? <AssistantLabel /> : <span className="sr-only">You</span>}
          {m.role === "assistant" ? <AssistantReply content={m.content} reports={m.related_reports} checks={m.tool_results} caseId={m.case_id}/> : <p>{m.content}</p>}
        </div>)}
        {showPendingUser && <div className="user optimistic"><span className="sr-only">You</span><p>{pending.message}</p></div>}
        {pending && <div className="pending"><AssistantLabel /><div role="status" className="activity">
          <span className="signal" aria-hidden="true"><i/><i/><i/></span>{stages[stage]}</div></div>}
      </div>
      {error && <p role="alert" className="error">{error}</p>}
      <form onSubmit={send}><label className="sr-only" htmlFor="message">Message</label>
        <div className="compose"><textarea id="message" rows={2} value={pending ? "" : draft}
          readOnly={busy} maxLength={10000} onChange={e => edit(e.target.value)}
          onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault(); e.currentTarget.form?.requestSubmit();
          } }} placeholder={started ? "Ask a follow-up…" : "Paste a message or link…"} />
          <button className="send" aria-label="Send" disabled={!draft.trim() || busy || !ready}>↑</button></div>
      </form>
    </section>
    <footer><span>Live mode · GPT-6 Luna</span>
      <details className="settings"><summary>Workspace settings</summary>
        <div><span>PostgreSQL · {health}</span><button className="secondary" onClick={checkHealth}>Check again</button>
        <button className="secondary" disabled={busy} onClick={logout}>Sign out</button></div></details></footer>
  </section>;
}

createRoot(document.getElementById("root")!).render(<App />);
