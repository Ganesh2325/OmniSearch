"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronUp, Layers, Sparkles } from "lucide-react";
import { formatDate, friendlyError, previewText, publishedMs, ratingKey, safeHref } from "@/lib/api";
import { CAP_LABEL, PAGE_SIZE, STATUS_LABEL, WINDOW_LABEL } from "@/lib/constants";
import type { ChatThread, ChatTurn, ProviderInfo, SearchMode, SearchResult } from "@/types/omnisearch";
import { BrandLogo, ProviderLogo } from "./Logos";

interface SearchWorkspaceProps {
  providers: ProviderInfo[];
  usableProviders: ProviderInfo[];
  selectedProviderId: string | null;
  onSelectProvider: (id: string) => void;
  mode: SearchMode;
  onSetMode: (mode: SearchMode) => void;
  activeThread: ChatThread | null;
  queryText: string;
  onQueryTextChange: (val: string) => void;
  notice: string;
  onSubmitSearch: () => void;
  onStopActive: () => void;
  isThreadBusy: boolean;
  ratings: Record<string, number>;
  onRate: (turn: ChatTurn, item: SearchResult, value: number) => void;
  onRetryEngine: (turn: ChatTurn, engineId: string) => void;
  onFindMore: (turn: ChatTurn, engineId: string) => void;
  onUpdateTurn: (turnId: string, updater: (t: ChatTurn) => ChatTurn) => void;
  queryInputRef: React.RefObject<HTMLTextAreaElement | null>;
}

interface ConsensusItem {
  key: string;
  item: SearchResult;
  sources: Array<{ engineId: string; rank: number }>;
  avgRank: number;
  newestMs: number;
}

const SCORE_COLUMNS: Array<{
  key: "ms" | "cost" | "results" | "recent" | "newest" | "unique" | "yours";
  label: string;
  lower?: boolean;
  fmt: (r: ScoreRow) => string | number;
}> = [
  { key: "ms", label: "Time", lower: true, fmt: (r) => `${r.ms} ms` },
  { key: "cost", label: "Cost", lower: true, fmt: (r) => (r.cost === 0 ? "$0" : `$${(r.cost || 0).toFixed(4)}`) },
  { key: "results", label: "Results", fmt: (r) => r.results ?? 0 },
  { key: "recent", label: "Recent", fmt: (r) => r.recent ?? 0 },
  { key: "newest", label: "Newest", fmt: (r) => formatDate(new Date(r.newest || 0).toISOString()) },
  { key: "unique", label: "Only here", fmt: (r) => r.unique ?? 0 },
  { key: "yours", label: "Your ratings", fmt: (r) => `${Math.round((r.yours || 0) * 100)}% of ${r.rated}` },
];

interface ScoreRow {
  id: string;
  state: string;
  ms?: number;
  cost?: number | null;
  results?: number;
  unique?: number;
  recent?: number | null;
  newest?: number | null;
  yours?: number | null;
  rated?: number;
}

function computeScoreRows(turn: ChatTurn, ratings: Record<string, number>): ScoreRow[] {
  const done = turn.engines.filter((id) => turn.runs[id]?.state === "done" && turn.runs[id]?.data?.status === "success");
  const urls: Record<string, Set<string>> = Object.fromEntries(
    done.map((id) => [id, new Set((turn.runs[id].data?.results || []).map((r) => r.canonical_url))])
  );

  return turn.engines.map((id) => {
    const run = turn.runs[id];
    const base: ScoreRow = { id, state: run?.state === "done" ? run.data?.status || "error" : run?.state || "pending" };
    if (!done.includes(id) || !run.data) return base;
    const d = run.data;
    const dates = d.results.map((r) => publishedMs(r.published_at)).filter((t): t is number => t != null);
    const rated = d.results.map((r) => ratings[ratingKey(turn, r)]).filter((v): v is number => v != null);
    return {
      ...base,
      ms: d.metrics.total_ms,
      cost: d.cost.amount_usd,
      results: d.results.length,
      unique: [...urls[id]].filter((u) => done.every((o) => o === id || !urls[o].has(u))).length,
      recent: d.window && dates.length ? d.results.filter((r) => r.recency === "recent").length : null,
      newest: dates.length ? Math.max(...dates) : null,
      yours: rated.length ? rated.reduce((a, b) => a + b, 0) / rated.length : null,
      rated: rated.length,
    };
  });
}

function buildConsensusItems(turn: ChatTurn): ConsensusItem[] {
  const byKey = new Map<string, ConsensusItem>();

  for (const engineId of turn.engines) {
    const run = turn.runs[engineId];
    if (!run || run.state !== "done" || run.data?.status !== "success") continue;
    for (const r of run.data.results || []) {
      const key = (r.canonical_url || r.url || "").toLowerCase();
      if (!key) continue;
      const rank = r.provider_rank || r.rank || 1;
      const ms = publishedMs(r.published_at) ?? -Infinity;
      const existing = byKey.get(key);
      if (!existing) {
        byKey.set(key, {
          key,
          item: r,
          sources: [{ engineId, rank }],
          avgRank: rank,
          newestMs: ms,
        });
      } else {
        if (!existing.sources.some((s) => s.engineId === engineId)) {
          existing.sources.push({ engineId, rank });
        }
        // Prefer richer snippet/highlights or higher-ranked title
        const curText = (existing.item.highlights?.join("") || existing.item.snippet || "").length;
        const nextText = (r.highlights?.join("") || r.snippet || "").length;
        if (nextText > curText) {
          existing.item = { ...r, rank: existing.item.rank, provider_rank: existing.item.provider_rank };
        }
        if (ms > existing.newestMs) {
          existing.newestMs = ms;
          existing.item = { ...existing.item, published_at: r.published_at };
        }
      }
    }
  }

  const list = [...byKey.values()].map((entry) => {
    entry.sources.sort((a, b) => a.rank - b.rank);
    entry.avgRank = entry.sources.reduce((sum, s) => sum + s.rank, 0) / entry.sources.length;
    return entry;
  });

  if (turn.order === "newest") {
    list.sort((a, b) => b.newestMs - a.newestMs || b.sources.length - a.sources.length);
  } else {
    list.sort((a, b) => b.sources.length - a.sources.length || a.avgRank - b.avgRank);
  }

  return list;
}

export function SearchWorkspace({
  providers,
  usableProviders,
  selectedProviderId,
  onSelectProvider,
  mode,
  onSetMode,
  activeThread,
  queryText,
  onQueryTextChange,
  notice,
  onSubmitSearch,
  onStopActive,
  isThreadBusy,
  ratings,
  onRate,
  onRetryEngine,
  onFindMore,
  onUpdateTurn,
  queryInputRef,
}: SearchWorkspaceProps) {
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [expandedSnippets, setExpandedSnippets] = useState<Set<string>>(new Set());
  const [filterByTurn, setFilterByTurn] = useState<Record<string, string>>({});
  const [pageByTurn, setPageByTurn] = useState<Record<string, number>>({});
  const [scorecardOpenByTurn, setScorecardOpenByTurn] = useState<Record<string, boolean>>({});
  const selectorRef = useRef<HTMLDivElement | null>(null);
  const scrollRef = useRef<HTMLElement | null>(null);

  const byId = (id: string) => providers.find((p) => p.id === id);
  const selectedProvider = selectedProviderId ? byId(selectedProviderId) : null;

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (selectorRef.current && !selectorRef.current.contains(e.target as Node)) {
        setDropdownOpen(false);
      }
    };
    document.addEventListener("click", onDocClick);
    return () => document.removeEventListener("click", onDocClick);
  }, []);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [activeThread?.id, activeThread?.turns.length]);

  useEffect(() => {
    const syncHeight = () => {
      const el = queryInputRef.current;
      if (!el) return;
      el.style.height = "auto";
      const maxH = 200;
      el.style.height = `${Math.min(el.scrollHeight, maxH)}px`;
      el.style.overflowY = el.scrollHeight > maxH ? "auto" : "hidden";
    };
    syncHeight();
    window.addEventListener("resize", syncHeight);
    return () => window.removeEventListener("resize", syncHeight);
  }, [queryText, queryInputRef]);

  const toggleSnippet = (key: string) => {
    setExpandedSnippets((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const renderConsensusCard = (
    turn: ChatTurn,
    entry: ConsensusItem,
    displayRank: number,
    isMultiEngine: boolean
  ) => {
    const { item, sources } = entry;
    const href = safeHref(item.url);
    const rating = ratings[ratingKey(turn, item)];
    const passages = (item.highlights || []).join("\n\n");
    const full = passages.length > (item.snippet || "").length ? passages : item.snippet || "";
    const snippetKey = `${turn.id}|${entry.key}`;
    const isOpen = expandedSnippets.has(snippetKey);
    const prev = previewText(full);

    const uniqueEngine = sources.length === 1 && isMultiEngine ? byId(sources[0].engineId) : null;

    return (
      <article key={entry.key + displayRank} className="result consensus-card">
        <div className="result-top">
          <span className="rank">{`#${displayRank}`}</span>
          <span className="domain" title={item.url}>
            {item.source_domain || item.display_url || ""}
          </span>
          <span className="date">{formatDate(item.published_at)}</span>
        </div>

        <h3>
          {href ? (
            <a href={href} target="_blank" rel="noopener noreferrer" title={item.title}>
              {previewText(item.title) || item.url}
            </a>
          ) : (
            <span>{item.title}</span>
          )}
        </h3>

        {full && (
          <p className={`snippet${isOpen ? " open" : ""}`}>
            {isOpen ? full : prev.slice(0, 420)}
          </p>
        )}

        <div className="consensus-footer">
          <div className="consensus-sources">
            {sources.length >= 2 ? (
              <>
                <span className="consensus-badge">
                  {`Consensus · ${sources.length} engines`}
                </span>
                {sources.map((s) => {
                  const p = byId(s.engineId);
                  return (
                    <button
                      key={s.engineId}
                      type="button"
                      className="source-chip"
                      title={`Filter to ${p?.name || s.engineId}`}
                      onClick={() => {
                        setFilterByTurn((prevF) => ({ ...prevF, [turn.id]: s.engineId }));
                        setPageByTurn((prevP) => ({ ...prevP, [turn.id]: 0 }));
                      }}
                    >
                      <ProviderLogo id={s.engineId} name={p?.name} mini />
                      <span>{`${(p?.name || s.engineId).split(" ")[0]} #${s.rank}`}</span>
                    </button>
                  );
                })}
              </>
            ) : uniqueEngine ? (
              <span className="unique-badge">
                <ProviderLogo id={uniqueEngine.id} name={uniqueEngine.name} mini />
                <span>{`Unique to ${uniqueEngine.name} #${sources[0].rank}`}</span>
              </span>
            ) : null}
          </div>

          <div className="votes">
            <button
              type="button"
              className="vote"
              aria-pressed={rating === 1}
              onClick={() => onRate(turn, item, 1)}
            >
              Relevant
            </button>
            <button
              type="button"
              className="vote"
              aria-pressed={rating === 0}
              onClick={() => onRate(turn, item, 0)}
            >
              Not relevant
            </button>
            {full && prev.length > 160 && (
              <button
                type="button"
                className="link-btn more-text"
                onClick={() => toggleSnippet(snippetKey)}
              >
                {isOpen ? "Show less" : "Show more"}
              </button>
            )}
          </div>
        </div>
      </article>
    );
  };

  const renderScorecard = (turn: ChatTurn) => {
    const scoreRows = computeScoreRows(turn, ratings);
    const finished = turn.engines.filter((id) => turn.runs[id]?.state !== "pending").length;
    const best: Record<string, number> = {};
    for (const c of SCORE_COLUMNS) {
      const vals = scoreRows.map((r) => r[c.key]).filter((v): v is number => v != null);
      if (vals.length > 1 && new Set(vals).size > 1) {
        best[c.key] = c.lower ? Math.min(...vals) : Math.max(...vals);
      }
    }

    return (
      <div className="scorecard">
        <h4>{`Comparison · ${finished} of ${turn.engines.length} finished`}</h4>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Engine</th>
                {SCORE_COLUMNS.map((c) => (
                  <th key={c.key} scope="col">
                    {c.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {scoreRows.map((r) => {
                const name = byId(r.id)?.name || r.id;
                return (
                  <tr key={r.id} data-engine={r.id}>
                    <th scope="row">
                      <button
                        type="button"
                        className="td-engine"
                        title={`Filter results to ${name}`}
                        onClick={() => {
                          setFilterByTurn((prev) => ({ ...prev, [turn.id]: r.id }));
                          setPageByTurn((prev) => ({ ...prev, [turn.id]: 0 }));
                        }}
                      >
                        <ProviderLogo id={r.id} name={name} />
                        <span>{name}</span>
                      </button>
                    </th>
                    {r.ms == null ? (
                      <td colSpan={SCORE_COLUMNS.length} className="state">
                        {r.state === "pending" ? "Searching…" : r.state === "cancelled" ? "Stopped" : "Unavailable"}
                      </td>
                    ) : (
                      SCORE_COLUMNS.map((c) => {
                        const val = r[c.key];
                        const isBest = best[c.key] != null && val === best[c.key];
                        return (
                          <td key={c.key} className={isBest ? "best" : undefined}>
                            {val == null ? "–" : c.fmt(r)}
                          </td>
                        );
                      })
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="note">Green marks the best value in each column. Click any engine row to filter results.</p>
      </div>
    );
  };

  const renderTurnBody = (turn: ChatTurn) => {
    const isMulti = turn.engines.length > 1;
    const activeFilter = isMulti ? filterByTurn[turn.id] || "all" : turn.engines[0];
    const allConsensus = buildConsensusItems(turn);
    const pendingCount = turn.engines.filter((id) => turn.runs[id]?.state === "pending").length;
    const showScorecard = Boolean(scorecardOpenByTurn[turn.id]);

    // Items to display based on selected engine pill ("all" or specific engineId)
    let visibleItems: ConsensusItem[] = [];
    let filteredEngineError: { engineId: string; message: string; state: string } | null = null;

    if (activeFilter === "all") {
      visibleItems = allConsensus;
    } else {
      const run = turn.runs[activeFilter];
      if (!run || run.state === "pending") {
        visibleItems = [];
      } else if (run.state !== "done" || run.data?.status !== "success") {
        const limit = run.state === "error" && /limit|too many/i.test(run.error || "") ? run.error : null;
        filteredEngineError = {
          engineId: activeFilter,
          state: run.state,
          message:
            run.state === "cancelled"
              ? "Search stopped."
              : run.state !== "done"
                ? limit || friendlyError()
                : friendlyError(run.data?.error_kind),
        };
      } else {
        const results = [...(run.data.results || [])];
        if (turn.order === "newest") {
          results.sort((a, b) => (publishedMs(b.published_at) ?? -Infinity) - (publishedMs(a.published_at) ?? -Infinity));
        }
        visibleItems = results.map((r) => ({
          key: (r.canonical_url || r.url || String(r.rank)).toLowerCase(),
          item: r,
          sources: [{ engineId: activeFilter, rank: r.provider_rank || r.rank }],
          avgRank: r.provider_rank || r.rank,
          newestMs: publishedMs(r.published_at) ?? -Infinity,
        }));
      }
    }

    const totalPages = Math.max(1, Math.ceil(visibleItems.length / PAGE_SIZE));
    const page = Math.min(pageByTurn[turn.id] || 0, totalPages - 1);
    const slice = visibleItems.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

    const windowed = Object.values(turn.runs).find((r) => r.data?.window)?.data?.window;
    const info = [
      windowed ? `Showing results from the ${WINDOW_LABEL[windowed] || windowed}.` : "",
      turn.queries.length ? `Also searched: ${turn.queries.join(" · ")}` : "",
    ].filter(Boolean);

    return (
      <div className="assistant-msg unified-msg">
        {/* Top Engine Filter Pill Strip */}
        <div className="engine-pill-bar">
          <div className="engine-pills-scroll" role="tablist" aria-label="Filter results by engine">
            {isMulti && (
              <button
                type="button"
                role="tab"
                className={`engine-filter-pill${activeFilter === "all" ? " active" : ""}`}
                aria-selected={activeFilter === "all"}
                onClick={() => {
                  setFilterByTurn((prev) => ({ ...prev, [turn.id]: "all" }));
                  setPageByTurn((prev) => ({ ...prev, [turn.id]: 0 }));
                }}
              >
                <span>{`All · ${allConsensus.length} unique`}</span>
              </button>
            )}

            {turn.engines.map((id) => {
              const p = byId(id);
              const run = turn.runs[id];
              const isSelected = activeFilter === id;
              const isPending = !run || run.state === "pending";
              const isFail = run && run.state !== "pending" && (run.state !== "done" || run.data?.status !== "success");
              const count = run?.data?.results?.length ?? 0;

              return (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  className={`engine-filter-pill${isSelected ? " active" : ""}${isFail ? " is-error" : ""}`}
                  aria-selected={isSelected}
                  onClick={() => {
                    setFilterByTurn((prev) => ({ ...prev, [turn.id]: id }));
                    setPageByTurn((prev) => ({ ...prev, [turn.id]: 0 }));
                  }}
                >
                  <ProviderLogo id={id} name={p?.name} mini />
                  <span>{(p?.name || id).split(" ")[0]}</span>
                  <span className="pill-stat">
                    {isPending ? "…" : isFail ? "!" : count}
                  </span>
                </button>
              );
            })}
          </div>

          <div className="turn-actions-right">
            {isMulti && (
              <button
                type="button"
                className="scorecard-toggle-btn"
                aria-expanded={showScorecard}
                onClick={() =>
                  setScorecardOpenByTurn((prev) => ({ ...prev, [turn.id]: !prev[turn.id] }))
                }
              >
                <span>Scorecard</span>
                {showScorecard ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
              </button>
            )}
            <select
              className="order"
              aria-label="Result order"
              value={turn.order}
              onChange={(e) => {
                const order = e.target.value as "engine" | "newest";
                setPageByTurn((prev) => ({ ...prev, [turn.id]: 0 }));
                onUpdateTurn(turn.id, (t) => ({ ...t, order }));
              }}
            >
              <option value="engine">Consensus / Rank</option>
              <option value="newest">Newest first</option>
            </select>
          </div>
        </div>

        {(info.length > 0 || pendingCount > 0) && (
          <div className="turn-status-row">
            {info.length > 0 && <p className="note turn-info">{info.join(" ")}</p>}
            {pendingCount > 0 && (
              <div className="loading-pulse">
                <span className="dot-pulse" />
                <span>{`Searching ${pendingCount} engine${pendingCount > 1 ? "s" : ""}…`}</span>
              </div>
            )}
          </div>
        )}

        {/* Collapsible Scorecard */}
        {isMulti && showScorecard && renderScorecard(turn)}

        {/* Unified Single-Column Results Feed */}
        <div className="unified-feed">
          {filteredEngineError ? (
            <div className="engine-error-box">
              <div className="error" role="alert">
                {filteredEngineError.message}
              </div>
              <button
                type="button"
                className="retry-btn"
                onClick={() => onRetryEngine(turn, filteredEngineError!.engineId)}
              >
                Retry
              </button>
            </div>
          ) : activeFilter !== "all" && (!turn.runs[activeFilter] || turn.runs[activeFilter].state === "pending") ? (
            <div className="loading-pulse">
              <span className="dot-pulse" />
              <span>{`Waiting for ${byId(activeFilter)?.name || activeFilter}…`}</span>
            </div>
          ) : slice.length === 0 ? (
            pendingCount > 0 ? (
              <div className="loading-pulse">
                <span className="dot-pulse" />
                <span>Collecting results across engines…</span>
              </div>
            ) : (
              <div className="empty">No results found.</div>
            )
          ) : (
            slice.map((entry, idx) =>
              renderConsensusCard(turn, entry, page * PAGE_SIZE + idx + 1, isMulti)
            )
          )}
        </div>

        {/* Failed engines banner in "All" view for quick 1-click retry */}
        {activeFilter === "all" &&
          isMulti &&
          pendingCount === 0 &&
          turn.engines.some((id) => {
            const r = turn.runs[id];
            return r && r.state !== "pending" && (r.state !== "done" || r.data?.status !== "success");
          }) && (
            <div className="failed-engines-bar">
              <span>Engines with errors:</span>
              {turn.engines
                .filter((id) => {
                  const r = turn.runs[id];
                  return r && r.state !== "pending" && (r.state !== "done" || r.data?.status !== "success");
                })
                .map((id) => (
                  <button
                    key={id}
                    type="button"
                    className="retry-chip"
                    onClick={() => onRetryEngine(turn, id)}
                  >
                    <ProviderLogo id={id} name={byId(id)?.name} mini />
                    <span>{`Retry ${byId(id)?.name || id}`}</span>
                  </button>
                ))}
            </div>
          )}

        {/* Pagination & Find More */}
        {totalPages > 1 && (
          <nav className="pager" aria-label="Result pages">
            <button
              type="button"
              disabled={page <= 0}
              onClick={() => setPageByTurn((prev) => ({ ...prev, [turn.id]: page - 1 }))}
            >
              Previous
            </button>
            <span>{`Page ${page + 1} of ${totalPages}`}</span>
            <button
              type="button"
              disabled={page + 1 >= totalPages}
              onClick={() => setPageByTurn((prev) => ({ ...prev, [turn.id]: page + 1 }))}
            >
              Next
            </button>
          </nav>
        )}

        {!isMulti &&
          !turn.deep &&
          (turn.runs[turn.engines[0]]?.data?.results?.length || 0) > 0 && (
            <button
              type="button"
              className="more-btn"
              onClick={() => onFindMore(turn, turn.engines[0])}
            >
              Find more results
            </button>
          )}
      </div>
    );
  };

  return (
    <>
      <main id="chat-view" className="chat-scroll" ref={scrollRef}>
        <div className="chat-container">
          {!activeThread && (
            <section id="welcome-hero" className="welcome-hero">
              <div id="hero-logo" className="hero-logo" aria-hidden="true">
                <BrandLogo size={50} />
              </div>
              <h2>Search across engines, unified.</h2>
              <p>
                Run all {usableProviders.length || 10} search engines together in one clean consensus feed, or pick a single engine from the composer below.
              </p>
            </section>
          )}

          <section id="output" className="chat-thread" aria-live="polite">
            {activeThread?.turns.map((turn) => (
              <div key={turn.id} className="chat-turn" data-turn={turn.id}>
                <div className="user-msg">
                  <div className="user-msg-text">{turn.query}</div>
                </div>
                {renderTurnBody(turn)}
              </div>
            ))}
          </section>
        </div>
      </main>

      {/* Clean Minimalist Option-A Composer */}
      <footer id="composer-dock" className="composer-dock">
        <form
          id="composer"
          className="composer"
          autoComplete="off"
          onSubmit={(e) => {
            e.preventDefault();
            onSubmitSearch();
          }}
        >
          <div className="composer-inline-row">
            <div className="selector" id="selector-wrap" ref={selectorRef}>
              <button
                type="button"
                id="provider-button"
                aria-haspopup="listbox"
                aria-expanded={dropdownOpen}
                onClick={() => setDropdownOpen((v) => !v)}
              >
                {mode === "compare" ? (
                  <>
                    <span className="logo logo-all" aria-hidden="true">
                      <Layers size={15} />
                    </span>
                    <span id="sel-name">{`All ${usableProviders.length || 10} Engines`}</span>
                  </>
                ) : (
                  <>
                    <span className="logo" id="sel-logo">
                      {selectedProvider ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={selectedProvider.logo} alt={`${selectedProvider.name} logo`} />
                      ) : (
                        "?"
                      )}
                    </span>
                    <span id="sel-name">{selectedProvider ? selectedProvider.name : "Choose engine"}</span>
                  </>
                )}
                <span className="caret">▾</span>
              </button>

              {dropdownOpen && (
                <ul id="provider-list" role="listbox" aria-label="Search engine">
                  <li
                    role="option"
                    tabIndex={0}
                    aria-selected={mode === "compare"}
                    data-id="__all__"
                    onClick={() => {
                      onSetMode("compare");
                      setDropdownOpen(false);
                    }}
                  >
                    <span className="logo logo-all" aria-hidden="true">
                      <Sparkles size={15} />
                    </span>
                    <div className="opt-main">
                      <strong>{`All ${usableProviders.length} Engines (Consensus)`}</strong>
                      <span className="badge s-available">Recommended</span>
                    </div>
                    <div className="opt-desc">
                      Runs every available engine together and merges consensus + unique finds into one feed.
                    </div>
                  </li>

                  {usableProviders.map((p) => (
                    <li
                      key={p.id}
                      role="option"
                      tabIndex={p.executable ? 0 : -1}
                      aria-disabled={!p.executable}
                      aria-selected={mode === "single" && selectedProviderId === p.id}
                      data-id={p.id}
                      onClick={() => {
                        if (!p.executable) return;
                        onSelectProvider(p.id);
                        onSetMode("single");
                        setDropdownOpen(false);
                      }}
                    >
                      <ProviderLogo id={p.id} name={p.name} src={p.logo} />
                      <div className="opt-main">
                        <strong>{p.name}</strong>
                        <span className="badge">{p.category.replaceAll("_", " ")}</span>
                        <span className={`badge s-${p.status}`}>{STATUS_LABEL[p.status] || p.status}</span>
                      </div>
                      <div className="opt-desc">{p.executable ? p.description : p.status_detail}</div>
                      {p.executable && p.capabilities.length > 0 && (
                        <div className="caps">
                          {p.capabilities.map((c) => (
                            <span key={c} className="badge">
                              {CAP_LABEL[c] || c}
                            </span>
                          ))}
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="composer-input-wrap composer-flex-input">
              <label htmlFor="query" className="sr">
                Search query
              </label>
              <textarea
                ref={queryInputRef}
                id="query"
                rows={1}
                maxLength={500}
                placeholder="Search anything…"
                required
                value={queryText}
                onChange={(e) => onQueryTextChange(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    onSubmitSearch();
                  }
                }}
              />
            </div>

            <div className="composer-submit-group">
              {isThreadBusy && (
                <button type="button" id="cancel" className="cancel-btn" onClick={onStopActive}>
                  Stop
                </button>
              )}
              <button type="submit" id="go" className="primary">
                Search
              </button>
            </div>
          </div>

          {notice && (
            <p id="notice" className="notice" role="status">
              {notice}
            </p>
          )}
        </form>
      </footer>
    </>
  );
}
