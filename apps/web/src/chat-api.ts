export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

function failure(status: number, detail?: unknown, retry?: string | null) {
  if (status === 429 && retry) return new ApiError(`Too many attempts. Try again in ${retry} seconds.`, status);
  return new ApiError(typeof detail === "string" ? detail : "Request failed. Please try again.", status);
}

async function request(path: string, options?: RequestInit) {
  const response = await fetch("/api/" + path, { cache: "no-store", ...options });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw failure(response.status, data.detail, response.headers.get("Retry-After"));
  }
  return response;
}

export async function api(path: string, options?: RequestInit) {
  return (await request(path, options)).json();
}

export function post(body: unknown): RequestInit {
  return { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export type Submission = { run_id: string | null; client_request_id: string; message: string };

export const stages = {
  thinking: "Thinking…",
  checking_link: "Checking the link…",
  checking_message: "Checking the message…",
  searching: "Searching earlier reports…",
  restoring: "Loading the reply…",
  finalizing: "Finishing the checks…",
  preparing: "Preparing the reply…",
};

export async function sendTurn(turn: Submission, onStage: (stage: keyof typeof stages) => void) {
  const response = await request("chat", {
    ...post(turn), headers: { "Content-Type": "application/json", Accept: "application/x-ndjson" },
  });
  if (!response.body) throw new Error("The reply was interrupted. Retry your message.");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      let newline;
      while ((newline = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, newline);
        buffer = buffer.slice(newline + 1);
        if (!line.trim()) continue;
        const event = JSON.parse(line);
        if (event.type === "error") throw failure(event.status, event.detail, event.retry_after);
        if (event.type === "result") return event.result as { run_id: string; case_id?: string | null };
        if (event.type === "status" && Object.hasOwn(stages, event.stage)) onStage(event.stage);
      }
    }
    throw new Error("The reply was interrupted. Retry your message.");
  } finally { reader.releaseLock(); }
}
