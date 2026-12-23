"use strict";
// Provider data is untrusted. Everything is inserted as text nodes via h(); markup is never parsed.

const STATUS_LABEL = {
  available: "Available",
  api_key_required: "API key required",
  integration_restricted: "Integration restricted",
  limited_capability: "Limited capability",
  partner_integration_required: "Partner integration required",
  coming_soon: "Coming soon",
  temporarily_unavailable: "Temporarily unavailable",
};

const CAP_LABEL = {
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

const SVG_NS = "http://www.w3.org/2000/svg";
const STORAGE_THREADS = "omnisearch_threads_v2";
const STORAGE_THEME = "omnisearch_theme_v1";

// Category benchmark profiles for Analytics & Graphs (demonstration / estimated profiles until live benchmark datasets are run)
const CATEGORY_META = {
  general_discovery: {
    label: "General Discovery",
    rows: [
      { id: "brave", benchmark: 89, relevance: 88, freshness: 90, latency: 410, coverage: 82, cost1k: 5.0, note: "Independent full-web index with strong broad coverage and predictable pricing." },
      { id: "tavily", benchmark: 84, relevance: 86, freshness: 88, latency: 520, coverage: 74, cost1k: 8.0, note: "Strong AI-ready snippets and curated web extraction." },
      { id: "exa", benchmark: 80, relevance: 83, freshness: 78, latency: 610, coverage: 71, cost1k: 7.0, note: "Neural/semantic retrieval excels on conceptual queries, narrower on navigational hits." },
      { id: "parallel", benchmark: 74, relevance: 76, freshness: 75, latency: 480, coverage: 66, cost1k: 5.0, note: "Fast structured excerpts; smaller overall web footprint." },
    ],
  },
  research: {
    label: "Research",
    rows: [
      { id: "exa", benchmark: 94, relevance: 95, freshness: 84, latency: 590, coverage: 89, cost1k: 7.0, note: "Best semantic similarity & deep technical/research document discovery." },
      { id: "tavily", benchmark: 87, relevance: 88, freshness: 87, latency: 530, coverage: 80, cost1k: 8.0, note: "Good multi-source synthesis and clean content extraction." },
      { id: "parallel", benchmark: 81, relevance: 82, freshness: 79, latency: 470, coverage: 73, cost1k: 5.0, note: "Good cost-effective excerpts for structured research." },
      { id: "brave", benchmark: 75, relevance: 77, freshness: 83, latency: 420, coverage: 70, cost1k: 5.0, note: "Keyword-oriented; less tailored to semantic deep-research queries." },
    ],
  },
  technology: {
    label: "Technology",
    rows: [
      { id: "exa", benchmark: 92, relevance: 93, freshness: 86, latency: 580, coverage: 87, cost1k: 7.0, note: "Best for engineering blogs, GitHub repos, docs, and technical specs." },
      { id: "brave", benchmark: 86, relevance: 85, freshness: 91, latency: 405, coverage: 81, cost1k: 5.0, note: "Fast, fresh developer docs & release notes coverage." },
      { id: "tavily", benchmark: 83, relevance: 84, freshness: 87, latency: 540, coverage: 76, cost1k: 8.0, note: "Clean technical passages, slightly higher per-credit cost." },
      { id: "parallel", benchmark: 76, relevance: 78, freshness: 77, latency: 490, coverage: 68, cost1k: 5.0, note: "Decent baseline excerpts, fewer niche developer sources." },
    ],
  },
  news: {
    label: "News",
    rows: [
      { id: "tavily", benchmark: 93, relevance: 91, freshness: 96, latency: 510, coverage: 85, cost1k: 8.0, note: "Best real-time news topic filtering and rapid breaking-news indexing." },
      { id: "brave", benchmark: 88, relevance: 86, freshness: 93, latency: 395, coverage: 84, cost1k: 5.0, note: "Lowest latency with strong freshness filters and broad publisher coverage." },
      { id: "exa", benchmark: 79, relevance: 80, freshness: 82, latency: 620, coverage: 72, cost1k: 7.0, note: "Supports news category, slower on breaking-minute updates." },
      { id: "parallel", benchmark: 71, relevance: 73, freshness: 74, latency: 485, coverage: 62, cost1k: 5.0, note: "Least suited for breaking news; lacks dedicated freshness filter." },
    ],
  },
  academic_content: {
    label: "Academic Content",
    rows: [
      { id: "exa", benchmark: 96, relevance: 96, freshness: 85, latency: 600, coverage: 92, cost1k: 7.0, note: "Best-in-class for arXiv, papers, citations, and conceptual academic search." },
      { id: "parallel", benchmark: 82, relevance: 83, freshness: 76, latency: 495, coverage: 77, cost1k: 5.0, note: "Good multi-excerpt retrieval for literature review at lower cost." },
      { id: "tavily", benchmark: 79, relevance: 81, freshness: 82, latency: 545, coverage: 72, cost1k: 8.0, note: "Helpful summaries, less specialized in scholarly repositories." },
      { id: "brave", benchmark: 70, relevance: 72, freshness: 78, latency: 415, coverage: 65, cost1k: 5.0, note: "General web ranking surfaces fewer deep academic papers." },
    ],
  },
};

const METRIC_INFO = {
  benchmark: { label: "Benchmark Score", unit: "/ 100", max: 100, lowerBetter: false },
  relevance: { label: "Relevance", unit: "%", max: 100, lowerBetter: false },
  freshness: { label: "Freshness", unit: "%", max: 100, lowerBetter: false },
  latency: { label: "Latency (lower is faster)", unit: " ms", max: 800, lowerBetter: true },
  coverage: { label: "Unique Source Coverage", unit: "%", max: 100, lowerBetter: false },
  cost: { label: "List Cost per 1,000 Requests", unit: " USD", max: 10, lowerBetter: true },
};

const state = {
  providers: [],
  demo: false,
  selected: null,
  controller: null,
  threads: [],
  activeThreadId: null,
  activeView: "search",
  analyticsCat: "general_discovery",
  analyticsMetric: "benchmark",
};

const $ = (id) => document.getElementById(id);

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid != null) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

function svgEl(tag, attrs, ...kids) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v != null) el.setAttribute(k, String(v));
  }
  for (const kid of kids.flat()) {
    if (kid != null) el.append(kid);
  }
  return el;
}

function brandSvg() {
  return svgEl(
    "svg",
    { viewBox: "0 0 32 32", fill: "none" },
    svgEl(
      "defs",
      {},
      svgEl(
        "linearGradient",
        { id: "omniGrad", x1: "0", y1: "0", x2: "32", y2: "32", gradientUnits: "userSpaceOnUse" },
        svgEl("stop", { offset: "0%", "stop-color": "#60a5fa" }),
        svgEl("stop", { offset: "100%", "stop-color": "#818cf8" })
      )
    ),
    svgEl("rect", { x: "2", y: "2", width: "28", height: "28", rx: "8", fill: "url(#omniGrad)", "fill-opacity": "0.18", stroke: "url(#omniGrad)", "stroke-width": "1.6" }),
    svgEl("circle", { cx: "14.5", cy: "14.5", r: "5.5", stroke: "url(#omniGrad)", "stroke-width": "2.2" }),
    svgEl("path", { d: "M18.8 18.8L23 23", stroke: "url(#omniGrad)", "stroke-width": "2.4", "stroke-linecap": "round" }),
    svgEl("circle", { cx: "14.5", cy: "14.5", r: "1.6", fill: "#60a5fa" })
  );
}

function safeHref(url) {
  try {
    const u = new URL(url);
    return u.protocol === "https:" || u.protocol === "http:" ? u.href : null;
  } catch {
    return null;
  }
}

const byId = (id) => state.providers.find((p) => p.id === id);

function logo(p, large = false) {
  const pid = typeof p === "string" ? p : p?.id;
  const name = typeof p === "string" ? (byId(p)?.name || p) : (p?.name || pid || "Search");
  const img = h("img", { src: "/logos/" + encodeURIComponent(pid || "google") + ".svg", alt: name + " logo" });
  return h("span", { class: large ? "logo logo-lg" : "logo", "aria-hidden": "true" }, img);
}

const statusBadge = (p) =>
  state.demo && p.executable
    ? h("span", { class: "badge demo" }, "Demo data")
    : h("span", { class: "badge s-" + p.status }, STATUS_LABEL[p.status] || p.status);

function capBadges(p) {
  const caps = p.capabilities.map((c) => h("span", { class: "badge" }, CAP_LABEL[c] || c));
  if (!p.capabilities.length) caps.push(h("span", { class: "badge" }, "No search capability"));
  return caps;
}

async function api(path, body, signal) {
  const opts =
    body === undefined
      ? { signal }
      : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal };
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({ error: "Unexpected response" }));
  if (!res.ok) throw new Error(data.error || "Request failed (" + res.status + ")");
  return data;
}

// ---------- Theme, Navigation & Sidebar ----------
function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem(STORAGE_THEME, theme);
  $("theme-toggle").textContent = theme === "dark" ? "☀" : "☾";
}

function initTheme() {
  const saved = localStorage.getItem(STORAGE_THEME);
  const prefersLight = window.matchMedia?.("(prefers-color-scheme: light)").matches;
  applyTheme(saved || (prefersLight ? "light" : "dark"));
}

function switchView(view) {
  state.activeView = view;
  $("chat-view").hidden = view !== "search";
  $("composer-dock").hidden = view !== "search";
  $("analytics-view").hidden = view !== "analytics";
  $("providers-panel").hidden = view !== "providers";

  $("tab-search").setAttribute("aria-selected", String(view === "search"));
  $("tab-analytics").setAttribute("aria-selected", String(view === "analytics"));
  $("tab-providers").setAttribute("aria-selected", String(view === "providers"));

  $("nav-search").classList.toggle("active", view === "search");
  $("nav-analytics").classList.toggle("active", view === "analytics");
  $("nav-providers").classList.toggle("active", view === "providers");

  if (view === "analytics") renderAnalytics();
  closeMobileSidebar();
}

function toggleSidebar() {
  const shell = document.querySelector(".app-shell");
  if (window.innerWidth <= 820) {
    const open = shell.classList.toggle("sidebar-mobile-open");
    $("sidebar-backdrop").hidden = !open;
  } else {
    shell.classList.toggle("sidebar-collapsed");
  }
}

function closeMobileSidebar() {
  document.querySelector(".app-shell").classList.remove("sidebar-mobile-open");
  $("sidebar-backdrop").hidden = true;
}

// ---------- Thread / History persistence ----------
function loadThreads() {
  try {
    const raw = localStorage.getItem(STORAGE_THREADS);
    state.threads = raw ? JSON.parse(raw) : [];
  } catch {
    state.threads = [];
  }
  renderHistory();
}

function saveThreads() {
  try {
    localStorage.setItem(STORAGE_THREADS, JSON.stringify(state.threads.slice(0, 20)));
  } catch {
    // ignore storage quota errors
  }
  renderHistory();
}

function renderHistory() {
  const list = $("history-list");
  list.replaceChildren();
  if (!state.threads.length) {
    list.append(h("li", { class: "history-empty" }, "Your searches will appear here."));
    return;
  }
  for (const t of state.threads) {
    const btn = h(
      "button",
      { type: "button", class: "history-item" + (t.id === state.activeThreadId ? " active" : ""), title: t.title },
      t.title
    );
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
  const out = $("output");
  out.replaceChildren();
  for (const turn of t.turns) {
    out.append(buildTurnNode(turn));
  }
  renderHistory();
  scrollChatToBottom();
}

function recordTurn(turn) {
  let t = state.threads.find((x) => x.id === state.activeThreadId);
  if (!t) {
    t = { id: String(Date.now()), title: turn.query.slice(0, 48), turns: [] };
    state.threads.unshift(t);
    state.activeThreadId = t.id;
  }
  t.turns.push(turn);
  $("thread-title").textContent = t.title;
  saveThreads();
}

function scrollChatToBottom() {
  const scroller = $("chat-scroll");
  scroller.scrollTop = scroller.scrollHeight;
}

// ---------- Single Search Engine Dropdown ----------
function renderSelector() {
  const list = $("provider-list");
  list.replaceChildren();
  for (const p of state.providers) {
    const li = h(
      "li",
      {
        role: "option",
        tabindex: p.executable ? "0" : "-1",
        "aria-disabled": String(!p.executable),
        "aria-selected": String(state.selected === p.id),
        "data-id": p.id,
      },
      logo(p),
      h("div", { class: "opt-main" }, h("strong", {}, p.name), h("span", { class: "badge" }, p.category.replaceAll("_", " ")), statusBadge(p)),
      h("div", { class: "opt-desc" }, p.executable ? p.description : p.status_detail),
      h("div", { class: "caps" }, capBadges(p))
    );
    const choose = () => {
      if (!p.executable) return;
      state.selected = p.id;
      closeList();
      renderSelection();
    };
    li.addEventListener("click", choose);
    li.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        choose();
      }
      if (e.key === "ArrowDown") {
        e.preventDefault();
        (li.nextElementSibling || li).focus();
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        (li.previousElementSibling || li).focus();
      }
      if (e.key === "Escape") {
        closeList();
        $("provider-button").focus();
      }
    });
    list.append(li);
  }
}

function openList() {
  $("provider-list").hidden = false;
  $("provider-list").scrollTop = 0;
  $("provider-button").setAttribute("aria-expanded", "true");
  (document.querySelector('#provider-list li[tabindex="0"]') || {}).focus?.({ preventScroll: true });
}

function closeList() {
  $("provider-list").hidden = true;
  $("provider-button").setAttribute("aria-expanded", "false");
}

function renderSelection() {
  const p = byId(state.selected);
  $("sel-name").textContent = p ? p.name : "Choose search engine";
  const selLogo = $("sel-logo");
  if (p) {
    selLogo.replaceChildren(h("img", { src: "/logos/" + encodeURIComponent(p.id) + ".svg", alt: p.name + " logo" }));
  } else {
    selLogo.replaceChildren(document.createTextNode("?"));
  }
  document.querySelectorAll("#provider-list li").forEach((li) => li.setAttribute("aria-selected", String(li.dataset.id === state.selected)));
}

// ---------- Rendering Search Results ----------
function resultCard(r) {
  const href = safeHref(r.url);
  const title = href ? h("a", { href, target: "_blank", rel: "noopener noreferrer" }, r.title) : h("span", {}, r.title);
  return h(
    "article",
    { class: "result" },
    h(
      "div",
      { class: "dom" },
      h("span", { class: "rank" }, "#" + r.rank),
      h("span", {}, r.source_domain || r.display_url || ""),
      r.published_at ? h("span", {}, "· " + r.published_at) : null
    ),
    h("h3", {}, title),
    r.snippet ? h("p", {}, r.snippet) : null,
    ...r.highlights.slice(0, 2).map((x) => h("div", { class: "hl" }, x)),
    h("div", { class: "dom" }, r.display_url || r.url)
  );
}

function costText(c) {
  if (c.basis === "not_billed") return "not billed";
  if (c.amount_usd == null) return "cost unpriced";
  const kind = c.basis === "provider_reported" ? "provider-reported" : "list-price estimate";
  return "$" + c.amount_usd.toFixed(c.amount_usd < 0.01 ? 4 : 3) + " (" + kind + ")";
}

function providerBlock(resp) {
  const p = byId(resp.provider);
  const wrap = h("div", {});
  const meta = h(
    "div",
    { class: "meta" },
    h("strong", {}, logo(p || { id: resp.provider }), p ? p.name : resp.provider),
    h("span", { class: "meta-pill" }, resp.status),
    h("span", { class: "meta-pill" }, resp.metrics.latency_ms + " ms"),
    h("span", { class: "meta-pill" }, resp.results.length + " results"),
    h("span", { class: "meta-pill" }, costText(resp.cost)),
    resp.is_demo ? h("span", { class: "badge demo" }, "DEMO DATA") : null
  );
  wrap.append(meta);
  if (resp.status !== "success") {
    wrap.append(h("div", { class: "error", role: "alert" }, (STATUS_LABEL[resp.error_kind] || resp.error_kind || "Error") + ": " + resp.error_message));
    return wrap;
  }
  if (!resp.results.length) wrap.append(h("div", { class: "empty" }, "No results returned."));
  resp.results.forEach((r) => wrap.append(resultCard(r)));
  return wrap;
}

function buildTurnNode(turn) {
  const userBubble = h(
    "div",
    { class: "user-msg" },
    h("div", { class: "user-msg-text" }, turn.query),
    h("div", { class: "user-msg-meta" }, h("span", { class: "user-msg-tag" }, turn.metaLabel || turn.data.provider))
  );
  return h("div", { class: "chat-turn" }, userBubble, h("div", { class: "assistant-msg" }, providerBlock(turn.data)));
}

// ---------- Analytics & Benchmark Graph ----------
function tierForIndex(idx, total) {
  if (idx === 0) return { key: "best", label: "Best" };
  if (idx === total - 1) return { key: "least", label: "Least" };
  return { key: "good", label: "Good" };
}

function renderAnalytics() {
  const cat = CATEGORY_META[state.analyticsCat] || CATEGORY_META.general_discovery;
  const rows = [...cat.rows].sort((a, b) => b.benchmark - a.benchmark);
  const metric = state.analyticsMetric;
  const mInfo = METRIC_INFO[metric];

  // 1. Podium (Best / Good / Least) with official logos
  const podium = $("analytics-podium");
  const picks = [
    { row: rows[0], tier: "best", title: "Best for " + cat.label },
    { row: rows[1], tier: "good", title: "Good Option" },
    { row: rows[rows.length - 1], tier: "least", title: "Least Suited" },
  ];
  podium.replaceChildren(
    ...picks.map(({ row, tier, title }) => {
      const p = byId(row.id) || { id: row.id, name: row.id };
      return h(
        "div",
        { class: "podium-card tier-" + tier },
        h("div", { class: "podium-tier" }, title),
        h("div", { class: "podium-engine" }, logo(p, true), h("strong", {}, p.name)),
        h("div", { class: "podium-score" }, row.benchmark + " / 100"),
        h("p", { class: "podium-reason" }, row.note)
      );
    })
  );

  // 2. Visual Bar Graph with official logos
  $("graph-title").textContent = cat.label + " — " + mInfo.label;
  const graph = $("analytics-graph");
  const sortedForMetric = [...rows].sort((a, b) => {
    const av = metric === "cost" ? a.cost1k : a[metric];
    const bv = metric === "cost" ? b.cost1k : b[metric];
    return mInfo.lowerBetter ? av - bv : bv - av;
  });

  graph.replaceChildren(
    ...sortedForMetric.map((row) => {
      const overallIdx = rows.findIndex((x) => x.id === row.id);
      const tier = tierForIndex(overallIdx, rows.length);
      const p = byId(row.id) || { id: row.id, name: row.id };
      const rawVal = metric === "cost" ? row.cost1k : row[metric];
      const pct = mInfo.lowerBetter
        ? Math.max(12, Math.round((1 - Math.min(rawVal, mInfo.max) / (mInfo.max * 1.15)) * 100))
        : Math.max(8, Math.round((rawVal / mInfo.max) * 100));
      const valText = metric === "cost" ? "$" + rawVal.toFixed(2) : rawVal + mInfo.unit;

      return h(
        "div",
        { class: "graph-row" },
        h(
          "div",
          { class: "graph-label" },
          logo(p),
          h("span", { class: "graph-label-name" }, p.name),
          h("span", { class: "tier-tag " + tier.key }, tier.label)
        ),
        h("div", { class: "graph-track" }, h("div", { class: "graph-bar " + tier.key, style: "width:" + pct + "%" })),
        h("div", { class: "graph-val" }, valText)
      );
    })
  );

  // 3. Full Metrics Table
  const table = h(
    "table",
    {},
    h(
      "thead",
      {},
      h(
        "tr",
        {},
        ...["Engine", "Tier", "Benchmark", "Relevance", "Freshness", "Latency", "Unique Coverage", "Cost / 1k"].map((x) => h("th", {}, x))
      )
    ),
    h(
      "tbody",
      {},
      ...rows.map((row, idx) => {
        const tier = tierForIndex(idx, rows.length);
        const p = byId(row.id) || { id: row.id, name: row.id };
        return h(
          "tr",
          {},
          h("td", {}, h("div", { class: "td-engine" }, logo(p), h("span", {}, p.name))),
          h("td", {}, h("span", { class: "tier-tag " + tier.key }, tier.label)),
          h("td", {}, row.benchmark + " / 100"),
          h("td", {}, row.relevance + "%"),
          h("td", {}, row.freshness + "%"),
          h("td", {}, row.latency + " ms"),
          h("td", {}, row.coverage + "%"),
          h("td", {}, "$" + row.cost1k.toFixed(2))
        );
      })
    )
  );
  $("analytics-table-wrap").replaceChildren(table);
}

// ---------- provider cards ----------
function renderCards() {
  const box = $("provider-cards");
  box.replaceChildren();
  const executableCount = state.providers.filter((p) => p.executable).length;
  $("provider-count-pill").textContent = executableCount + " / " + state.providers.length;

  for (const p of state.providers) {
    const card = h(
      "div",
      { class: "card" },
      h("h3", {}, logo(p), p.name, statusBadge(p)),
      h("p", {}, p.category.replaceAll("_", " ")),
      h("p", {}, p.executable ? p.description : p.status_detail),
      h("div", { class: "caps" }, capBadges(p)),
      p.rate_limit_note ? h("p", {}, p.rate_limit_note) : null
    );
    if (p.executable) {
      const out = h("p", { role: "status" }, "");
      const btn = h("button", { type: "button" }, "Test connection");
      btn.onclick = async () => {
        btn.disabled = true;
        out.textContent = "Testing…";
        try {
          const r = await api("/api/providers/test", { provider: p.id });
          out.textContent = r.message;
          await loadProviders();
        } catch (e) {
          out.textContent = e.message;
        }
        btn.disabled = false;
      };
      card.append(btn, out);
    }
    card.append(h("p", {}, h("a", { href: safeHref(p.docs_url) || "#", target: "_blank", rel: "noopener noreferrer" }, "Documentation")));
    box.append(card);
  }
}

// ---------- Search Submission ----------
async function submit(e) {
  e.preventDefault();
  const query = $("query").value.trim();
  if (!query) return;
  const out = $("output");
  $("welcome-hero").hidden = true;
  state.controller?.abort();
  state.controller = new AbortController();
  $("go").disabled = true;
  $("cancel").hidden = false;

  const pendingTurn = h(
    "div",
    { class: "chat-turn" },
    h("div", { class: "user-msg" }, h("div", { class: "user-msg-text" }, query)),
    h("div", { class: "assistant-msg" }, h("div", { class: "loading-pulse" }, h("span", { class: "dot-pulse" }), "Searching…"))
  );
  out.append(pendingTurn);
  scrollChatToBottom();

  try {
    if (!state.selected) throw new Error("Choose a search engine first");
    const metaLabel = byId(state.selected)?.name || state.selected;
    const data = await api("/api/search", { query, provider: state.selected, max_results: 10 }, state.controller.signal);
    const turn = { query, metaLabel, data };
    pendingTurn.replaceWith(buildTurnNode(turn));
    recordTurn(turn);
    scrollChatToBottom();
  } catch (err) {
    pendingTurn.replaceWith(
      err.name === "AbortError"
        ? h("div", { class: "empty" }, "Search cancelled.")
        : h("div", { class: "error", role: "alert" }, err.message, " ", h("button", { type: "button", id: "retry" }, "Retry"))
    );
    document.getElementById("retry")?.addEventListener("click", () => $("composer").requestSubmit());
  } finally {
    $("go").disabled = false;
    $("cancel").hidden = true;
  }
}

async function loadProviders() {
  const data = await api("/api/providers");
  state.providers = data.providers;
  state.demo = data.demo;
  $("demo-banner").hidden = !data.demo;
  const pill = $("mode-status-pill");
  pill.textContent = data.demo ? "Demo Mode" : "Live Mode";
  pill.className = "status-pill " + (data.demo ? "is-demo" : "is-live");
  if (!state.selected) {
    state.selected = (state.providers.find((p) => p.executable && p.has_key) || state.providers.find((p) => p.executable))?.id || null;
  }
  renderSelector();
  renderCards();
  renderSelection();
}

// ---------- Init & Listeners ----------
$("brand-logo").append(brandSvg());
$("hero-logo").append(brandSvg());
initTheme();
loadThreads();

$("tab-search").addEventListener("click", () => switchView("search"));
$("tab-analytics").addEventListener("click", () => switchView("analytics"));
$("tab-providers").addEventListener("click", () => switchView("providers"));
$("nav-search").addEventListener("click", () => switchView("search"));
$("nav-analytics").addEventListener("click", () => switchView("analytics"));
$("nav-providers").addEventListener("click", () => switchView("providers"));

document.querySelectorAll(".cat-pill").forEach((btn) =>
  btn.addEventListener("click", () => {
    state.analyticsCat = btn.dataset.cat;
    document.querySelectorAll(".cat-pill").forEach((x) => x.setAttribute("aria-selected", String(x === btn)));
    renderAnalytics();
  })
);

document.querySelectorAll(".metric-tab").forEach((btn) =>
  btn.addEventListener("click", () => {
    state.analyticsMetric = btn.dataset.metric;
    document.querySelectorAll(".metric-tab").forEach((x) => x.setAttribute("aria-selected", String(x === btn)));
    renderAnalytics();
  })
);

document.querySelectorAll(".sample-chip").forEach((chip) =>
  chip.addEventListener("click", () => {
    switchView("search");
    $("query").value = chip.dataset.query;
    $("composer").requestSubmit();
  })
);

$("provider-button").addEventListener("click", () => ($("provider-list").hidden ? openList() : closeList()));
document.addEventListener("click", (e) => {
  if (!$("selector-wrap").contains(e.target)) closeList();
});

$("composer").addEventListener("submit", submit);
$("cancel").addEventListener("click", () => state.controller?.abort());
$("query").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("composer").requestSubmit();
  }
});

$("new-chat").addEventListener("click", startNewThread);
$("theme-toggle").addEventListener("click", () => {
  const cur = document.documentElement.getAttribute("data-theme") || "dark";
  applyTheme(cur === "dark" ? "light" : "dark");
});
$("sidebar-open").addEventListener("click", toggleSidebar);
$("sidebar-close").addEventListener("click", closeMobileSidebar);
$("sidebar-backdrop").addEventListener("click", closeMobileSidebar);

document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    startNewThread();
  }
});

loadProviders().catch((e) => $("output").replaceChildren(h("div", { class: "error" }, "Could not load providers: " + e.message)));
