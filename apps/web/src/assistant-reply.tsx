import { Fragment } from "react";
import { Finding, type Check } from "./cases";
import { PageLink, caseUrl } from "./navigation";

type Match = { case_id: string; text?: string; url?: string | null; decision?: string };
export type ReportSnapshot = {
  tool: string;
  arguments: {hostname?: string};
  result: {matches?: Match[]};
};

const citation = /^([a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}) \((demo|user)\) — (.+)$/i;
const number = (n: number) => ["", "One", "Two", "Three", "Four", "Five"][n] ?? String(n);

function savedPath(url?: string | null) {
  if (!url) return "";
  try { return new URL(url).pathname; } catch { return ""; }
}

function reportTitle(match: Match | undefined, subject: string, decision: string, path: string, demo: boolean) {
  if (subject === "Spam") {
    const text = match?.text?.replace(/\s+/g, " ").trim();
    return text ? (text.length > 80 ? text.slice(0, 77) + "…" : text) : "Earlier message";
  }
  const verdict = decision.charAt(0).toUpperCase() + decision.slice(1);
  // Human-readable names for the two parcel scenarios in the demo dataset.
  if (demo && subject === "parcel-notice.example" && path === "/fee") return "Parcel fee request — " + verdict;
  if (demo && subject === "parcel-notice.example" && path === "/track") return "Parcel tracking link — " + verdict;
  return subject + (path === "/" ? "" : path) + " — " + verdict;
}

function ReportText({body, reports}: {body: string; reports: ReportSnapshot[]}) {
  const lines = body.trim().split("\n");
  const blocks = [];
  for (let i = 0; i < lines.length; i++) {
    const header = /^(.+) — \d+ related saved reports?\.$/.exec(lines[i]);
    if (!header) {
      blocks.push(<p key={i}>{lines[i]}</p>);
      continue;
    }
    const subject = header[1];
    const spam = subject === "Spam";
    const snapshot = reports.find(r => spam ? r.tool === "find_related_spam_reports" :
      r.tool === "find_related_phishing_reports" && r.arguments.hostname === subject);
    const refs = [];
    let next = i + 1;
    while (next < lines.length) {
      const parsed = citation.exec(lines[next]);
      if (!parsed) break;
      const [, id, source, finding] = parsed;
      const match = snapshot?.result.matches?.find(m => m.case_id === id);
      refs.push({id, source, finding, match, path: savedPath(match?.url)});
      next++;
    }
    if (!refs.length) {
      blocks.push(<p key={i}>{lines[i]}</p>);
      continue;
    }
    const count = refs.length;
    blocks.push(<div className="report-prose" key={i}>
      <p>{number(count)} earlier {count === 1 ? "report" : "reports"} {spam ? "matched this message" : "flagged " + subject}.</p>
      {refs.map(({id, source, finding, match, path}) => <p key={id}>
        {!spam && path && <>For {path}, see </>}
        <PageLink href={caseUrl(id)}>{reportTitle(match, subject, finding, path, source === "demo")}</PageLink>
        {spam && <> — {finding}</>}
      </p>)}
    </div>);
    i = next - 1;
  }
  return <>{blocks}</>;
}

export function AssistantReply({content, reports = [], checks = [], caseId}: {
  content: string; reports?: ReportSnapshot[]; checks?: Check[]; caseId?: string | null;
}) {
  // Plain-text API replies include a timing footer. In chat the recorded checks own those values.
  const footer = "\n\nPhishing model time\n";
  const start = content.lastIndexOf(footer);
  const body = start < 0 ? content : content.slice(0, start);
  const sections = body.split(/^(Current finding|Earlier reports)(?=\n)/m);
  const legacyTimings = start >= 0 && !checks.some(c => c.tool === "analyze_url")
    ? content.slice(start + footer.length) : "";
  return <><div className="assistant-reply">
    {sections[0] && <p>{sections[0]}</p>}
    {sections.map((heading, i) => i % 2 === 1 && <Fragment key={i}>
      {(heading !== "Earlier reports" || sections.includes("Current finding")) && <strong>{heading}</strong>}
      {heading === "Earlier reports"
        ? <ReportText body={sections[i + 1]} reports={reports}/>
        : <p>{sections[i + 1].trim()}</p>}
    </Fragment>)}
  </div>
    {(checks.length > 0 || caseId || legacyTimings) && <details className="evidence">
      <summary>View check details</summary>
      {checks.map((check, i) => {
        const phishing = check.tool === "analyze_url";
        const title = phishing ? check.arguments?.url || check.result.prediction?.host || "Link phishing check" : "Message scam check";
        return <div className="check" key={i}><Finding title={title} phishing={phishing} result={check.result}/></div>;
      })}
      {legacyTimings && <div className="check"><strong>Phishing model time</strong><p>{legacyTimings}</p></div>}
      {caseId && <PageLink href={caseUrl(caseId)}>View case</PageLink>}
    </details>}
  </>;
}
