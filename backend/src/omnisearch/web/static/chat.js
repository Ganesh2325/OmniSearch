"use strict";
// Chats: single and compare searches that run in parallel, paging, recency, ratings and the scorecard.
// Loaded before app.js; it only declares things, and uses app.js helpers (h, $, state, api) when called.
// Provider text is untrusted and is only ever inserted as text nodes.

const PAGE_SIZE = 10;
const STORAGE_RATINGS = "omnisearch_ratings_v1";
const WINDOW_LABEL = { day: "past 24 hours", week: "past week", month: "past month", year: "past year" };
const chat = {
  mode: "compare",
  picks: null,
  running: new Map(),
  expanded: new Set(),
  filterByTurn: new Map(),
  pageByTurn: new Map(),
  scorecardOpen: new Set(),
  renamingId: null,
  menuThreadId: null,
};

// Shown instead of technical error text. Details stay in the server's terminal.
const FRIENDLY_ERROR = {
  rate_limit: "This engine is busy right now. Please try again in a moment.",
  timeout: "This engine took too long to answer. Please try again.",
  bad_request: "This engine could not run that search. Try rewording it.",
  not_configured: "This engine is not available yet.",
  unsupported: "This engine is not available yet.",
  no_search_tool: "This engine is not available yet.",
};
const friendly = (kind) => FRIENDLY_ERROR[kind] || "This engine could not complete the search. Please try again later.";

const newId = () => Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, "0")).join("");

// ---------- threads ----------
function loadThreads() {
  try {
    state.threads = JSON.parse(localStorage.getItem(STORAGE_THREADS) || "[]").filter((t) => t.turns.every((x) => x.runs));
  } catch {
    state.threads = [];
  }
  for (const t of state.threads) {
    for (const turn of t.turns) {
      for (const run of Object.values(turn.runs)) if (run.state === "pending") run.state = "cancelled";
    }
  }
  renderHistory();
}

function saveThreads() {
  const slim = (key, value) => (key === "metadata" || key === "provider_data" ? undefined : key === "highlights" && value ? value.slice(0, 2).map((x) => x.slice(0, 1200)) : value);
  try {
    localStorage.setItem(STORAGE_THREADS, JSON.stringify(state.threads.slice(0, 20), slim));
  } catch {
    // storage is full: keep working in memory
  }
  renderHistory();
}

const threadBusy = (t) => t.turns.some((turn) => Object.values(turn.runs).some((r) => r.state === "pending"));

function menuSvg(kind) {
  const common = { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": "1.9", "stroke-linecap": "round", "stroke-linejoin": "round" };
  if (kind === "share") {
    return svgEl("svg", common,
      svgEl("path", { d: "M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8" }),
      svgEl("polyline", { points: "16 6 12 2 8 6" }),
      svgEl("line", { x1: "12", y1: "2", x2: "12", y2: "15" })
    );
  }
  if (kind === "link") {
    return svgEl("svg", common,
      svgEl("path", { d: "M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71" }),
      svgEl("path", { d: "M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71" })
    );
  }
  if (kind === "pin") {
    return svgEl("svg", common,
      svgEl("path", { d: "M12 17v5" }),
      svgEl("path", { d: "M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z" })
    );
  }
  if (kind === "rename") {
    return svgEl("svg", common,
      svgEl("path", { d: "M12 20h9" }),
      svgEl("path", { d: "M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z" })
    );
  }
  return svgEl("svg", common,
    svgEl("polyline", { points: "3 6 5 6 21 6" }),
    svgEl("path", { d: "M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" })
  );
}

let toastTimer = null;
function showToast(msg) {
  document.querySelector(".toast-banner")?.remove();
  clearTimeout(toastTimer);
  const el = h("div", { class: "toast-banner", role: "status" }, msg);
  document.body.append(el);
  toastTimer = setTimeout(() => el.remove(), 2400);
}

function closeChatMenu() {
  document.querySelector(".chat-menu")?.remove();
  if (chat.menuThreadId) {
    chat.menuThreadId = null;
    renderHistory();
  }
}

function slimShareTurns(turns) {
  return turns.map((t) => ({
    id: t.id,
    query: t.query,
    mode: t.mode,
    engines: t.engines,
    freshness: t.freshness || "auto",
    deep: !!t.deep,
    queries: t.queries || [],
    compareId: t.compareId || null,
    order: t.order || "engine",
    runs: Object.fromEntries(
      Object.entries(t.runs || {}).map(([pid, run]) => {
        if (run.state !== "done" || !run.data) return [pid, { state: run.state === "pending" ? "cancelled" : run.state, error: run.error, page: 0 }];
        const d = run.data;
        return [pid, {
          state: "done",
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
        }];
      })
    ),
  }));
}

async function createShareUrl(t) {
  if (!t.turns?.length) throw new Error("Nothing in this chat to share yet.");
  const payload = { id: t.shareId || undefined, title: t.title, turns: slimShareTurns(t.turns) };
  const res = await api("/api/chats/share", payload);
  t.shareId = res.id;
  saveThreads();
  return window.location.origin + res.path;
}

async function copyText(text) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const ta = h("textarea", { class: "sr" }, text);
  document.body.append(ta);
  ta.select();
  document.execCommand("copy");
  ta.remove();
}

function openShareModal(t, url) {
  document.querySelector(".share-backdrop")?.remove();
  const input = h("input", { type: "text", class: "share-link-input", value: url, readonly: true, "aria-label": "Share link" });
  const copyBtn = h("button", { type: "button", class: "primary" }, "Copy link");
  copyBtn.addEventListener("click", async () => {
    await copyText(url);
    copyBtn.textContent = "Copied!";
    showToast("Share link copied to clipboard");
    setTimeout(() => { copyBtn.textContent = "Copy link"; }, 1800);
  });
  const closeBtn = h("button", { type: "button", class: "icon-btn", "aria-label": "Close" }, "✕");
  const backdrop = h(
    "div",
    { class: "share-backdrop" },
    h(
      "div",
      { class: "share-modal", role: "dialog", "aria-modal": "true", "aria-label": "Share chat" },
      h("div", { class: "share-modal-head" }, h("h3", {}, "Share chat"), closeBtn),
      h("p", { class: "share-modal-sub" }, "Anyone with access to this OmniSearch deployment can open this link and view the search thread."),
      h("div", { class: "share-link-row" }, input, copyBtn)
    )
  );
  const close = () => backdrop.remove();
  closeBtn.addEventListener("click", close);
  backdrop.addEventListener("click", (e) => { if (e.target === backdrop) close(); });
  document.body.append(backdrop);
  input.select();
}

async function handleShare(t) {
  try {
    const url = await createShareUrl(t);
    openShareModal(t, url);
  } catch (err) {
    showToast(err.message || "Could not create share link");
  }
}

async function handleCopyLink(t) {
  try {
    const url = await createShareUrl(t);
    await copyText(url);
    showToast("Link copied to clipboard");
  } catch (err) {
    showToast(err.message || "Could not copy link");
  }
}

function togglePinThread(t) {
  t.pinned = !t.pinned;
  if (t.pinned) {
    state.threads = [t, ...state.threads.filter((x) => x.id !== t.id)];
  }
  saveThreads();
  showToast(t.pinned ? "Chat pinned" : "Chat unpinned");
}

function startRenameThread(t) {
  chat.renamingId = t.id;
  renderHistory();
  const inp = document.querySelector(`.history-row[data-id="${t.id}"] .history-rename-input`);
  if (inp) {
    inp.focus();
    inp.select();
  }
}

function deleteThread(t) {
  state.threads = state.threads.filter((x) => x.id !== t.id);
  if (state.activeThreadId === t.id) {
    saveThreads();
    startNewThread();
  } else {
    saveThreads();
  }
  showToast("Chat deleted");
}

function openChatMenu(t, btn) {
  const wasSame = chat.menuThreadId === t.id;
  // Measure button BEFORE renderHistory() replaces the DOM node
  const rect = btn.getBoundingClientRect();
  closeChatMenu();
  if (wasSame) return;
  chat.menuThreadId = t.id;
  renderHistory();

  const menu = h("div", { class: "chat-menu", role: "menu", "aria-label": "Chat actions" });
  const addItem = (icon, label, fn, danger = false) => {
    const b = h("button", { type: "button", class: "chat-menu-item" + (danger ? " chat-menu-danger" : ""), role: "menuitem" }, menuSvg(icon), h("span", {}, label));
    b.addEventListener("click", (e) => {
      e.stopPropagation();
      closeChatMenu();
      fn();
    });
    menu.append(b);
  };

  // Exact requested order: Share, Copy link, Pin, Rename, Delete
  addItem("share", "Share", () => handleShare(t));
  addItem("link", "Copy link", () => handleCopyLink(t));
  addItem("pin", t.pinned ? "Unpin" : "Pin", () => togglePinThread(t));
  addItem("rename", "Rename", () => startRenameThread(t));
  menu.append(h("div", { class: "chat-menu-sep", role: "separator" }));
  addItem("delete", "Delete", () => deleteThread(t), true);

  document.body.append(menu);
  const mRect = menu.getBoundingClientRect();
  const top = Math.min(window.innerHeight - mRect.height - 10, Math.max(8, rect.bottom + 4));
  const left = Math.min(window.innerWidth - mRect.width - 10, Math.max(8, rect.right - 24));
  menu.style.top = top + "px";
  menu.style.left = left + "px";
}

function sortedThreads() {
  const pinned = state.threads.filter((t) => t.pinned);
  const rest = state.threads.filter((t) => !t.pinned);
  return [...pinned, ...rest];
}

function renderHistory() {
  const list = $("history-list");
  list.replaceChildren();
  if (!state.threads.length) {
    list.append(h("li", { class: "history-empty" }, "Your searches will appear here."));
    return;
  }
  for (const t of sortedThreads()) {
    const rowCls = "history-row" + (t.id === state.activeThreadId ? " active" : "") + (chat.menuThreadId === t.id ? " menu-open" : "");
    if (chat.renamingId === t.id) {
      const inp = h("input", { type: "text", class: "history-rename-input", value: t.title, maxlength: "120", "aria-label": "Rename chat" });
      let done = false;
      const commit = (save) => {
        if (done) return;
        done = true;
        const next = inp.value.trim();
        if (save && next) {
          t.title = next;
          if (state.activeThreadId === t.id) $("thread-title").textContent = next;
          saveThreads();
        }
        chat.renamingId = null;
        renderHistory();
      };
      inp.addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); commit(true); }
        if (e.key === "Escape") { e.preventDefault(); commit(false); }
      });
      inp.addEventListener("blur", () => commit(true));
      list.append(h("li", { class: rowCls, "data-id": t.id }, inp));
      continue;
    }

    const btn = h(
      "button",
      { type: "button", class: "history-item" + (t.id === state.activeThreadId ? " active" : ""), title: t.title },
      t.pinned ? h("span", { class: "history-pin", title: "Pinned" }, menuSvg("pin")) : null,
      threadBusy(t) ? h("span", { class: "dot-pulse", title: "Still searching" }) : null,
      h("span", { class: "history-item-title" }, t.title)
    );
    btn.addEventListener("click", () => {
      closeChatMenu();
      openThread(t.id);
      switchView("search");
    });

    const more = h(
      "button",
      { type: "button", class: "history-more-btn", "aria-label": "Chat options", "aria-expanded": String(chat.menuThreadId === t.id), title: "Options" },
      "⋯"
    );
    more.addEventListener("click", (e) => {
      e.stopPropagation();
      openChatMenu(t, more);
    });

    list.append(h("li", { class: rowCls, "data-id": t.id }, btn, more));
  }
}

async function loadSharedFromUrl() {
  const shareId = new URLSearchParams(window.location.search).get("share");
  if (!shareId) return;
  try {
    const data = await api("/api/chats/share?id=" + encodeURIComponent(shareId));
    let existing = state.threads.find((t) => t.shareId === data.id || t.id === "share-" + data.id);
    if (!existing) {
      existing = { id: "share-" + data.id, shareId: data.id, title: data.title, turns: data.turns || [] };
      state.threads.unshift(existing);
      saveThreads();
    }
    openThread(existing.id);
    switchView("search");
  } catch (err) {
    showNotice("Could not load shared chat: " + err.message);
  }
}

document.addEventListener("click", (e) => {
  if (!e.target.closest?.(".chat-menu") && !e.target.closest?.(".history-more-btn")) closeChatMenu();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeChatMenu();
});

function startNewThread() {
  state.activeThreadId = null;
  $("output").replaceChildren();
  $("welcome-hero").hidden = false;
  $("thread-title").textContent = "Unified Search";
  $("query").value = "";
  updateStop();
  renderHistory();
  switchView("search");
  $("query").focus();
}

function openThread(id) {
  const t = state.threads.find((x) => x.id === id);
  if (!t) return;
  state.activeThreadId = t.id;
  $("welcome-hero").hidden = true;
  $("thread-title").textContent = t.title;
  $("output").replaceChildren(...t.turns.map(renderTurn));
  updateStop();
  renderHistory();
  scrollChatToBottom();
}

function scrollChatToBottom() {
  const scroller = $("chat-view");
  if (scroller) scroller.scrollTop = scroller.scrollHeight;
}

/** Redraw one turn in place, if its thread is on screen, keeping each panel's scroll position. */
function refreshTurn(turn) {
  const node = document.querySelector(`[data-turn="${turn.id}"]`);
  if (!node) return;
  const scrolls = [...node.querySelectorAll(".col-body")].map((b) => [b.parentElement.dataset.engine, b.scrollTop]);
  const fresh = renderTurn(turn);
  node.replaceWith(fresh);
  for (const [engine, top] of scrolls) {
    const body = fresh.querySelector(`.engine-col[data-engine="${engine}"] .col-body`);
    if (body) body.scrollTop = top;
  }
}

// ---------- composer ----------
function resizeQueryInput() {
  const el = $("query");
  if (!el) return;
  el.style.height = "auto";
  const maxH = 200;
  el.style.height = Math.min(el.scrollHeight, maxH) + "px";
  el.style.overflowY = el.scrollHeight > maxH ? "auto" : "hidden";
}

function setMode(mode) {
  chat.mode = mode === "single" ? "single" : "compare";
  renderSelection?.();
}

// ---------- running searches ----------
async function submit(e) {
  e.preventDefault();
  const query = $("query").value.trim();
  if (!query) return;
  const compare = chat.mode === "compare";
  const engines = compare ? usable().map((p) => p.id) : [state.selected].filter(Boolean);
  if (!engines.length) return showNotice(compare ? "No executable search engines available." : "Choose a search engine first.");
  showNotice("");

  let thread = state.threads.find((t) => t.id === state.activeThreadId);
  if (!thread) {
    thread = { id: newId(), title: query.slice(0, 48), turns: [] };
    state.threads.unshift(thread);
    state.activeThreadId = thread.id;
    $("output").replaceChildren();
  }
  const turn = {
    id: newId(), query, mode: compare ? "compare" : "single", engines, freshness: "auto",
    deep: false, queries: [], compareId: compare ? newId() : null, order: compare ? "consensus" : "engine",
    runs: Object.fromEntries(engines.map((id) => [id, { state: "pending", page: 0 }])),
  };
  thread.turns.push(turn);
  $("welcome-hero").hidden = true;
  $("thread-title").textContent = thread.title;
  $("output").append(renderTurn(turn));
  $("query").value = ""; // ready for the next search while this one runs
  resizeQueryInput();
  saveThreads();
  scrollChatToBottom();
  await runTurn(turn, engines);
}

async function runTurn(turn, engines) {
  const controller = new AbortController();
  if (!chat.running.has(turn.id)) chat.running.set(turn.id, new Set());
  chat.running.get(turn.id).add(controller);
  updateStop();
  if (turn.deep && !turn.queries.length) await addRelatedQueries(turn, controller.signal);
  // Each engine is its own request, so a slow engine never holds back a fast one.
  await Promise.all(engines.map((id) => runEngine(turn, id, controller.signal)));
  chat.running.get(turn.id)?.delete(controller);
  if (!chat.running.get(turn.id)?.size) chat.running.delete(turn.id);
  updateStop();
  saveThreads();
  loadProviders().catch(() => {}); // statuses change after real calls
}

async function addRelatedQueries(turn, signal) {
  try {
    const d = await api("/api/expand", { query: turn.query }, signal);
    turn.queries = d.queries;
  } catch (e) {
    if (e.name !== "AbortError") showNotice("Could not search for more results.");
  }
}

async function runEngine(turn, id, signal) {
  const run = turn.runs[id];
  try {
    run.data = await api("/api/search", {
      query: turn.query, provider: id, max_results: 20, freshness: turn.freshness,
      queries: turn.queries, compare_id: turn.compareId,
    }, signal);
    run.state = "done";
  } catch (e) {
    run.state = e.name === "AbortError" ? "cancelled" : "error";
    run.error = e.message;
  }
  run.page = 0;
  refreshTurn(turn);
  renderHistory();
}

function retryEngine(turn, id) {
  turn.runs[id] = { state: "pending", page: 0 };
  refreshTurn(turn);
  runTurn(turn, [id]);
}

async function findMore(turn, id) {
  turn.deep = true;
  turn.queries = [];
  turn.runs[id] = { state: "pending", page: 0 };
  refreshTurn(turn);
  await runTurn(turn, [id]);
}

function updateStop() {
  const thread = state.threads.find((t) => t.id === state.activeThreadId);
  $("cancel").hidden = !(thread && thread.turns.some((turn) => chat.running.has(turn.id)));
}

function stopActive() {
  const thread = state.threads.find((t) => t.id === state.activeThreadId);
  for (const turn of thread ? thread.turns : []) chat.running.get(turn.id)?.forEach((c) => c.abort());
}

function showNotice(text) {
  $("notice").textContent = text;
}

// ---------- ratings ----------
function loadRatings() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_RATINGS) || "{}");
  } catch {
    return {};
  }
}
const ratingKey = (turn, item) => turn.query.toLowerCase() + "\n" + item.canonical_url;

function rate(turn, item, value) {
  const all = loadRatings();
  const key = ratingKey(turn, item);
  if (all[key] === value) delete all[key];
  else all[key] = value;
  try {
    localStorage.setItem(STORAGE_RATINGS, JSON.stringify(all));
  } catch {
    // not saved; the button state simply will not change
  }
  refreshTurn(turn);
}

// ---------- results ----------
const publishedMs = (value) => {
  const t = Date.parse(value || "");
  return Number.isNaN(t) ? null : t;
};

function formatDate(value) {
  const t = publishedMs(value);
  return t == null ? value || "No date" : new Date(t).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

/** A short, readable preview: page markup such as tables, headings and link syntax is removed. */
function preview(text) {
  return String(text || "")
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/(\|\s*:?-{2,}:?\s*)+\|?/g, " ")
    .replace(/[|#*_`>]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function resultCard(turn, engine, item, rating) {
  const href = safeHref(item.url);
  const title = href ? h("a", { href, target: "_blank", rel: "noopener noreferrer", title: item.title }, preview(item.title) || item.url) : h("span", {}, item.title);
  const vote = (value, label) => {
    const b = h("button", { type: "button", class: "vote", "aria-pressed": String(rating === value) }, label);
    b.addEventListener("click", () => rate(turn, item, value));
    return b;
  };
  // The fullest text the engine returned: the preview is shortened, "Show more" shows it unchanged.
  const passages = (item.highlights || []).join("\n\n");
  const full = passages.length > (item.snippet || "").length ? passages : item.snippet || "";
  const card = h("article", { class: "result" },
    h("div", { class: "result-top" },
      h("span", { class: "rank" }, "#" + item.provider_rank),
      h("span", { class: "domain", title: item.url }, item.source_domain || item.display_url || ""),
      h("span", { class: "date" }, formatDate(item.published_at))),
    h("h3", {}, title));
  const actions = h("div", { class: "votes" }, vote(1, "Relevant"), vote(0, "Not relevant"));
  if (full) {
    const key = turn.id + "|" + engine + "|" + item.canonical_url;
    const text = h("p", { class: "snippet" });
    const paint = () => {
      const open = chat.expanded.has(key);
      text.textContent = open ? full : preview(full).slice(0, 400);
      text.classList.toggle("open", open);
      return open;
    };
    paint();
    card.append(text);
    if (preview(full).length > 160) {
      const more = h("button", { type: "button", class: "link-btn more-text" }, chat.expanded.has(key) ? "Show less" : "Show more");
      more.addEventListener("click", () => {
        chat.expanded.has(key) ? chat.expanded.delete(key) : chat.expanded.add(key);
        more.textContent = paint() ? "Show less" : "Show more";
      });
      actions.append(more);
    }
  }
  card.append(actions);
  return card;
}

/** Results to show, in order, after the recency choice. Nothing is discarded; hidden ones can be shown. */
function visibleResults(turn, run) {
  const all = run.data.results;
  const windowed = !!run.data.window;
  const older = windowed ? all.filter((r) => r.recency === "older") : [];
  const undated = windowed ? all.filter((r) => r.recency === "undated") : [];
  const noDates = windowed && undated.length === all.length; // nothing to filter on: show them, and say so
  let shown = windowed && !noDates ? all.filter((r) => r.recency === "recent" || (r.recency === "older" && run.showOlder) || (r.recency === "undated" && run.showUndated)) : all;
  if (turn.order === "newest") shown = [...shown].sort((a, b) => (publishedMs(b.published_at) ?? -Infinity) - (publishedMs(a.published_at) ?? -Infinity));
  return { shown, older, undated, noDates };
}

function toggleButton(turn, run, key, count, what) {
  if (!count) return null;
  const b = h("button", { type: "button", class: "link-btn" }, (run[key] ? "Hide " : "Show ") + count + " " + what);
  b.addEventListener("click", () => {
    run[key] = !run[key];
    run.page = 0;
    refreshTurn(turn);
  });
  return b;
}

function pager(turn, run, total) {
  const pages = Math.ceil(total / PAGE_SIZE);
  if (pages <= 1) return null;
  const step = (delta, label) => {
    const b = h("button", { type: "button", disabled: run.page + delta < 0 || run.page + delta >= pages }, label);
    b.addEventListener("click", () => {
      run.page += delta;
      const body = b.closest(".engine-col").querySelector(".col-body");
      body.scrollTop = 0;
      refreshTurn(turn);
      document.querySelector(`[data-turn="${turn.id}"] .engine-col`)?.scrollIntoView({ block: "nearest" });
    });
    return b;
  };
  return h("nav", { class: "pager", "aria-label": "Result pages" }, step(-1, "Previous"), h("span", {}, "Page " + (run.page + 1) + " of " + pages), step(1, "Next"));
}

function engineColumn(turn, id, ratings) {
  const run = turn.runs[id];
  const p = byId(id) || { id, name: id };
  const body = h("div", { class: "col-body" });
  const foot = h("div", { class: "col-foot" });
  const col = h("section", { class: "engine-col", "data-engine": id, "aria-label": p.name + " results" },
    h("header", { class: "col-head" }, logo(p), h("strong", {}, p.name)), body, foot);
  if (run.state === "pending") {
    body.append(h("div", { class: "loading-pulse" }, h("span", { class: "dot-pulse" }), "Searching…"));
    return col;
  }
  const retry = () => {
    const b = h("button", { type: "button", class: "retry-btn" }, "Retry");
    b.addEventListener("click", () => retryEngine(turn, id));
    return b;
  };
  const d = run.data;
  if (run.state !== "done" || d.status !== "success") {
    const limit = run.state === "error" && /limit|too many/i.test(run.error || "") ? run.error : null;
    const message = run.state === "cancelled" ? "Search stopped." : run.state !== "done" ? limit || friendly() : friendly(d.error_kind);
    body.append(h("div", { class: "error", role: "alert" }, message), retry());
    return col;
  }
  const { shown, older, undated, noDates } = visibleResults(turn, run);
  if (noDates && d.results.length) body.append(h("p", { class: "note" }, "Dates are not provided for these results."));
  if (!shown.length) body.append(h("div", { class: "empty" }, d.results.length ? "No recent results." : "No results found."));
  run.page = Math.min(run.page, Math.max(0, Math.ceil(shown.length / PAGE_SIZE) - 1));
  shown.slice(run.page * PAGE_SIZE, (run.page + 1) * PAGE_SIZE).forEach((item) => body.append(resultCard(turn, id, item, ratings[ratingKey(turn, item)])));
  if (d.window && !noDates) {
    body.append(h("p", { class: "note filters" }, toggleButton(turn, run, "showUndated", undated.length, "without a date"), " ", toggleButton(turn, run, "showOlder", older.length, "older")));
  }
  const nav = pager(turn, run, shown.length);
  if (nav) foot.append(nav);
  if (turn.mode === "single" && !turn.deep && d.results.length) {
    const more = h("button", { type: "button", class: "more-btn" }, "Find more results");
    more.addEventListener("click", () => findMore(turn, id));
    foot.append(more);
  }
  return col;
}

// ---------- scorecard ----------
function scoreRows(turn, ratings) {
  const done = turn.engines.filter((id) => turn.runs[id].state === "done" && turn.runs[id].data.status === "success");
  const urls = Object.fromEntries(done.map((id) => [id, new Set(turn.runs[id].data.results.map((r) => r.canonical_url))]));
  return turn.engines.map((id) => {
    const run = turn.runs[id];
    const row = { id, state: run.state === "done" ? run.data.status : run.state };
    if (!done.includes(id)) return row;
    const d = run.data;
    const dates = d.results.map((r) => publishedMs(r.published_at)).filter((t) => t != null);
    const rated = d.results.map((r) => ratings[ratingKey(turn, r)]).filter((v) => v != null);
    return Object.assign(row, {
      ms: d.metrics.total_ms, cost: d.cost.amount_usd, results: d.results.length,
      unique: [...urls[id]].filter((u) => done.every((o) => o === id || !urls[o].has(u))).length,
      recent: d.window && dates.length ? d.results.filter((r) => r.recency === "recent").length : null,
      newest: dates.length ? Math.max(...dates) : null,
      yours: rated.length ? rated.reduce((a, b) => a + b, 0) / rated.length : null, rated: rated.length,
    });
  });
}

const SCORE_COLUMNS = [
  { key: "ms", label: "Time", lower: true, fmt: (r) => r.ms + " ms" },
  { key: "cost", label: "Cost", lower: true, fmt: (r) => (r.cost === 0 ? "$0" : "$" + r.cost.toFixed(4)) },
  { key: "results", label: "Results", fmt: (r) => r.results },
  { key: "recent", label: "Recent", fmt: (r) => r.recent },
  { key: "newest", label: "Newest", fmt: (r) => formatDate(new Date(r.newest).toISOString()) },
  { key: "unique", label: "Only here", fmt: (r) => r.unique },
  { key: "yours", label: "Your ratings", fmt: (r) => Math.round(r.yours * 100) + "% of " + r.rated },
];

function engineJump(turn, id) {
  const b = h("button", { type: "button", class: "td-engine", title: "Filter to this engine" }, logo(id), h("span", {}, byId(id)?.name || id));
  b.addEventListener("click", () => {
    chat.filterByTurn.set(turn.id, id);
    chat.pageByTurn.set(turn.id, 0);
    refreshTurn(turn);
  });
  return b;
}

function scorecard(turn, ratings) {
  const rows = scoreRows(turn, ratings);
  const finished = turn.engines.filter((id) => turn.runs[id].state !== "pending").length;
  const best = {};
  for (const c of SCORE_COLUMNS) {
    const values = rows.map((r) => r[c.key]).filter((v) => v != null);
    if (values.length > 1 && new Set(values).size > 1) best[c.key] = c.lower ? Math.min(...values) : Math.max(...values);
  }
  const table = h("table", {},
    h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Engine"), ...SCORE_COLUMNS.map((c) => h("th", { scope: "col" }, c.label)))),
    h("tbody", {}, ...rows.map((r) => h("tr", { "data-engine": r.id },
      h("th", { scope: "row" }, engineJump(turn, r.id)),
      ...(r.ms == null
        ? [h("td", { colspan: SCORE_COLUMNS.length, class: "state" }, r.state === "pending" ? "Searching…" : r.state === "cancelled" ? "Stopped" : "Unavailable")]
        : SCORE_COLUMNS.map((c) => h("td", { class: best[c.key] != null && r[c.key] === best[c.key] ? "best" : null }, r[c.key] == null ? "–" : c.fmt(r))))))));
  return h("div", { class: "scorecard" },
    h("h4", {}, "Comparison · " + finished + " of " + turn.engines.length + " finished"),
    h("div", { class: "table-wrap" }, table),
    h("p", { class: "note" }, "Green marks the best value in each column. Rate results to measure relevance."));
}

// ---------- Option A: Unified Consensus Feed ----------
function buildConsensusItems(turn) {
  const byKey = new Map();
  for (const engineId of turn.engines) {
    const run = turn.runs[engineId];
    if (!run || run.state !== "done" || run.data?.status !== "success") continue;
    for (const r of run.data.results || []) {
      const key = String(r.canonical_url || r.url || "").toLowerCase();
      if (!key) continue;
      const rank = r.provider_rank || r.rank || 1;
      const ms = publishedMs(r.published_at) ?? -Infinity;
      const existing = byKey.get(key);
      if (!existing) {
        byKey.set(key, { key, item: r, sources: [{ engineId, rank }], avgRank: rank, newestMs: ms });
      } else {
        if (!existing.sources.some((s) => s.engineId === engineId)) {
          existing.sources.push({ engineId, rank });
        }
        const curText = ((existing.item.highlights || []).join("") || existing.item.snippet || "").length;
        const nextText = ((r.highlights || []).join("") || r.snippet || "").length;
        if (nextText > curText) {
          existing.item = Object.assign({}, r, { rank: existing.item.rank, provider_rank: existing.item.provider_rank });
        }
        if (ms > existing.newestMs) {
          existing.newestMs = ms;
          existing.item = Object.assign({}, existing.item, { published_at: r.published_at });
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

function unifiedPager(turn, total, currentPage, onPageChange) {
  const pages = Math.ceil(total / PAGE_SIZE);
  if (pages <= 1) return null;
  const step = (delta, label) => {
    const b = h("button", { type: "button", disabled: currentPage + delta < 0 || currentPage + delta >= pages }, label);
    b.addEventListener("click", () => onPageChange(currentPage + delta));
    return b;
  };
  return h("nav", { class: "pager", "aria-label": "Result pages" }, step(-1, "Previous"), h("span", {}, "Page " + (currentPage + 1) + " of " + pages), step(1, "Next"));
}

function consensusResultCard(turn, entry, rating, rankIndex) {
  const item = entry.item;
  const href = safeHref(item.url);
  const title = href
    ? h("a", { href, target: "_blank", rel: "noopener noreferrer", title: item.title }, preview(item.title) || item.url)
    : h("span", {}, item.title);
  const vote = (value, label) => {
    const b = h("button", { type: "button", class: "vote", "aria-pressed": String(rating === value) }, label);
    b.addEventListener("click", () => rate(turn, item, value));
    return b;
  };
  const passages = (item.highlights || []).join("\n\n");
  const full = passages.length > (item.snippet || "").length ? passages : item.snippet || "";
  const card = h("article", { class: "result consensus-card" },
    h("div", { class: "result-top" },
      h("span", { class: "rank" }, "#" + (rankIndex + 1)),
      h("span", { class: "domain", title: item.url }, item.source_domain || item.display_url || ""),
      h("span", { class: "date" }, formatDate(item.published_at))),
    h("h3", {}, title));

  const actions = h("div", { class: "votes" }, vote(1, "Relevant"), vote(0, "Not relevant"));
  if (full) {
    const key = turn.id + "|" + (entry.sources[0]?.engineId || "unified") + "|" + item.canonical_url;
    const text = h("p", { class: "snippet" });
    const paint = () => {
      const open = chat.expanded.has(key);
      text.textContent = open ? full : preview(full).slice(0, 400);
      text.classList.toggle("open", open);
      return open;
    };
    paint();
    card.append(text);
    if (preview(full).length > 160) {
      const more = h("button", { type: "button", class: "link-btn more-text" }, chat.expanded.has(key) ? "Show less" : "Show more");
      more.addEventListener("click", () => {
        chat.expanded.has(key) ? chat.expanded.delete(key) : chat.expanded.add(key);
        more.textContent = paint() ? "Show less" : "Show more";
      });
      actions.append(more);
    }
  }

  const sourcesBox = h("div", { class: "consensus-sources" });
  if (entry.sources.length > 1) {
    sourcesBox.append(h("span", { class: "consensus-badge" }, "Consensus · " + entry.sources.length + " engines"));
    for (const s of entry.sources) {
      const chip = h("button", { type: "button", class: "source-chip", title: "Filter to " + (byId(s.engineId)?.name || s.engineId) },
        logo(s.engineId, false, true), h("span", {}, (byId(s.engineId)?.name || s.engineId) + " #" + s.rank));
      chip.addEventListener("click", () => {
        chat.filterByTurn.set(turn.id, s.engineId);
        chat.pageByTurn.set(turn.id, 0);
        refreshTurn(turn);
      });
      sourcesBox.append(chip);
    }
  } else if (entry.sources.length === 1) {
    const s = entry.sources[0];
    const uniq = h("button", { type: "button", class: "unique-badge", title: "Filter to " + (byId(s.engineId)?.name || s.engineId) },
      logo(s.engineId, false, true), h("span", {}, "Unique to " + (byId(s.engineId)?.name || s.engineId) + " · #" + s.rank));
    uniq.addEventListener("click", () => {
      chat.filterByTurn.set(turn.id, s.engineId);
      chat.pageByTurn.set(turn.id, 0);
      refreshTurn(turn);
    });
    sourcesBox.append(uniq);
  }

  card.append(h("div", { class: "consensus-footer" }, actions, sourcesBox));
  return card;
}

// ---------- a turn ----------
function renderTurn(turn) {
  const ratings = loadRatings();
  const isCompare = turn.mode === "compare" && turn.engines.length > 1;
  const names = turn.engines.map((id) => byId(id)?.name || id);
  const consensusItems = buildConsensusItems(turn);
  const activeFilter = isCompare ? (chat.filterByTurn.get(turn.id) || "all") : turn.engines[0];
  const scoreOpen = chat.scorecardOpen.has(turn.id);
  const pendingEngines = turn.engines.filter((id) => turn.runs[id]?.state === "pending");
  const failedEngines = turn.engines.filter((id) => {
    const r = turn.runs[id];
    return r && r.state !== "pending" && (r.state !== "done" || r.data?.status !== "success");
  });

  const order = h("select", { class: "order", "aria-label": "Result order" },
    h("option", { value: "consensus" }, isCompare ? "Consensus / Rank" : "Engine ranking"),
    h("option", { value: "newest" }, "Newest first"));
  order.value = turn.order === "newest" ? "newest" : "consensus";
  order.addEventListener("change", () => {
    turn.order = order.value;
    chat.pageByTurn.set(turn.id, 0);
    for (const run of Object.values(turn.runs)) run.page = 0;
    refreshTurn(turn);
  });

  const answer = h("div", { class: "assistant-msg unified-msg" });
  const windowed = Object.values(turn.runs).find((r) => r.data?.window)?.data.window;
  const infoParts = [windowed ? "Showing results from the " + WINDOW_LABEL[windowed] + "." : "", turn.queries.length ? "Also searched: " + turn.queries.join(" · ") : ""].filter(Boolean);

  if (isCompare) {
    const scrollPills = h("div", { class: "engine-pills-scroll" });
    const allPill = h("button", { type: "button", class: "engine-filter-pill" + (activeFilter === "all" ? " active" : "") },
      h("span", {}, "All"), h("span", { class: "pill-stat" }, consensusItems.length + " unique"));
    allPill.addEventListener("click", () => {
      chat.filterByTurn.set(turn.id, "all");
      chat.pageByTurn.set(turn.id, 0);
      refreshTurn(turn);
    });
    scrollPills.append(allPill);

    for (const id of turn.engines) {
      const p = byId(id) || { id, name: id };
      const run = turn.runs[id];
      const count = run?.state === "done" && run.data?.status === "success" ? run.data.results.length : null;
      const isPending = run?.state === "pending";
      const isErr = run && !isPending && count === null;
      const pill = h("button", {
        type: "button",
        class: "engine-filter-pill" + (activeFilter === id ? " active" : "") + (isErr ? " is-error" : ""),
      },
        logo(id, false, true),
        h("span", {}, p.name),
        h("span", { class: "pill-stat" }, isPending ? "…" : isErr ? "err" : String(count ?? 0)));
      pill.addEventListener("click", () => {
        chat.filterByTurn.set(turn.id, activeFilter === id ? "all" : id);
        chat.pageByTurn.set(turn.id, 0);
        refreshTurn(turn);
      });
      scrollPills.append(pill);
    }

    const scoreBtn = h("button", { type: "button", class: "scorecard-toggle-btn", "aria-expanded": String(scoreOpen) },
      "Scorecard " + (scoreOpen ? "▴" : "▾"));
    scoreBtn.addEventListener("click", () => {
      chat.scorecardOpen.has(turn.id) ? chat.scorecardOpen.delete(turn.id) : chat.scorecardOpen.add(turn.id);
      refreshTurn(turn);
    });

    answer.append(h("div", { class: "engine-pill-bar" },
      scrollPills,
      h("div", { class: "turn-actions-right" }, scoreBtn, order)));
    if (scoreOpen) answer.append(scorecard(turn, ratings));
  } else {
    const singleId = turn.engines[0];
    const p = byId(singleId) || { id: singleId, name: singleId };
    answer.append(h("div", { class: "engine-pill-bar" },
      h("div", { class: "engine-pills-scroll" }, logo(singleId), h("strong", {}, p.name)),
      h("div", { class: "turn-actions-right" }, order)));
  }

  if (infoParts.length || pendingEngines.length) {
    const row = h("div", { class: "turn-status-row" });
    if (infoParts.length) row.append(h("p", { class: "note turn-info" }, infoParts.join(" ")));
    if (pendingEngines.length) {
      row.append(h("div", { class: "loading-pulse" }, h("span", { class: "dot-pulse" }),
        pendingEngines.length + (pendingEngines.length === 1 ? " engine" : " engines") + " searching…"));
    }
    answer.append(row);
  }

  const feed = h("div", { class: "unified-feed" });
  if (isCompare && activeFilter === "all") {
    const total = consensusItems.length;
    const maxPage = Math.max(0, Math.ceil(total / PAGE_SIZE) - 1);
    const page = Math.min(chat.pageByTurn.get(turn.id) || 0, maxPage);
    if (!total && !pendingEngines.length) {
      feed.append(h("div", { class: "empty" }, "No results returned from the engines for this query."));
    } else {
      const slice = consensusItems.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
      slice.forEach((entry, idx) => feed.append(consensusResultCard(turn, entry, ratings[ratingKey(turn, entry.item)], page * PAGE_SIZE + idx)));
      const nav = unifiedPager(turn, total, page, (nextPage) => {
        chat.pageByTurn.set(turn.id, nextPage);
        refreshTurn(turn);
      });
      if (nav) feed.append(nav);
    }
  } else {
    const engId = activeFilter;
    const run = turn.runs[engId];
    if (!run || run.state === "pending") {
      feed.append(h("div", { class: "loading-pulse" }, h("span", { class: "dot-pulse" }), "Searching " + (byId(engId)?.name || engId) + "…"));
    } else if (run.state !== "done" || run.data?.status !== "success") {
      const limit = run.state === "error" && /limit|too many/i.test(run.error || "") ? run.error : null;
      const message = run.state === "cancelled" ? "Search stopped." : run.state !== "done" ? limit || friendly() : friendly(run.data?.error_kind);
      const retry = h("button", { type: "button", class: "retry-btn" }, "Retry");
      retry.addEventListener("click", () => retryEngine(turn, engId));
      feed.append(h("div", { class: "error", role: "alert" }, message), retry);
    } else {
      const d = run.data;
      const { shown, older, undated, noDates } = visibleResults(turn, run);
      if (noDates && d.results.length) feed.append(h("p", { class: "note" }, "Dates are not provided for these results."));
      if (!shown.length) feed.append(h("div", { class: "empty" }, d.results.length ? "No recent results." : "No results found."));
      run.page = Math.min(run.page || 0, Math.max(0, Math.ceil(shown.length / PAGE_SIZE) - 1));
      shown.slice(run.page * PAGE_SIZE, (run.page + 1) * PAGE_SIZE).forEach((item) => {
        feed.append(resultCard(turn, engId, item, ratings[ratingKey(turn, item)]));
      });
      if (d.window && !noDates) {
        feed.append(h("p", { class: "note filters" }, toggleButton(turn, run, "showUndated", undated.length, "without a date"), " ", toggleButton(turn, run, "showOlder", older.length, "older")));
      }
      const nav = unifiedPager(turn, shown.length, run.page, (nextPage) => {
        run.page = nextPage;
        refreshTurn(turn);
      });
      if (nav) feed.append(nav);
      if (!isCompare && !turn.deep && d.results.length) {
        const more = h("button", { type: "button", class: "more-btn" }, "Find more results");
        more.addEventListener("click", () => findMore(turn, engId));
        feed.append(more);
      }
    }
  }
  answer.append(feed);

  if (isCompare && failedEngines.length && activeFilter === "all") {
    const failBar = h("div", { class: "failed-engines-bar" }, h("span", {}, "Unavailable:"));
    for (const fid of failedEngines) {
      const chip = h("button", { type: "button", class: "retry-chip" },
        logo(fid, false, true), h("span", {}, (byId(fid)?.name || fid) + " · Retry"));
      chip.addEventListener("click", () => retryEngine(turn, fid));
      failBar.append(chip);
    }
    answer.append(failBar);
  }

  const userTags = isCompare
    ? [h("span", { class: "user-msg-tag" }, "All " + turn.engines.length + " Engines · Consensus")]
    : names.map((n) => h("span", { class: "user-msg-tag" }, n));

  return h("div", { class: "chat-turn " + turn.mode, "data-turn": turn.id },
    h("div", { class: "user-msg" }, h("div", { class: "user-msg-text" }, turn.query),
      h("div", { class: "user-msg-meta" }, ...userTags)),
    answer);
}
