import type { AnalyticsResponse, ChatThread, ChatTurn, ProviderInfo, SearchPayload, SearchResult } from "@/types/omnisearch";
import { FRIENDLY_ERROR, STORAGE_RATINGS, STORAGE_THREADS } from "./constants";

export async function api<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const opts: RequestInit =
    body === undefined
      ? { signal, cache: "no-store" }
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          signal,
        };
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({ error: "Unexpected response" }));
  if (!res.ok) throw new Error((data as { error?: string }).error || `Request failed (${res.status})`);
  return data as T;
}

export const fetchProviders = () => api<{ providers: ProviderInfo[]; shared: boolean }>("/api/providers");
export const runSearch = (payload: Record<string, unknown>, signal?: AbortSignal) =>
  api<SearchPayload>("/api/search", payload, signal);
export const expandQuery = (query: string, signal?: AbortSignal) =>
  api<{ queries: string[] }>("/api/expand", { query }, signal);
export const fetchAnalytics = (days: string) =>
  api<AnalyticsResponse>("/api/analytics" + (days ? `?days=${encodeURIComponent(days)}` : ""));
export const clearAnalytics = () => api<{ ok: boolean }>("/api/analytics/clear", {});
export const shareChatApi = (payload: { id?: string; title: string; turns: ChatTurn[] }) =>
  api<{ id: string; path: string }>("/api/chats/share", payload);
export const fetchSharedChat = (shareId: string) =>
  api<{ id: string; title: string; turns: ChatTurn[] }>(`/api/chats/share?id=${encodeURIComponent(shareId)}`);

export function newId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(8));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export function friendlyError(kind?: string | null): string {
  return (kind && FRIENDLY_ERROR[kind]) || "This engine could not complete the search. Please try again later.";
}

export function safeHref(url: string): string | null {
  try {
    const u = new URL(url);
    return u.protocol === "https:" || u.protocol === "http:" ? u.href : null;
  } catch {
    return null;
  }
}

export function publishedMs(value?: string | null): number | null {
  const t = Date.parse(value || "");
  return Number.isNaN(t) ? null : t;
}

export function formatDate(value?: string | null): string {
  const t = publishedMs(value);
  return t == null
    ? value || "No date"
    : new Date(t).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

export function previewText(text?: string | null): string {
  return String(text || "")
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/(\|\s*:?-{2,}:?\s*)+\|?/g, " ")
    .replace(/[|#*_`>]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function loadThreadsFromStorage(): ChatThread[] {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_THREADS) || "[]") as ChatThread[];
    return parsed
      .filter((t) => Array.isArray(t.turns) && t.turns.every((x) => x.runs))
      .map((t) => ({
        ...t,
        turns: t.turns.map((turn) => ({
          ...turn,
          runs: Object.fromEntries(
            Object.entries(turn.runs).map(([id, run]) => [
              id,
              run.state === "pending" ? { ...run, state: "cancelled" as const } : run,
            ])
          ),
        })),
      }));
  } catch {
    return [];
  }
}

export function saveThreadsToStorage(threads: ChatThread[]): void {
  const slim = (key: string, value: unknown) =>
    key === "metadata" || key === "provider_data"
      ? undefined
      : key === "highlights" && Array.isArray(value)
        ? value.slice(0, 2).map((x) => String(x).slice(0, 1200))
        : value;
  try {
    localStorage.setItem(STORAGE_THREADS, JSON.stringify(threads.slice(0, 20), slim));
  } catch {
    // storage is full: keep working in memory
  }
}

export function loadRatingsFromStorage(): Record<string, number> {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_RATINGS) || "{}") as Record<string, number>;
  } catch {
    return {};
  }
}

export function saveRatingsToStorage(ratings: Record<string, number>): void {
  try {
    localStorage.setItem(STORAGE_RATINGS, JSON.stringify(ratings));
  } catch {
    // ignore storage errors
  }
}

export const ratingKey = (turn: ChatTurn, item: SearchResult): string =>
  `${turn.query.toLowerCase()}\n${item.canonical_url}`;

export function slimShareTurns(turns: ChatTurn[]): ChatTurn[] {
  return turns.map((t) => ({
    ...t,
    runs: Object.fromEntries(
      Object.entries(t.runs || {}).map(([pid, run]) => {
        if (run.state !== "done" || !run.data) {
          return [pid, { state: run.state === "pending" ? ("cancelled" as const) : run.state, error: run.error, page: 0 }];
        }
        const d = run.data;
        return [
          pid,
          {
            state: "done" as const,
            page: 0,
            data: {
              provider: d.provider,
              status: d.status,
              error_kind: d.error_kind,
              window: d.window || null,
              cost: d.cost || { amount_usd: 0, basis: "price_book" },
              metrics: { total_ms: d.metrics?.total_ms || 0 },
              results: (d.results || []).slice(0, 20).map((r) => ({
                rank: r.rank,
                provider_rank: r.provider_rank,
                title: r.title,
                url: r.url,
                canonical_url: r.canonical_url,
                display_url: r.display_url,
                source_domain: r.source_domain,
                published_at: r.published_at,
                recency: r.recency || null,
                snippet: (r.snippet || "").slice(0, 600),
                highlights: (r.highlights || []).slice(0, 2).map((x) => x.slice(0, 600)),
              })),
            },
          },
        ];
      })
    ),
  }));
}

export async function copyTextToClipboard(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const ta = document.createElement("textarea");
  ta.className = "sr";
  ta.value = text;
  document.body.append(ta);
  ta.select();
  document.execCommand("copy");
  ta.remove();
}
