import { useEffect, useState } from "react";
import { api, ApiError } from "./chat-api";
import { caseListUrl, caseUrl, chatUrl, PageLink } from "./navigation";

export type Check = {
  tool: string;
  arguments?: { url?: string };
  result: { status: string; message?: string; reason_code?: string; model_version?: string; prediction?: {
    host?: string; label?: string; decision?: string; score?: number; time_ms?: number; reasons?: string[]
  } };
};
type Summary = {case_id: string; preview: string; created_at: string; assessment: string; source_type: "demo" | "user"};
type Match = {case_id: string; text?: string; spam_label?: string; decision?: string; similarity?: number; source_type?: string};
type Snapshot = {tool: string; arguments?: {hostname?: string}; result: {status: string; hostname?: string; reason_code?: string; matches?: Match[]}};
type Detail = Summary & {run_id: string; original_text: string; input: {text: string | null; urls: string[]};
  tool_results: Check[]; related_reports: Snapshot[]};

const pretty = (label: string) => label.replaceAll("_", " ");
const focusHeading = (heading: HTMLHeadingElement | null) => { heading?.focus(); };
function CaseMeta({item}: {item: Summary}) {
  return <span className="case-meta"><span className="assessment">{pretty(item.assessment)}</span>
    <time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "short"})}</time>
    {item.source_type === "demo" && <span>Demo example</span>}</span>;
}

export function Finding({result, title, phishing = false}: {
  result: Check["result"]; title?: string; phishing?: boolean;
}) {
  const p = result.prediction;
  const verdict = p?.decision || p?.label;
  const status = verdict || pretty(result.status);
  const error = result.message || (result.reason_code && pretty(result.reason_code));
  const elapsed = p?.time_ms;
  return <>
    {title ? <div className="check-heading"><strong>{title}</strong><span className="check-verdict">{status}</span></div>
      : <b>{verdict || error || status}</b>}
    {title && error && <span>{error}</span>}
    <div className="check-metrics">
      {typeof p?.score === "number" && <span>Model score · {p.score > 0 && p.score < 0.0001 ? p.score.toPrecision(3) : p.score.toFixed(4)}</span>}
      {phishing && <span>Phishing model time · {typeof elapsed === "number" && Number.isFinite(elapsed) && elapsed >= 0
        ? elapsed.toFixed(2) + " ms" : "Unavailable"}</span>}
    </div>
    {p?.reasons?.map((reason, i) => <span key={i}>{reason}</span>)}
    {result.model_version && <small>Model version · {result.model_version}</small>}
  </>;
}

function CopyUrl({url}: {url: string}) {
  const [state, setState] = useState("");
  return <div className="submitted-url"><code>{url}</code><button className="secondary" type="button" aria-label={"Copy URL " + url}
    onClick={async () => {
      try { await navigator.clipboard.writeText(url); setState("Copied"); }
      catch { setState("Select the URL to copy it."); }
    }}>Copy URL</button><span role="status">{state}</span></div>;
}

function EarlierReports({reports}: {reports: Snapshot[]}) {
  return <section><h2>Earlier reports</h2>
    {!reports.length && <p>No historical lookup was recorded for this case.</p>}
    {reports.map((report, index) => {
      const message = report.tool === "find_related_spam_reports";
      const matches = report.result.matches ?? [];
      return <div key={index} className="finding"><h3>{message ? "Similar message candidates" : report.arguments?.hostname || report.result.hostname || "Hostname reports"}</h3>
        {report.result.status !== "ok" ? <p>Lookup failed{report.result.reason_code && report.result.reason_code !== "lookup_failed" ? " · " + pretty(report.result.reason_code) : ""}</p> :
          !matches.length ? <p>No matching saved reports.</p> :
          <ul>{matches.map(m => <li key={m.case_id}><PageLink href={caseUrl(m.case_id)}>{m.text || "Open matching case"}</PageLink>
            <span className="case-meta">{m.spam_label || m.decision}
              {typeof m.similarity === "number" && <span>{(100 * m.similarity).toFixed(1)}% text similarity</span>}
              {m.source_type === "demo" && <span>Demo example</span>}</span></li>)}</ul>}
      </div>;
    })}
  </section>;
}

function CaseDetail({item}: {item: Detail}) {
  const message = item.tool_results.find(c => c.tool === "analyze_message");
  // The API returns both URL arrays in recorded link-position order, including failed checks.
  const links = item.tool_results.filter(c => c.tool === "analyze_url");
  return <article className="case-detail"><h1 tabIndex={-1} ref={focusHeading}>Case details</h1><CaseMeta item={item} />
    <section><h2>Original submission</h2><p className="case-input">{item.original_text}</p>
      {item.input.text != null && item.input.text !== item.original_text &&
        <><h3>Message scored</h3><p className="case-input">{item.input.text}</p></>}
    </section>
    <section><h2>Findings</h2>
      {message && <div className="finding"><h3>Message scam check</h3><Finding result={message.result}/></div>}
      {item.input.urls.map((url, index) => <div className="finding" key={index}><h3>Link phishing check</h3>
        <CopyUrl url={url}/>{links[index] && <Finding result={links[index].result}/>}</div>)}
    </section>
    <EarlierReports reports={item.related_reports}/>
    <PageLink className="secondary" href={chatUrl(item.run_id)}>Open original chat</PageLink>
  </article>;
}

export function Cases({id, revision, onExit}: {id: string | null; revision: number; onExit: () => void}) {
  const [data, setData] = useState<Detail | {cases: Summary[]} | null>(null);
  const [failure, setFailure] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (id === "") { setFailure("Case not found."); return; }
    const controller = new AbortController();
    setFailure("");
    api(id === null ? "cases" : "cases/" + encodeURIComponent(id), {signal: controller.signal}).then(setData).catch(e => {
      if (controller.signal.aborted) return;
      if (e instanceof ApiError && e.status === 401) onExit();
      else setFailure(e instanceof ApiError && [404, 422].includes(e.status) ? "Case not found." : "Could not load saved cases.");
    });
    return () => controller.abort();
  }, [id, revision, attempt, onExit]);
  return <section className="workspace cases">
    {id !== null && <PageLink className="back" href={caseListUrl}>← All saved cases</PageLink>}
    {id === null && <h1 tabIndex={-1} ref={focusHeading}>Saved cases</h1>}
    {failure ? <div role="alert"><p>{failure}</p>{failure !== "Case not found." &&
      <button className="secondary" onClick={() => setAttempt(n => n + 1)}>Retry</button>}</div> :
      !data ? <p role="status">Loading saved cases…</p> :
      "cases" in data ? (data.cases.length ? <ul className="case-list">{data.cases.map(item =>
        <li key={item.case_id}><PageLink className="case-row" href={caseUrl(item.case_id)}>
          <strong>{item.preview}</strong><CaseMeta item={item}/></PageLink></li>)}</ul> :
        <p>No saved cases yet. Suspicious or uncertain investigations appear here automatically.</p>) :
      <CaseDetail item={data}/>}
  </section>;
}
