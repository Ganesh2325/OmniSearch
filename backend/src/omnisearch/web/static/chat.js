"use strict";
// Chats: single and compare searches that run in parallel, paging, recency, ratings and the scorecard.
// Loaded before app.js; it only declares things, and uses app.js helpers (h, $, state, api) when called.
// Provider text is untrusted and is only ever inserted as text nodes.

const PAGE_SIZE = 10;
const STORAGE_RATINGS = "omnisearch_ratings_v1";
const WINDOW_LABEL = { day: "past 24 hours", week: "past week", month: "past month", year: "past year" };
const chat = { mode: "single", picks: new Set(), known: new Set(), running: new Map(), expanded: new Set() };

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

function renderHistory() {
  const list = $("history-list");
  list.replaceChildren();
  if (!state.threads.length) {
    list.append(h("li", { class: "history-empty" }, "Your searches will appear here."));
    return;
  }
  for (const t of state.threads) {
    const btn = h("button", { type: "button", class: "history-item" + (t.id === state.activeThreadId ? " active" : ""), title: t.title },
      threadBusy(t) ? h("span", { class: "dot-pulse", title: "Still searching" }) : null, t.title);
    btn.addEventListener("click", () => {
      openThread(t.id);
      switchView("search");
    });
    list.append(h("li", {}, btn));
  }
}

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
const usable = () => state.providers.filter((p) => p.executable);

function renderEnginePicks() {
  // an engine that becomes usable (for example after connecting) starts ticked
  for (const p of usable()) {
    if (!chat.known.has(p.id)) {
      chat.known.add(p.id);
      chat.picks.add(p.id);
    }
  }
  $("engine-picks").replaceChildren(...usable().map((p) => {
    const box = h("input", { type: "checkbox", value: p.id, checked: chat.picks.has(p.id) });
    box.addEventListener("change", () => (box.checked ? chat.picks.add(p.id) : chat.picks.delete(p.id)));
    return h("label", { class: "pick" }, box, logo(p), p.name);
  }));
}

function setMode(mode) {
  chat.mode = mode;
  document.querySelectorAll(".mode-btn").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === mode)));
  $("selector-wrap").hidden = mode !== "single";
  $("engine-picks").hidden = mode !== "compare";
  $("go").textContent = mode === "compare" ? "Compare" : "Search";
  if (mode === "compare") $("privacy").textContent = "Your search is sent to external search services.";
  else renderPrivacy(byId(state.selected));
}

// ---------- running searches ----------
async function submit(e) {
  e.preventDefault();
  const query = $("query").value.trim();
  if (!query) return;
  const compare = chat.mode === "compare";
  const engines = compare ? usable().filter((p) => chat.picks.has(p.id)).map((p) => p.id) : [state.selected].filter(Boolean);
  if (compare && engines.length < 2) return showNotice("Tick at least two engines to compare.");
  if (!engines.length) return showNotice("Choose a search engine first.");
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
    deep: false, queries: [], compareId: compare ? newId() : null, order: "engine",
    runs: Object.fromEntries(engines.map((id) => [id, { state: "pending", page: 0 }])),
  };
  thread.turns.push(turn);
  $("welcome-hero").hidden = true;
  $("thread-title").textContent = thread.title;
  $("output").append(renderTurn(turn));
  $("query").value = ""; // ready for the next search while this one runs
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
    const message = run.state === "cancelled" ? "Search stopped." : run.state !== "done" ? friendly() : friendly(d.error_kind);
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
  const b = h("button", { type: "button", class: "td-engine", title: "Go to these results" }, logo(id), h("span", {}, byId(id)?.name || id));
  b.addEventListener("click", () => document.querySelector(`[data-turn="${turn.id}"] .engine-col[data-engine="${id}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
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

// ---------- a turn ----------
function renderTurn(turn) {
  const ratings = loadRatings();
  const names = turn.engines.map((id) => byId(id)?.name || id);
  const order = h("select", { class: "order", "aria-label": "Result order" },
    h("option", { value: "engine" }, "Engine ranking"), h("option", { value: "newest" }, "Newest first"));
  order.value = turn.order;
  order.addEventListener("change", () => {
    turn.order = order.value;
    for (const run of Object.values(turn.runs)) run.page = 0;
    refreshTurn(turn);
  });
  const answer = h("div", { class: "assistant-msg" });
  const windowed = Object.values(turn.runs).find((r) => r.data?.window)?.data.window;
  const info = [windowed ? "Showing results from the " + WINDOW_LABEL[windowed] + "." : "", turn.queries.length ? "Also searched: " + turn.queries.join(" · ") : ""].filter(Boolean);
  answer.append(h("div", { class: "turn-tools" }, h("p", { class: "note turn-info" }, info.join(" ")), order));
  if (turn.mode === "compare") answer.append(scorecard(turn, ratings));
  answer.append(h("div", { class: turn.mode === "compare" ? "columns" : "single" }, ...turn.engines.map((id) => engineColumn(turn, id, ratings))));
  return h("div", { class: "chat-turn " + turn.mode, "data-turn": turn.id },
    h("div", { class: "user-msg" }, h("div", { class: "user-msg-text" }, turn.query),
      h("div", { class: "user-msg-meta" }, ...names.map((n) => h("span", { class: "user-msg-tag" }, n)))),
    answer);
}
