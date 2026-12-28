"use client";

import { useEffect, useRef, useState } from "react";
import { Link2, MoreHorizontal, Pencil, Pin, Share, Trash2 } from "lucide-react";
import type { ChatThread, ViewMode } from "@/types/omnisearch";
import { BrandLogo } from "./Logos";

interface SidebarProps {
  activeView: ViewMode;
  onSwitchView: (view: ViewMode) => void;
  threads: ChatThread[];
  activeThreadId: string | null;
  onNewChat: () => void;
  onOpenThread: (id: string) => void;
  onShareThread: (thread: ChatThread) => void;
  onCopyLinkThread: (thread: ChatThread) => void;
  onTogglePinThread: (thread: ChatThread) => void;
  onRenameThread: (thread: ChatThread, nextTitle: string) => void;
  onDeleteThread: (thread: ChatThread) => void;
  onSampleQuery: (query: string) => void;
  usableCount: number;
  totalCount: number;
  theme: "dark" | "light";
  onToggleTheme: () => void;
  onCloseMobile: () => void;
}

const threadBusy = (t: ChatThread) =>
  t.turns.some((turn) => Object.values(turn.runs).some((r) => r.state === "pending"));

export function Sidebar({
  activeView,
  onSwitchView,
  threads,
  activeThreadId,
  onNewChat,
  onOpenThread,
  onShareThread,
  onCopyLinkThread,
  onTogglePinThread,
  onRenameThread,
  onDeleteThread,
  onSampleQuery,
  usableCount,
  totalCount,
  theme,
  onToggleTheme,
  onCloseMobile,
}: SidebarProps) {
  const [menuThreadId, setMenuThreadId] = useState<string | null>(null);
  const [menuPos, setMenuPos] = useState<{ top: number; left: number }>({ top: 0, left: 0 });
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const renameInputRef = useRef<HTMLInputElement | null>(null);

  const sortedThreads = [...threads.filter((t) => t.pinned), ...threads.filter((t) => !t.pinned)];
  const activeMenuThread = threads.find((t) => t.id === menuThreadId) || null;

  useEffect(() => {
    if (renamingId && renameInputRef.current) {
      renameInputRef.current.focus();
      renameInputRef.current.select();
    }
  }, [renamingId]);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (!target?.closest?.(".chat-menu") && !target?.closest?.(".history-more-btn")) {
        setMenuThreadId(null);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenuThreadId(null);
    };
    document.addEventListener("click", onDocClick);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("click", onDocClick);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, []);

  const openMenu = (t: ChatThread, btn: HTMLButtonElement) => {
    if (menuThreadId === t.id) {
      setMenuThreadId(null);
      return;
    }
    const rect = btn.getBoundingClientRect();
    setMenuPos({
      top: Math.min(window.innerHeight - 230, Math.max(8, rect.bottom + 4)),
      left: Math.min(window.innerWidth - 200, Math.max(8, rect.right - 24)),
    });
    setMenuThreadId(t.id);
  };

  const commitRename = (t: ChatThread, save: boolean) => {
    const next = renameValue.trim();
    if (save && next) onRenameThread(t, next);
    setRenamingId(null);
  };

  return (
    <aside id="sidebar" className="sidebar" aria-label="Workspace navigation">
      <div className="sidebar-head">
        <div className="brand">
          <span id="brand-logo" className="brand-logo" aria-hidden="true">
            <BrandLogo />
          </span>
          <div className="brand-text">
            <span className="brand-name">OmniSearch</span>
            <span className="brand-sub">Search &amp; Analytics</span>
          </div>
        </div>
        <button type="button" id="sidebar-close" className="icon-btn mobile-only" aria-label="Close sidebar" onClick={onCloseMobile}>
          ✕
        </button>
      </div>

      <div className="sidebar-actions">
        <button type="button" id="new-chat" className="new-chat-btn" onClick={onNewChat}>
          <span aria-hidden="true">＋</span>
          <span>New search</span>
          <kbd>Ctrl K</kbd>
        </button>
      </div>

      <nav className="sidebar-nav" aria-label="Workspace views">
        <button
          type="button"
          id="nav-search"
          className={`nav-btn${activeView === "search" ? " active" : ""}`}
          onClick={() => onSwitchView("search")}
        >
          <span>Search Chat</span>
        </button>
        <button
          type="button"
          id="nav-analytics"
          className={`nav-btn${activeView === "analytics" ? " active" : ""}`}
          onClick={() => onSwitchView("analytics")}
        >
          <span>Analytics</span>
        </button>
        <button
          type="button"
          id="nav-providers"
          className={`nav-btn${activeView === "providers" ? " active" : ""}`}
          onClick={() => onSwitchView("providers")}
        >
          <span>Providers</span>
          <span id="provider-count-pill" className="pill-count">
            {totalCount ? `${usableCount} / ${totalCount}` : ""}
          </span>
        </button>
      </nav>

      <div className="sidebar-section">
        <div className="sidebar-label">Recent searches</div>
        <ul id="history-list" className="history-list" aria-label="Search history">
          {!sortedThreads.length ? (
            <li className="history-empty">Your searches will appear here.</li>
          ) : (
            sortedThreads.map((t) => {
              const isActive = t.id === activeThreadId;
              const isMenuOpen = menuThreadId === t.id;
              const rowCls = `history-row${isActive ? " active" : ""}${isMenuOpen ? " menu-open" : ""}`;

              if (renamingId === t.id) {
                return (
                  <li key={t.id} className={rowCls} data-id={t.id}>
                    <input
                      ref={renameInputRef}
                      type="text"
                      className="history-rename-input"
                      value={renameValue}
                      maxLength={120}
                      aria-label="Rename chat"
                      onChange={(e) => setRenameValue(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          commitRename(t, true);
                        } else if (e.key === "Escape") {
                          e.preventDefault();
                          commitRename(t, false);
                        }
                      }}
                      onBlur={() => commitRename(t, true)}
                    />
                  </li>
                );
              }

              return (
                <li key={t.id} className={rowCls} data-id={t.id}>
                  <button
                    type="button"
                    className={`history-item${isActive ? " active" : ""}`}
                    title={t.title}
                    onClick={() => {
                      setMenuThreadId(null);
                      onOpenThread(t.id);
                      onSwitchView("search");
                    }}
                  >
                    {t.pinned && (
                      <span className="history-pin" title="Pinned">
                        <Pin size={12} />
                      </span>
                    )}
                    {threadBusy(t) && <span className="dot-pulse" title="Still searching" />}
                    <span className="history-item-title">{t.title}</span>
                  </button>
                  <button
                    type="button"
                    className="history-more-btn"
                    aria-label="Chat options"
                    aria-expanded={isMenuOpen}
                    title="Options"
                    onClick={(e) => {
                      e.stopPropagation();
                      openMenu(t, e.currentTarget);
                    }}
                  >
                    <MoreHorizontal size={15} />
                  </button>
                </li>
              );
            })
          )}
        </ul>
      </div>

      <div className="sidebar-section">
        <div className="sidebar-label">Quick try</div>
        <div className="sample-chips" id="sample-chips">
          <button type="button" className="sample-chip" onClick={() => onSampleQuery("multi-agent AI frameworks 2026")}>
            Multi-agent AI frameworks
          </button>
          <button type="button" className="sample-chip" onClick={() => onSampleQuery("latest LLM benchmark papers")}>
            Latest LLM benchmark papers
          </button>
        </div>
      </div>

      <div className="sidebar-foot">
        <span className="sidebar-foot-label">Appearance</span>
        <button
          type="button"
          id="theme-toggle"
          className="icon-btn"
          aria-label="Toggle color theme"
          title="Toggle theme"
          onClick={onToggleTheme}
        >
          {theme === "dark" ? "☀" : "☾"}
        </button>
      </div>

      {/* ChatGPT-style 3-dots Floating Menu: Share, Copy link, Pin, Rename, Delete */}
      {activeMenuThread && (
        <div
          className="chat-menu"
          role="menu"
          aria-label="Chat actions"
          style={{ top: `${menuPos.top}px`, left: `${menuPos.left}px` }}
        >
          <button
            type="button"
            className="chat-menu-item"
            role="menuitem"
            onClick={() => {
              const target = activeMenuThread;
              setMenuThreadId(null);
              onShareThread(target);
            }}
          >
            <Share size={15} />
            <span>Share</span>
          </button>
          <button
            type="button"
            className="chat-menu-item"
            role="menuitem"
            onClick={() => {
              const target = activeMenuThread;
              setMenuThreadId(null);
              onCopyLinkThread(target);
            }}
          >
            <Link2 size={15} />
            <span>Copy link</span>
          </button>
          <button
            type="button"
            className="chat-menu-item"
            role="menuitem"
            onClick={() => {
              const target = activeMenuThread;
              setMenuThreadId(null);
              onTogglePinThread(target);
            }}
          >
            <Pin size={15} />
            <span>{activeMenuThread.pinned ? "Unpin" : "Pin"}</span>
          </button>
          <button
            type="button"
            className="chat-menu-item"
            role="menuitem"
            onClick={() => {
              const target = activeMenuThread;
              setMenuThreadId(null);
              setRenameValue(target.title);
              setRenamingId(target.id);
            }}
          >
            <Pencil size={15} />
            <span>Rename</span>
          </button>
          <div className="chat-menu-sep" role="separator" />
          <button
            type="button"
            className="chat-menu-item chat-menu-danger"
            role="menuitem"
            onClick={() => {
              const target = activeMenuThread;
              setMenuThreadId(null);
              onDeleteThread(target);
            }}
          >
            <Trash2 size={15} />
            <span>Delete</span>
          </button>
        </div>
      )}
    </aside>
  );
}
