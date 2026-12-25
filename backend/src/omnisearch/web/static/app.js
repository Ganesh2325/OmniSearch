"use strict";
// Provider data is untrusted. Everything is inserted as text nodes via h(); markup is never parsed.

const STATUS_LABEL = {
  available: "Available",
  checking: "Checking…",
  not_verified: "Not verified yet",
  not_configured: "Not configured",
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

const METRICS = {
  latency_p50: { label: "Median latency (p50)", unit: " ms", pick: (p) => p.latency_ms.p50, lowerBetter: true, fmt: (v) => Math.round(v) + " ms" },
  latency_p95: { label: "Slow-tail latency (p95)", unit: " ms", pick: (p) => p.latency_ms.p95, lowerBetter: true, fmt: (v) => Math.round(v) + " ms" },
  success_rate: { label: "Success rate", unit: "%", pick: (p) => (p.success_rate == null ? null : p.success_rate * 100), lowerBetter: false, fmt: (v) => v.toFixed(0) + "%" },
  avg_results: { label: "Results per search", unit: "", pick: (p) => p.avg_results, lowerBetter: false, fmt: (v) => v.toFixed(1) },
  spend: { label: "Measured spend (priced calls only)", unit: " USD", pick: (p) => (p.priced_requests ? p.spend_usd : null), lowerBetter: true, fmt: (v) => "$" + v.toFixed(4) },
};

const state = {
  providers: [],
  selected: null,
  threads: [],
  activeThreadId: null,
  activeView: "search",
  analyticsDays: "",
  analyticsMetric: "latency_p50",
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
  const img = h("img", { src: byId(pid)?.logo || "/logos/" + encodeURIComponent(pid || "google") + ".svg", alt: name + " logo" });
  return h("span", { class: large ? "logo logo-lg" : "logo", "aria-hidden": "true" }, img);
}

const statusBadge = (p) => h("span", { class: "badge s-" + p.status }, STATUS_LABEL[p.status] || p.status);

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
      p.executable ? h("div", { class: "caps" }, capBadges(p)) : null
    );
    const choose = () => {
      if (!p.executable) return;
      state.selected = p.id;
      showNotice("");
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

function renderPrivacy(p) {
  const line = $("privacy");
  if (!p) line.textContent = "API keys remain on the server.";
  else if (p.third_party && !p.capabilities.length) line.textContent = "Your query is sent to " + p.mcp_host + " (a third-party service) only if it offers a web-search tool.";
  else if (p.third_party) line.textContent = "Your query is sent to " + p.mcp_host + ", a third-party service that is not run by " + p.name.replace(" Search", "") + ". API keys remain on the server.";
  else line.textContent = "Your query is sent to " + p.name + ". API keys remain on the server.";
}

function renderSelection() {
  renderPrivacy(byId(state.selected));
  const p = byId(state.selected);
  $("sel-name").textContent = p ? p.name : "Choose search engine";
  const selLogo = $("sel-logo");
  if (p) {
    selLogo.replaceChildren(h("img", { src: p.logo, alt: p.name + " logo" }));
  } else {
    selLogo.replaceChildren(document.createTextNode("?"));
  }
  document.querySelectorAll("#provider-list li").forEach((li) => li.setAttribute("aria-selected", String(li.dataset.id === state.selected)));
}

// ---------- Analytics: measured from real searches ----------
async function renderAnalytics() {
  const wrapGraph = $("analytics-graph");
  const wrapTable = $("analytics-table-wrap");
  wrapGraph.replaceChildren(h("div", { class: "loading-pulse" }, h("span", { class: "dot-pulse" }), "Loading measurements…"));
  let data;
  try {
    data = await api("/api/analytics" + (state.analyticsDays ? "?days=" + state.analyticsDays : ""));
  } catch (e) {
    wrapGraph.replaceChildren(h("div", { class: "error", role: "alert" }, "Could not load analytics: " + e.message));
    return;
  }
  $("analytics-note").textContent = data.quality_note;
  const metric = METRICS[state.analyticsMetric];
  $("graph-title").textContent = metric.label;
  if (!data.total_requests) {
    wrapGraph.replaceChildren(h("div", { class: "empty" }, "No searches recorded yet. Run a search and its measured latency, success rate and cost will appear here."));
    wrapTable.replaceChildren();
    return;
  }
  const rows = data.providers.map((p) => ({ p, v: metric.pick(p) })).filter((r) => r.v != null);
  rows.sort((a, b) => (metric.lowerBetter ? a.v - b.v : b.v - a.v));
  const max = Math.max(...rows.map((r) => r.v), 1e-9);
  wrapGraph.replaceChildren(
    ...(rows.length ? rows : []).map(({ p, v }) =>
      h("div", { class: "graph-row" },
        h("div", { class: "graph-label" }, logo(p.provider), h("span", { class: "graph-label-name" }, p.name), h("span", { class: "graph-n" }, "n=" + p.requests)),
        h("div", { class: "graph-track" }, h("div", { class: "graph-bar good", style: "width:" + Math.max(3, Math.round((v / max) * 100)) + "%" })),
        h("div", { class: "graph-val" }, metric.fmt(v))
      )
    ),
    ...(rows.length ? [] : [h("div", { class: "empty" }, "No measurements for this metric yet.")])
  );
  const num = (v, f) => (v == null ? "–" : f(v));
  const table = h("table", {},
    h("thead", {}, h("tr", {}, ...["Engine", "Searches", "Succeeded", "Errors", "Timeouts", "p50", "p95", "Results/search", "Spend (priced)"].map((x) => h("th", {}, x)))),
    h("tbody", {}, ...data.providers.map((p) =>
      h("tr", {},
        h("td", {}, h("div", { class: "td-engine" }, logo(p.provider), h("span", {}, p.name))),
        h("td", {}, p.requests), h("td", {}, p.success + " (" + num(p.success_rate, (v) => Math.round(v * 100) + "%") + ")"),
        h("td", {}, p.errors + p.rate_limited), h("td", {}, p.timeouts),
        h("td", {}, num(p.latency_ms.p50, (v) => Math.round(v) + " ms")), h("td", {}, num(p.latency_ms.p95, (v) => Math.round(v) + " ms")),
        h("td", {}, num(p.avg_results, (v) => v.toFixed(1))),
        h("td", {}, p.priced_requests ? "$" + p.spend_usd.toFixed(4) + (p.unpriced_successes ? " + " + p.unpriced_successes + " unpriced" : "") : p.unpriced_successes ? p.unpriced_successes + " unpriced" : "–")
      )))
  );
  const cov = data.coverage;
  const covBlock = cov.compare_runs
    ? h("p", { class: "analytics-sub" }, "Unique-source share from " + cov.compare_runs + " compare run(s): " + cov.providers.map((x) => x.name + " " + Math.round((x.unique_share || 0) * 100) + "%").join(" · "))
    : null;
  wrapTable.replaceChildren(...[table, covBlock].filter(Boolean));
}

// ---------- provider cards ----------
function renderCards() {
  const box = $("provider-cards");
  box.replaceChildren();
  const executableCount = state.providers.filter((p) => p.executable && p.capabilities.length).length;
  $("provider-count-pill").textContent = executableCount + " / " + state.providers.length;

  for (const p of state.providers) {
    const card = h(
      "div",
      { class: "card" },
      h("h3", {}, logo(p), p.name, statusBadge(p)),
      h("p", {}, p.category.replaceAll("_", " ")),
      h("p", {}, p.executable ? p.description : p.status_detail),
      p.executable && p.status_detail ? h("p", { class: "status-detail" }, p.status_detail) : null,
      p.transport === "mcp" ? h("p", { class: "status-detail" }, "Connects through MCP at " + p.mcp_host + (p.has_key ? " (using your key)" : " (no key needed)")) : null,
      p.third_party ? h("p", { class: "status-detail third-party" }, "Third-party service: your queries go to " + p.mcp_host + ".") : null,
      h("div", { class: "caps" }, capBadges(p))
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

async function loadProviders() {
  const data = await api("/api/providers");
  state.providers = data.providers;
  if (!state.selected) {
    // default to an engine that can actually run now: a saved key, else a keyless one with a search capability
    const ready = (p) => p.executable && p.capabilities.length;
    state.selected = (state.providers.find((p) => ready(p) && p.has_key) || state.providers.find((p) => ready(p) && p.keyless) || state.providers.find(ready))?.id || null;
  }
  renderSelector();
  renderCards();
  renderSelection();
  renderEnginePicks();
  setMode(chat.mode);
  // start-up connection checks are still running: look again shortly
  if (state.providers.some((p) => p.status === "checking")) setTimeout(() => loadProviders().catch(() => {}), 1500);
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

document.querySelectorAll(".metric-tab").forEach((btn) =>
  btn.addEventListener("click", () => {
    state.analyticsMetric = btn.dataset.metric;
    document.querySelectorAll(".metric-tab").forEach((x) => x.setAttribute("aria-selected", String(x === btn)));
    renderAnalytics();
  })
);
$("analytics-period").addEventListener("change", (e) => {
  state.analyticsDays = e.target.value;
  renderAnalytics();
});
$("analytics-clear").addEventListener("click", async () => {
  if (!confirm("Delete all recorded search measurements on this machine?")) return;
  await api("/api/analytics/clear", {});
  renderAnalytics();
});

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
$("cancel").addEventListener("click", stopActive);
document.querySelectorAll(".mode-btn").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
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
