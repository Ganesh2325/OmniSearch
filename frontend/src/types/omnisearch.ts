export type ViewMode = "search" | "analytics" | "providers";
export type SearchMode = "single" | "compare";
export type ChartMode = "benchmarks" | "scatter" | "telemetry" | "verticals";
export type BenchMetricKey = "benchmark" | "accuracy" | "eval_f1" | "freshness" | "coverage";
export type VerticalKey = "general_discovery" | "research" | "technology" | "news" | "academic_content";

export interface ProviderInfo {
  id: string;
  name: string;
  category: string;
  description: string;
  capabilities: string[];
  status: string;
  status_detail: string;
  executable: boolean;
  logo: string;
  about: string;
  has_key?: boolean;
  keyless?: boolean;
}

export interface SearchResult {
  rank: number;
  provider_rank: number;
  title: string;
  url: string;
  canonical_url: string;
  display_url?: string;
  source_domain?: string;
  published_at?: string | null;
  recency?: "recent" | "older" | "undated" | null;
  snippet?: string;
  highlights?: string[];
}

export interface SearchPayload {
  provider: string;
  status: string;
  error_kind?: string | null;
  window?: string | null;
  cost: {
    amount_usd: number | null;
    basis: string;
  };
  metrics: {
    total_ms: number;
  };
  results: SearchResult[];
}

export interface EngineRunState {
  state: "pending" | "done" | "error" | "cancelled";
  page: number;
  data?: SearchPayload;
  error?: string;
  showOlder?: boolean;
  showUndated?: boolean;
}

export interface ChatTurn {
  id: string;
  query: string;
  mode: SearchMode;
  engines: string[];
  freshness: string;
  deep: boolean;
  queries: string[];
  compareId: string | null;
  order: "engine" | "newest";
  runs: Record<string, EngineRunState>;
}

export interface ChatThread {
  id: string;
  title: string;
  turns: ChatTurn[];
  pinned?: boolean;
  shareId?: string;
}

export interface AnalyticsProviderRow {
  provider: string;
  name: string;
  requests: number;
  success: number;
  errors: number;
  timeouts: number;
  rate_limited: number;
  success_rate: number | null;
  latency_ms: {
    n: number;
    mean: number | null;
    p50: number | null;
    p95: number | null;
  };
  avg_results: number | null;
  avg_domains: number | null;
  spend_usd: number;
  priced_requests: number;
}

export interface AnalyticsResponse {
  source: string;
  total_requests: number;
  providers: AnalyticsProviderRow[];
  coverage?: {
    compare_runs: number;
    providers: Array<{ provider: string; name: string; runs: number; unique_share: number | null }>;
  };
  quality_note?: string;
}
