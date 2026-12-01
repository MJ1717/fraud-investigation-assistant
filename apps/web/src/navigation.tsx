import type { ComponentProps } from "react";

export const caseListUrl = "?view=cases";
export const caseUrl = (id: string) => caseListUrl + "&case=" + encodeURIComponent(id);
export const chatUrl = (id: string | null) => id ? "?run=" + encodeURIComponent(id) : "?";

export function currentPage() {
  const query = new URLSearchParams(location.search);
  const cases = query.get("view") === "cases";
  // A new chat needs a stable identity until its first submission gets a server run ID.
  const chatKey: string = history.state?.chatKey ?? query.get("run") ?? "draft:" + crypto.randomUUID();
  if (!history.state?.chatKey) history.replaceState({chatKey}, "");
  const runId = chatKey.startsWith("draft:") ? sessionStorage.getItem(chatKey) : chatKey;
  if (!cases && runId && !query.has("run")) history.replaceState({chatKey}, "", chatUrl(runId));
  return {cases, caseId: query.get("case"), chatKey, runId};
}

export function navigate(href: string, newChat = false) {
  const page = currentPage();
  const query = new URLSearchParams(href);
  const target = query.get("run");
  const chatKey = newChat ? "draft:" + crypto.randomUUID() :
    target && target !== page.runId ? target : page.chatKey;
  if (newChat || location.search !== new URL(href, location.href).search) {
    history.pushState({chatKey}, "", href);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }
}

export function recordRun(chatKey: string, runId: string) {
  if (!chatKey.startsWith("draft:")) return;
  sessionStorage.setItem(chatKey, runId);
  if (history.state?.chatKey === chatKey) {
    currentPage();
    window.dispatchEvent(new PopStateEvent("popstate"));
  }
}

export function PageLink({href, children, ...props}: ComponentProps<"a"> & {href: string}) {
  return <a {...props} href={href} onClick={event => {
    if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    navigate(href);
  }}>{children}</a>;
}
