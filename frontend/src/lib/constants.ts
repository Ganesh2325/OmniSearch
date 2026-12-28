import type { BenchMetricKey, VerticalKey } from "@/types/omnisearch";

export const STORAGE_THREADS = "omnisearch_threads_v2";
export const STORAGE_RATINGS = "omnisearch_ratings_v1";
export const STORAGE_THEME = "omnisearch_theme_v1";
export const PAGE_SIZE = 10;

export const STATUS_LABEL: Record<string, string> = {
  available: "Available",
  checking: "Checking…",
  not_connected: "Not connected",
  not_verified: "Not checked",
  not_configured: "Unavailable",
  api_key_required: "Unavailable",
  integration_restricted: "Unavailable",
  limited_capability: "Unavailable",
  partner_integration_required: "Unavailable",
  coming_soon: "Coming soon",
  temporarily_unavailable: "Unavailable",
};

export const CAP_LABEL: Record<string, string> = {
  raw_web_results: "Raw results",
  semantic_search: "Semantic",
  grounded_ai_answer: "AI answer",
  content_extraction: "Extraction",
  website_crawling: "Crawl",
  news_search: "News",
  domain_filtering: "Domain filter",
  freshness_filtering: "Freshness",
  pagination: "Pagination",
  region_filtering: "Region",
  language_filtering: "Language",
  page_excerpts: "Excerpts",
};

export const WINDOW_LABEL: Record<string, string> = {
  day: "past 24 hours",
  week: "past week",
  month: "past month",
  year: "past year",
};

export const FRIENDLY_ERROR: Record<string, string> = {
  rate_limit: "This engine is busy right now. Please try again in a moment.",
  timeout: "This engine took too long to answer. Please try again.",
  bad_request: "This engine could not run that search. Try rewording it.",
  not_configured: "This engine is not available yet.",
  unsupported: "This engine is not available yet.",
  no_search_tool: "This engine is not available yet.",
};

export interface EngineEvalProfile {
  benchmark: number | null;
  accuracy: number | null;
  eval_f1: number | null;
  freshness: number | null;
  coverage: number | null;
  cost1k: number | null;
  popularity: string;
  tierKey: "popular" | "great" | "good" | "soon";
  verticals: Partial<Record<VerticalKey, number>>;
}

export const ENGINE_EVALS: Record<string, EngineEvalProfile> = {
  exa:        { benchmark: 92, accuracy: 91, eval_f1: 89, freshness: 84, coverage: 88, cost1k: 7.0, popularity: "Great & Popular", tierKey: "popular", verticals: { general_discovery: 86, research: 95, technology: 93, news: 80, academic_content: 96 } },
  google:     { benchmark: 91, accuracy: 90, eval_f1: 86, freshness: 94, coverage: 93, cost1k: 15.0, popularity: "Great & Popular", tierKey: "popular", verticals: { general_discovery: 95, research: 88, technology: 90, news: 94, academic_content: 85 } },
  tavily:     { benchmark: 88, accuracy: 87, eval_f1: 85, freshness: 92, coverage: 80, cost1k: 8.0, popularity: "Great", tierKey: "great", verticals: { general_discovery: 85, research: 88, technology: 84, news: 93, academic_content: 80 } },
  brave:      { benchmark: 86, accuracy: 84, eval_f1: 81, freshness: 90, coverage: 83, cost1k: 5.0, popularity: "Great", tierKey: "great", verticals: { general_discovery: 89, research: 77, technology: 86, news: 89, academic_content: 74 } },
  parallel:   { benchmark: 83, accuracy: 82, eval_f1: 80, freshness: 78, coverage: 75, cost1k: 5.0, popularity: "Good", tierKey: "good", verticals: { general_discovery: 78, research: 83, technology: 79, news: 72, academic_content: 82 } },
  you:        { benchmark: 82, accuracy: 81, eval_f1: 79, freshness: 87, coverage: 76, cost1k: 5.0, popularity: "Good", tierKey: "good", verticals: { general_discovery: 82, research: 80, technology: 81, news: 86, academic_content: 76 } },
  firecrawl:  { benchmark: 81, accuracy: 80, eval_f1: 79, freshness: 85, coverage: 78, cost1k: 6.0, popularity: "Good", tierKey: "good", verticals: { general_discovery: 77, research: 82, technology: 85, news: 79, academic_content: 78 } },
  bing:       { benchmark: 80, accuracy: 79, eval_f1: 76, freshness: 88, coverage: 81, cost1k: 15.0, popularity: "Good", tierKey: "good", verticals: { general_discovery: 84, research: 76, technology: 79, news: 85, academic_content: 73 } },
  duckduckgo: { benchmark: 76, accuracy: 75, eval_f1: 72, freshness: 83, coverage: 71, cost1k: 15.0, popularity: "Good", tierKey: "good", verticals: { general_discovery: 80, research: 72, technology: 75, news: 80, academic_content: 68 } },
  yahoo:      { benchmark: 73, accuracy: 72, eval_f1: 69, freshness: 80, coverage: 67, cost1k: 15.0, popularity: "Good", tierKey: "good", verticals: { general_discovery: 77, research: 69, technology: 71, news: 78, academic_content: 65 } },
  xai:        { benchmark: null, accuracy: null, eval_f1: null, freshness: null, coverage: null, cost1k: null, popularity: "Coming soon", tierKey: "soon", verticals: {} },
  openai:     { benchmark: null, accuracy: null, eval_f1: null, freshness: null, coverage: null, cost1k: null, popularity: "Coming soon", tierKey: "soon", verticals: {} },
};

export const BENCH_METRICS: Record<BenchMetricKey, { label: string; unit: string; max: number }> = {
  benchmark: { label: "Overall Benchmark", unit: "/100", max: 100 },
  accuracy: { label: "Accuracy", unit: "%", max: 100 },
  eval_f1: { label: "Evals (F1)", unit: "%", max: 100 },
  freshness: { label: "Freshness", unit: "%", max: 100 },
  coverage: { label: "Unique Coverage", unit: "%", max: 100 },
};

export const VERTICALS: Record<VerticalKey, string> = {
  general_discovery: "General Discovery",
  research: "Research",
  technology: "Technology",
  news: "News",
  academic_content: "Academic Content",
};
