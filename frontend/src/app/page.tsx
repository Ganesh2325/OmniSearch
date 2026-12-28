"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AnalyticsDashboard } from "@/components/AnalyticsDashboard";
import { ProvidersPanel } from "@/components/ProvidersPanel";
import { SearchWorkspace } from "@/components/SearchWorkspace";
import { ShareModal } from "@/components/ShareModal";
import { Sidebar } from "@/components/Sidebar";
import {
  copyTextToClipboard,
  expandQuery,
  fetchProviders,
  fetchSharedChat,
  loadRatingsFromStorage,
  loadThreadsFromStorage,
  newId,
  ratingKey,
  runSearch,
  saveRatingsToStorage,
  saveThreadsToStorage,
  shareChatApi,
  slimShareTurns,
} from "@/lib/api";
import { STORAGE_THEME } from "@/lib/constants";
import type { ChatThread, ChatTurn, ProviderInfo, SearchMode, SearchResult, ViewMode } from "@/types/omnisearch";

export default function HomePage() {
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [sharedServer, setSharedServer] = useState(false);
  const [selectedProviderId, setSelectedProviderId] = useState<string | null>(null);
  const [mode, setMode] = useState<SearchMode>("compare");
  const [threads, setThreads] = useState<ChatThread[]>([]);
  const [activeThreadId, setActiveThreadId] = useState<string | null>(null);
  const [activeView, setActiveView] = useState<ViewMode>("search");
  const [queryText, setQueryText] = useState("");
  const [notice, setNotice] = useState("");
  const [ratings, setRatings] = useState<Record<string, number>>({});
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [sidebarMobileOpen, setSidebarMobileOpen] = useState(false);
  const [shareModalUrl, setShareModalUrl] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const runningControllersRef = useRef<Map<string, Set<AbortController>>>(new Map());
  const queryInputRef = useRef<HTMLTextAreaElement | null>(null);
  const toastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const showToastMsg = useCallback((msg: string) => {
    setToast(msg);
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    toastTimerRef.current = setTimeout(() => setToast(null), 2400);
  }, []);

  // Theme initialization
  useEffect(() => {
    const saved = localStorage.getItem(STORAGE_THEME) as "dark" | "light" | null;
    const prefersLight = window.matchMedia?.("(prefers-color-scheme: light)").matches;
    const next = saved || (prefersLight ? "light" : "dark");
    setTheme(next);
    document.documentElement.setAttribute("data-theme", next);
  }, []);

  const toggleTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem(STORAGE_THEME, next);
  };

  // Load local threads, ratings, providers & any shared chat (?share=<id>)
  const refreshProviders = useCallback(async () => {
    const data = await fetchProviders();
    setProviders(data.providers);
    setSharedServer(Boolean(data.shared));
    const usableList = data.providers.filter((p) => p.executable);
    if (usableList.length <= 1) setMode("single");
    setSelectedProviderId((prev) => {
      if (prev) return prev;
      const ready = (p: ProviderInfo) => p.executable && p.capabilities.length > 0;
      return (
        data.providers.find((p) => ready(p) && p.has_key) ||
        data.providers.find((p) => ready(p) && p.keyless) ||
        data.providers.find(ready)
      )?.id || null;
    });
    if (data.providers.some((p) => p.status === "checking")) {
      setTimeout(() => refreshProviders().catch(() => {}), 1500);
    }
  }, []);

  useEffect(() => {
    const initialThreads = loadThreadsFromStorage();
    setThreads(initialThreads);
    setRatings(loadRatingsFromStorage());

    refreshProviders()
      .then(async () => {
        const shareId = new URLSearchParams(window.location.search).get("share");
        if (!shareId) return;
        try {
          const shared = await fetchSharedChat(shareId);
          setThreads((prev) => {
            const existing = prev.find((t) => t.shareId === shared.id || t.id === `share-${shared.id}`);
            if (existing) {
              setActiveThreadId(existing.id);
              return prev;
            }
            const nextThread: ChatThread = {
              id: `share-${shared.id}`,
              shareId: shared.id,
              title: shared.title,
              turns: shared.turns || [],
            };
            const updated = [nextThread, ...prev];
            saveThreadsToStorage(updated);
            setActiveThreadId(nextThread.id);
            return updated;
          });
          setActiveView("search");
        } catch (err) {
          setNotice(`Could not load shared chat: ${(err as Error).message}`);
        }
      })
      .catch((err) => setNotice(`Could not load providers: ${(err as Error).message}`));
  }, [refreshProviders]);

  const updateThreads = useCallback((updater: (prev: ChatThread[]) => ChatThread[]) => {
    setThreads((prev) => {
      const next = updater(prev);
      saveThreadsToStorage(next);
      return next;
    });
  }, []);

  const updateTurnInThread = useCallback(
    (threadId: string, turnId: string, updater: (t: ChatTurn) => ChatTurn) => {
      updateThreads((prev) =>
        prev.map((th) =>
          th.id !== threadId ? th : { ...th, turns: th.turns.map((t) => (t.id !== turnId ? t : updater(t))) }
        )
      );
    },
    [updateThreads]
  );

  const startNewThread = useCallback(() => {
    setActiveThreadId(null);
    setQueryText("");
    setActiveView("search");
    setSidebarMobileOpen(false);
    setTimeout(() => queryInputRef.current?.focus(), 0);
  }, []);

  // Keyboard shortcut Ctrl+K
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        startNewThread();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [startNewThread]);

  const runEngineCall = async (threadId: string, turn: ChatTurn, engineId: string, signal: AbortSignal) => {
    try {
      const data = await runSearch(
        {
          query: turn.query,
          provider: engineId,
          max_results: 20,
          freshness: turn.freshness,
          queries: turn.queries,
          compare_id: turn.compareId,
        },
        signal
      );
      updateTurnInThread(threadId, turn.id, (t) => ({
        ...t,
        runs: { ...t.runs, [engineId]: { state: "done", page: 0, data } },
      }));
    } catch (err) {
      const isAbort = (err as Error).name === "AbortError";
      updateTurnInThread(threadId, turn.id, (t) => ({
        ...t,
        runs: {
          ...t.runs,
          [engineId]: { state: isAbort ? "cancelled" : "error", page: 0, error: (err as Error).message },
        },
      }));
    }
  };

  const executeTurn = async (threadId: string, turn: ChatTurn, engines: string[]) => {
    const controller = new AbortController();
    if (!runningControllersRef.current.has(turn.id)) {
      runningControllersRef.current.set(turn.id, new Set());
    }
    runningControllersRef.current.get(turn.id)!.add(controller);

    let activeQueries = turn.queries;
    if (turn.deep && !activeQueries.length) {
      try {
        const d = await expandQuery(turn.query, controller.signal);
        activeQueries = d.queries;
        updateTurnInThread(threadId, turn.id, (t) => ({ ...t, queries: activeQueries }));
      } catch (err) {
        if ((err as Error).name !== "AbortError") setNotice("Could not search for more results.");
      }
    }

    const updatedTurn = { ...turn, queries: activeQueries };
    await Promise.all(engines.map((id) => runEngineCall(threadId, updatedTurn, id, controller.signal)));

    runningControllersRef.current.get(turn.id)?.delete(controller);
    if (!runningControllersRef.current.get(turn.id)?.size) {
      runningControllersRef.current.delete(turn.id);
    }
    refreshProviders().catch(() => {});
  };

  const usableProviders = providers.filter((p) => p.executable);
  const activeThread = threads.find((t) => t.id === activeThreadId) || null;

  const submitQuery = async (overrideQuery?: string) => {
    const q = (overrideQuery ?? queryText).trim();
    if (!q) return;
    const isCompare = mode === "compare";
    const engines = isCompare
      ? usableProviders.map((p) => p.id)
      : selectedProviderId
        ? [selectedProviderId]
        : [];

    if (!engines.length) {
      setNotice("Choose a search engine first.");
      return;
    }
    setNotice("");

    const turn: ChatTurn = {
      id: newId(),
      query: q,
      mode: isCompare ? "compare" : "single",
      engines,
      freshness: "auto",
      deep: false,
      queries: [],
      compareId: isCompare ? newId() : null,
      order: "engine",
      runs: Object.fromEntries(engines.map((id) => [id, { state: "pending" as const, page: 0 }])),
    };

    let targetThreadId = activeThreadId;
    if (!targetThreadId || !threads.some((t) => t.id === targetThreadId)) {
      const created: ChatThread = { id: newId(), title: q.slice(0, 48), turns: [turn] };
      targetThreadId = created.id;
      setActiveThreadId(created.id);
      updateThreads((prev) => [created, ...prev]);
    } else {
      updateThreads((prev) =>
        prev.map((th) => (th.id === targetThreadId ? { ...th, turns: [...th.turns, turn] } : th))
      );
    }

    if (!overrideQuery) setQueryText("");
    await executeTurn(targetThreadId, turn, engines);
  };

  const handleStopActive = () => {
    if (!activeThread) return;
    for (const turn of activeThread.turns) {
      runningControllersRef.current.get(turn.id)?.forEach((c) => c.abort());
    }
  };

  const handleRate = (turn: ChatTurn, item: SearchResult, value: number) => {
    const key = ratingKey(turn, item);
    setRatings((prev) => {
      const next = { ...prev };
      if (next[key] === value) delete next[key];
      else next[key] = value;
      saveRatingsToStorage(next);
      return next;
    });
  };

  const handleRetryEngine = (turn: ChatTurn, engineId: string) => {
    if (!activeThread) return;
    const nextTurn: ChatTurn = {
      ...turn,
      runs: { ...turn.runs, [engineId]: { state: "pending", page: 0 } },
    };
    updateTurnInThread(activeThread.id, turn.id, () => nextTurn);
    executeTurn(activeThread.id, nextTurn, [engineId]);
  };

  const handleFindMore = (turn: ChatTurn, engineId: string) => {
    if (!activeThread) return;
    const nextTurn: ChatTurn = {
      ...turn,
      deep: true,
      queries: [],
      runs: { ...turn.runs, [engineId]: { state: "pending", page: 0 } },
    };
    updateTurnInThread(activeThread.id, turn.id, () => nextTurn);
    executeTurn(activeThread.id, nextTurn, [engineId]);
  };

  const createShareLink = async (t: ChatThread): Promise<string> => {
    if (!t.turns.length) throw new Error("Nothing in this chat to share yet.");
    const res = await shareChatApi({
      id: t.shareId,
      title: t.title,
      turns: slimShareTurns(t.turns),
    });
    updateThreads((prev) => prev.map((x) => (x.id === t.id ? { ...x, shareId: res.id } : x)));
    return window.location.origin + res.path;
  };

  const handleShareThread = async (t: ChatThread) => {
    try {
      const url = await createShareLink(t);
      setShareModalUrl(url);
    } catch (err) {
      showToastMsg((err as Error).message || "Could not create share link");
    }
  };

  const handleCopyLinkThread = async (t: ChatThread) => {
    try {
      const url = await createShareLink(t);
      await copyTextToClipboard(url);
      showToastMsg("Link copied to clipboard");
    } catch (err) {
      showToastMsg((err as Error).message || "Could not copy link");
    }
  };

  const handleTogglePinThread = (t: ChatThread) => {
    const nextPinned = !t.pinned;
    updateThreads((prev) => {
      const updated = prev.map((x) => (x.id === t.id ? { ...x, pinned: nextPinned } : x));
      if (!nextPinned) return updated;
      const target = updated.find((x) => x.id === t.id);
      return target ? [target, ...updated.filter((x) => x.id !== t.id)] : updated;
    });
    showToastMsg(nextPinned ? "Chat pinned" : "Chat unpinned");
  };

  const handleRenameThread = (t: ChatThread, nextTitle: string) => {
    updateThreads((prev) => prev.map((x) => (x.id === t.id ? { ...x, title: nextTitle } : x)));
  };

  const handleDeleteThread = (t: ChatThread) => {
    updateThreads((prev) => prev.filter((x) => x.id !== t.id));
    if (activeThreadId === t.id) startNewThread();
    showToastMsg("Chat deleted");
  };

  const isCurrentThreadBusy = Boolean(
    activeThread?.turns.some((turn) => Object.values(turn.runs).some((r) => r.state === "pending"))
  );

  const shellClass = `app-shell${sidebarCollapsed ? " sidebar-collapsed" : ""}${sidebarMobileOpen ? " sidebar-mobile-open" : ""}`;

  return (
    <div className={shellClass}>
      <Sidebar
        activeView={activeView}
        onSwitchView={(v) => {
          setActiveView(v);
          setSidebarMobileOpen(false);
        }}
        threads={threads}
        activeThreadId={activeThreadId}
        onNewChat={startNewThread}
        onOpenThread={(id) => setActiveThreadId(id)}
        onShareThread={handleShareThread}
        onCopyLinkThread={handleCopyLinkThread}
        onTogglePinThread={handleTogglePinThread}
        onRenameThread={handleRenameThread}
        onDeleteThread={handleDeleteThread}
        onSampleQuery={(q) => {
          setActiveView("search");
          setSidebarMobileOpen(false);
          setQueryText(q);
          submitQuery(q);
        }}
        usableCount={usableProviders.length}
        totalCount={providers.length}
        theme={theme}
        onToggleTheme={toggleTheme}
        onCloseMobile={() => setSidebarMobileOpen(false)}
      />

      {sidebarMobileOpen && (
        <div
          id="sidebar-backdrop"
          className="sidebar-backdrop"
          onClick={() => setSidebarMobileOpen(false)}
        />
      )}

      <div className="workspace">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              id="sidebar-open"
              className="icon-btn"
              aria-label="Toggle sidebar"
              title="Toggle sidebar"
              onClick={() => {
                if (window.innerWidth <= 820) setSidebarMobileOpen((v) => !v);
                else setSidebarCollapsed((v) => !v);
              }}
            >
              ☰
            </button>
            <h1 id="thread-title" className="thread-title">
              {activeThread ? activeThread.title : "Unified Search"}
            </h1>
          </div>

          <div className="topbar-tabs" role="tablist" aria-label="Workspace sections">
            {(
              [
                ["search", "Search"],
                ["analytics", "Analytics"],
                ["providers", "Providers"],
              ] as Array<[ViewMode, string]>
            ).map(([v, label]) => (
              <button
                key={v}
                type="button"
                role="tab"
                id={`tab-${v}`}
                className="top-tab"
                aria-selected={activeView === v}
                onClick={() => setActiveView(v)}
              >
                {label}
              </button>
            ))}
          </div>
        </header>

        {activeView === "search" && (
          <SearchWorkspace
            providers={providers}
            usableProviders={usableProviders}
            selectedProviderId={selectedProviderId}
            onSelectProvider={setSelectedProviderId}
            mode={mode}
            onSetMode={setMode}
            activeThread={activeThread}
            queryText={queryText}
            onQueryTextChange={setQueryText}
            notice={notice}
            onSubmitSearch={() => submitQuery()}
            onStopActive={handleStopActive}
            isThreadBusy={isCurrentThreadBusy}
            ratings={ratings}
            onRate={handleRate}
            onRetryEngine={handleRetryEngine}
            onFindMore={handleFindMore}
            onUpdateTurn={(turnId, updater) => {
              if (activeThread) updateTurnInThread(activeThread.id, turnId, updater);
            }}
            queryInputRef={queryInputRef}
          />
        )}

        {activeView === "analytics" && (
          <AnalyticsDashboard providers={providers} sharedServer={sharedServer} />
        )}

        {activeView === "providers" && <ProvidersPanel providers={providers} />}
      </div>

      <ShareModal url={shareModalUrl} onClose={() => setShareModalUrl(null)} onCopied={showToastMsg} />

      {toast && (
        <div className="toast-banner" role="status">
          {toast}
        </div>
      )}
    </div>
  );
}
