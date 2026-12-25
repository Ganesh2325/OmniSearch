"use strict";
// Chats: single and compare searches that run in parallel, paging, recency, ratings and the scorecard.
// Loaded before app.js; it only declares things, and uses app.js helpers (h, $, state, api) when called.
// Provider and model text is untrusted and is only ever inserted as text nodes.

const PAGE_SIZE = 10;
const STORAGE_RATINGS = "omnisearch_ratings_v1";
const WINDOW_LABEL = { day: "past 24 hours", week: "past week", month: "past month", year: "past year" };
const chat = { mode: "single", picks: null, running: new Map(), llm: { available: false, detail: "" } };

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
  const slim = (key, value) => (key === "metadata" ? undefined : key === "highlights" && value ? value.slice(0, 2).map((x) => x.slice(0, 400)) : key === "raw_output" && value ? value.slice(0, 2000) : value);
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

/** Redraw one turn in place, if its thread is on screen. */
function refreshTurn(turn) {
  const node = document.querySelector(`[data-turn="${turn.id}"]`);
  if (!node) return;
  const grid = node.querySelector(".columns");
  const left = grid ? grid.scrollLeft : 0;
  const fresh = renderTurn(turn);
  node.replaceWith(fresh);
  const nextGrid = fresh.querySelector(".columns");
  if (nextGrid) nextGrid.scrollLeft = left;
}

// ---------- composer ----------
const usable = () => state.providers.filter((p) => p.executable);

function renderEnginePicks() {
  if (chat.picks === null && state.providers.length) chat.picks = new Set(usable().map((p) => p.id));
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
  if (mode === "compare") $("privacy").textContent = "Your query is sent to every engine you tick. No API keys are needed.";
  else renderPrivacy(byId(state.selected));
}

async function loadLlmStatus() {
  try {
    chat.llm = await api("/api/llm");
  } catch {
    chat.llm = { available: false, detail: "Could not check DeepSeek." };
  }
  $("llm-status").textContent = chat.llm.available
    ? "DeepSeek is running locally (" + chat.llm.model + ")."
    : "Deep search uses simple related queries. " + chat.llm.detail;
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
    id: newId(), query, mode: compare ? "compare" : "single", engines, freshness: $("freshness").value,
    deep: $("deep").checked, queries: [], querySource: "", compareId: compare ? newId() : null, order: "engine",
    judged: {}, judgeNote: "", runs: Object.fromEntries(engines.map((id) => [id, { state: "pending", page: 0 }])),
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
    turn.querySource = d.source;
  } catch (e) {
    if (e.name !== "AbortError") turn.querySource = "could not create related queries: " + e.message;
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
function costText(c) {
  if (c.basis === "not_billed") return "not billed";
  if (c.amount_usd == null) return "cost unpriced";
  if (c.amount_usd === 0) return "free tier";
  const kind = c.basis === "provider_reported" ? "provider-reported" : "list-price estimate";
  return "$" + c.amount_usd.toFixed(c.amount_usd < 0.01 ? 4 : 3) + " (" + kind + ")";
}

const publishedMs = (value) => {
  const t = Date.parse(value || "");
  return Number.isNaN(t) ? null : t;
};

function resultCard(turn, item, rating) {
  const href = safeHref(item.url);
  const title = href ? h("a", { href, target: "_blank", rel: "noopener noreferrer" }, item.title) : h("span", {}, item.title);
  const vote = (value, label) => {
    const b = h("button", { type: "button", class: "vote", "aria-pressed": String(rating === value) }, label);
    b.addEventListener("click", () => rate(turn, item, value));
    return b;
  };
  const grade = turn.judged[item.canonical_url];
  return h("article", { class: "result" },
    h("div", { class: "dom" }, h("span", { class: "rank" }, "#" + item.provider_rank), h("span", {}, item.source_domain || item.display_url || ""),
      item.published_at ? h("span", {}, "· " + item.published_at) : h("span", {}, "· no date"),
      grade != null ? h("span", { class: "ai-grade" }, "AI-judged " + grade + "/3") : null),
    h("h3", {}, title),
    item.snippet ? h("p", {}, item.snippet) : null,
    ...(item.highlights || []).filter((x) => x !== item.snippet).slice(0, 2).map((x) => h("div", { class: "hl" }, x)),
    h("div", { class: "dom" }, item.display_url || item.url),
    h("div", { class: "votes" }, vote(1, "Relevant"), vote(0, "Not relevant")));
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
      refreshTurn(turn);
      document.querySelector(`[data-turn="${turn.id}"]`)?.scrollIntoView({ block: "start" });
    });
    return b;
  };
  return h("nav", { class: "pager", "aria-label": "Result pages" }, step(-1, "Previous"), h("span", {}, "Page " + (run.page + 1) + " of " + pages), step(1, "Next"));
}

function engineColumn(turn, id, ratings) {
  const run = turn.runs[id];
  const p = byId(id) || { id, name: id };
  const head = h("div", { class: "meta" }, h("strong", {}, logo(p), p.name));
  const col = h("section", { class: "engine-col", "data-engine": id }, head);
  if (run.state === "pending") {
    col.append(h("div", { class: "loading-pulse" }, h("span", { class: "dot-pulse" }), "Searching…"));
    return col;
  }
  const retry = () => {
    const b = h("button", { type: "button", class: "retry-btn" }, "Retry");
    b.addEventListener("click", () => retryEngine(turn, id));
    return b;
  };
  if (run.state !== "done") {
    col.append(h("div", { class: "error", role: "alert" }, run.state === "cancelled" ? "Search stopped." : run.error), retry());
    return col;
  }
  const d = run.data;
  head.append(
    h("span", { class: "meta-pill" }, d.status),
    h("span", { class: "meta-pill" }, d.metrics.total_ms + " ms"),
    h("span", { class: "meta-pill" }, d.results.length + " results"),
    h("span", { class: "meta-pill" }, costText(d.cost)));
  if (d.metrics.calls > 1) head.append(h("span", { class: "meta-pill" }, d.metrics.calls + " searches"));
  if (d.provider_data?.mcp_tool) head.append(h("span", { class: "meta-pill" }, "via MCP · " + d.provider_data.mcp_tool));
  if (d.status !== "success") {
    col.append(h("div", { class: "error", role: "alert" }, d.error_message), retry());
    if (d.provider_data?.raw_output) col.append(h("details", { class: "raw" }, h("summary", {}, "Show the server's raw output"), h("pre", {}, d.provider_data.raw_output)));
    return col;
  }
  for (const f of d.failed_queries || []) col.append(h("p", { class: "note" }, "A related search failed: " + f.message));
  const { shown, older, undated, noDates } = visibleResults(turn, run);
  if (noDates && d.results.length) {
    col.append(h("p", { class: "note warn" }, "This engine gave no publish dates, so these results could not be checked for the " + WINDOW_LABEL[d.window] + "."));
  } else if (d.window) {
    col.append(h("p", { class: "note" }, "Showing results dated in the " + WINDOW_LABEL[d.window] + (d.window_detected ? " (detected from your wording)" : "") + ". ",
      toggleButton(turn, run, "showUndated", undated.length, "without a date"), " ", toggleButton(turn, run, "showOlder", older.length, "older")));
  }
  if (!shown.length) col.append(h("div", { class: "empty" }, d.results.length ? "No results with a recent date." : "No results returned."));
  run.page = Math.min(run.page, Math.max(0, Math.ceil(shown.length / PAGE_SIZE) - 1));
  shown.slice(run.page * PAGE_SIZE, (run.page + 1) * PAGE_SIZE).forEach((item) => col.append(resultCard(turn, item, ratings[ratingKey(turn, item)])));
  const nav = pager(turn, run, shown.length);
  if (nav) col.append(nav);
  if (turn.mode === "single" && !turn.deep && d.results.length) {
    const more = h("button", { type: "button", class: "more-btn" }, "Find more results (runs related searches)");
    more.addEventListener("click", () => findMore(turn, id));
    col.append(more);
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
    const graded = d.results.slice(0, 10).map((r) => turn.judged[r.canonical_url]).filter((g) => g != null);
    return Object.assign(row, {
      ms: d.metrics.total_ms, cost: d.cost.amount_usd, results: d.results.length,
      unique: [...urls[id]].filter((u) => done.every((o) => o === id || !urls[o].has(u))).length,
      recent: d.window && dates.length ? d.results.filter((r) => r.recency === "recent").length : null,
      newest: dates.length ? Math.max(...dates) : null,
      yours: rated.length ? rated.reduce((a, b) => a + b, 0) / rated.length : null, rated: rated.length,
      ai: graded.length ? graded.reduce((a, b) => a + b, 0) / graded.length : null,
    });
  });
}

const SCORE_COLUMNS = [
  { key: "ms", label: "Time", lower: true, fmt: (r) => r.ms + " ms" },
  { key: "cost", label: "Cost", lower: true, fmt: (r) => (r.cost == null ? "unpriced" : r.cost === 0 ? "free tier" : "$" + r.cost.toFixed(4)) },
  { key: "results", label: "Results", fmt: (r) => r.results },
  { key: "recent", label: "Dated recent", fmt: (r) => r.recent },
  { key: "newest", label: "Newest date", fmt: (r) => new Date(r.newest).toISOString().slice(0, 10) },
  { key: "unique", label: "Only here", fmt: (r) => r.unique },
  { key: "yours", label: "Relevant (your ratings)", fmt: (r) => Math.round(r.yours * 100) + "% of " + r.rated },
  { key: "ai", label: "AI-judged (top 10, of 3)", fmt: (r) => r.ai.toFixed(1) },
];

function scorecard(turn, ratings) {
  const rows = scoreRows(turn, ratings);
  const finished = turn.engines.filter((id) => turn.runs[id].state !== "pending").length;
  const best = {};
  for (const c of SCORE_COLUMNS) {
    const values = rows.map((r) => r[c.key]).filter((v) => v != null);
    if (values.length > 1 && new Set(values).size > 1) best[c.key] = c.lower ? Math.min(...values) : Math.max(...values);
  }
  const table = h("table", {},
    h("thead", {}, h("tr", {}, h("th", {}, "Engine"), ...SCORE_COLUMNS.map((c) => h("th", {}, c.label)))),
    h("tbody", {}, ...rows.map((r) => h("tr", { "data-engine": r.id },
      h("td", {}, h("div", { class: "td-engine" }, logo(r.id), byId(r.id)?.name || r.id)),
      ...(r.ms == null
        ? [h("td", { colspan: SCORE_COLUMNS.length }, r.state === "pending" ? "searching…" : r.state)]
        : SCORE_COLUMNS.map((c) => h("td", { class: best[c.key] != null && r[c.key] === best[c.key] ? "best" : null }, r[c.key] == null ? "–" : c.fmt(r))))))));
  const judge = h("button", { type: "button", class: "judge-btn", disabled: !chat.llm.available || finished < turn.engines.length }, "Judge relevance with DeepSeek");
  judge.addEventListener("click", () => judgeTurn(turn, judge));
  return h("div", { class: "scorecard" },
    h("h4", {}, "Comparison (" + finished + " of " + turn.engines.length + " engines finished)"),
    h("div", { class: "table-wrap" }, table),
    h("p", { class: "note" }, "Highlighted cells are the best value in that column only; speed or volume does not mean accuracy. Rate results below to measure relevance yourself."),
    judge, chat.llm.available ? null : h("span", { class: "note" }, " Needs DeepSeek running locally."),
    turn.judgeNote ? h("p", { class: "note" }, turn.judgeNote) : null);
}

async function judgeTurn(turn, button) {
  const unique = new Map();
  for (let i = 0; i < 10; i++) {
    for (const id of turn.engines) {
      const item = turn.runs[id].data?.results[i];
      if (item && unique.size < 30 && !unique.has(item.canonical_url)) unique.set(item.canonical_url, item);
    }
  }
  if (!unique.size) return;
  button.disabled = true;
  button.textContent = "DeepSeek is judging…";
  try {
    const d = await api("/api/judge", { query: turn.query, items: [...unique.values()].map((r) => ({ title: r.title, snippet: r.snippet })) });
    [...unique.keys()].forEach((url, i) => {
      if (d.grades[i] != null) turn.judged[url] = d.grades[i];
    });
    turn.judgeNote = d.note;
  } catch (e) {
    turn.judgeNote = e.message;
  }
  saveThreads();
  refreshTurn(turn);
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
  if (turn.queries.length) answer.append(h("p", { class: "note" }, "Also searched (" + turn.querySource + "): " + turn.queries.join(" · ")));
  answer.append(h("div", { class: "turn-tools" }, order));
  if (turn.mode === "compare") answer.append(scorecard(turn, ratings));
  answer.append(h("div", { class: turn.mode === "compare" ? "columns" : "single" }, ...turn.engines.map((id) => engineColumn(turn, id, ratings))));
  return h("div", { class: "chat-turn " + turn.mode, "data-turn": turn.id },
    h("div", { class: "user-msg" }, h("div", { class: "user-msg-text" }, turn.query),
      h("div", { class: "user-msg-meta" }, ...names.map((n) => h("span", { class: "user-msg-tag" }, n)))),
    answer);
}
