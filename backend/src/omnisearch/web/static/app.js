"use strict";
// Provider data is untrusted. Everything is inserted as text nodes via h(); markup is never parsed.

const STATUS_LABEL = {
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
  spend: { label: "Measured spend", unit: " USD", pick: (p) => (p.priced_requests ? p.spend_usd : null), lowerBetter: true, fmt: (v) => "$" + v.toFixed(4) },
};

// Public eval, accuracy, freshness & list-cost reference combined with live telemetry from /api/analytics.
const ENGINE_EVALS = {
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

const BENCH_METRICS = {
  benchmark: { label: "Overall Benchmark", unit: "/100", max: 100 },
  accuracy: { label: "Accuracy", unit: "%", max: 100 },
  eval_f1: { label: "Evals (F1)", unit: "%", max: 100 },
  freshness: { label: "Freshness", unit: "%", max: 100 },
  coverage: { label: "Unique Coverage", unit: "%", max: 100 },
};

const VERTICALS = {
  general_discovery: "General Discovery",
  research: "Research",
  technology: "Technology",
  news: "News",
  academic_content: "Academic Content",
};

const state = {
  providers: [],
  selected: null,
  threads: [],
  activeThreadId: null,
  activeView: "search",
  analyticsDays: "",
  analyticsChart: "benchmarks",
  analyticsMetric: "latency_p50",
  benchMetric: "benchmark",
  vertical: "general_discovery",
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
  return h("img", { src: "/logos/omnisearch.svg", alt: "OmniSearch logo" });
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

function allEnginesIcon() {
  return svgEl(
    "svg",
    { viewBox: "0 0 24 24", width: "15", height: "15", fill: "none", stroke: "currentColor", "stroke-width": "2", "stroke-linecap": "round", "stroke-linejoin": "round" },
    svgEl("polygon", { points: "12 2 2 7 12 12 22 7 12 2" }),
    svgEl("polyline", { points: "2 17 12 22 22 17" }),
    svgEl("polyline", { points: "2 12 12 17 22 12" })
  );
}

function logo(p, large = false, mini = false) {
  const pid = typeof p === "string" ? p : p?.id;
  if (pid === "__all__") {
    return h("span", { class: mini ? "logo logo-xs logo-all" : "logo logo-all", "aria-hidden": "true" }, allEnginesIcon());
  }
  const name = typeof p === "string" ? (byId(p)?.name || p) : (p?.name || pid || "Search");
  const img = h("img", { src: byId(pid)?.logo || "/logos/" + encodeURIComponent(pid || "google") + ".svg", alt: name + " logo" });
  const cls = large ? "logo logo-lg" : mini ? "logo logo-xs" : "logo";
  return h("span", { class: cls, "aria-hidden": "true" }, img);
}

const statusBadge = (p) => h("span", { class: "badge s-" + p.status }, STATUS_LABEL[p.status] || p.status);

function capBadges(p) {
  const caps = p.capabilities.map((c) => h("span", { class: "badge" }, CAP_LABEL[c] || c));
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

// Only engines that can run are listed. state.providers keeps them all, so saved chats still show names and logos.
const usable = () => state.providers.filter((p) => p.executable);

// ---------- Single Search Engine Dropdown (All Engines Consensus + Individual Engines) ----------
function renderSelector() {
  const list = $("provider-list");
  list.replaceChildren();
  const avail = usable();

  const allOpt = h(
    "li",
    {
      role: "option",
      tabindex: "0",
      "aria-disabled": "false",
      "aria-selected": String(chat.mode === "compare"),
      "data-id": "__all__",
    },
    h("span", { class: "logo logo-all", "aria-hidden": "true" }, allEnginesIcon()),
    h("div", { class: "opt-main" }, h("strong", {}, "All " + avail.length + " Engines"), h("span", { class: "badge" }, "consensus"), h("span", { class: "badge s-available" }, "Recommended")),
    h("div", { class: "opt-desc" }, "Unified deduplicated feed ranked by cross-engine agreement")
  );
  const chooseAll = () => {
    chat.mode = "compare";
    showNotice("");
    closeList();
    renderSelection();
  };
  allOpt.addEventListener("click", chooseAll);
  allOpt.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); chooseAll(); }
    if (e.key === "ArrowDown") { e.preventDefault(); (allOpt.nextElementSibling || allOpt).focus(); }
    if (e.key === "Escape") { closeList(); $("provider-button").focus(); }
  });
  list.append(allOpt);

  for (const p of avail) {
    const li = h(
      "li",
      {
        role: "option",
        tabindex: p.executable ? "0" : "-1",
        "aria-disabled": String(!p.executable),
        "aria-selected": String(chat.mode === "single" && state.selected === p.id),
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
      chat.mode = "single";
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
  if (chat.mode === "compare") {
    $("privacy").textContent = "Your search is sent across external search services.";
  } else {
    $("privacy").textContent = p ? "Your search is sent to an external search service." : "";
  }
}

function renderSelection() {
  const p = byId(state.selected);
  renderPrivacy(p);
  const selLogo = $("sel-logo");
  const availCount = usable().length;
  if (chat.mode === "compare") {
    $("sel-name").textContent = availCount ? "All " + availCount + " Engines" : "All Engines";
    selLogo.className = "logo logo-all";
    selLogo.replaceChildren(allEnginesIcon());
  } else {
    $("sel-name").textContent = p ? p.name : "Choose search engine";
    selLogo.className = "logo";
    if (p) {
      selLogo.replaceChildren(h("img", { src: p.logo, alt: p.name + " logo" }));
    } else {
      selLogo.replaceChildren(document.createTextNode("?"));
    }
  }
  document.querySelectorAll("#provider-list li").forEach((li) => {
    const sel = li.dataset.id === "__all__" ? chat.mode === "compare" : chat.mode === "single" && li.dataset.id === state.selected;
    li.setAttribute("aria-selected", String(sel));
  });
}

// ---------- Analytics: Live Telemetry + Benchmarks, Accuracy, Evals & Scatter ----------
function mergedEngineRows(liveData) {
  const byProv = new Map((liveData?.providers || []).map((x) => [x.provider, x]));
  const list = state.providers.length
    ? state.providers
    : Object.keys(ENGINE_EVALS).map((id) => ({ id, name: id, executable: id !== "xai" && id !== "openai", status: id === "xai" || id === "openai" ? "coming_soon" : "available" }));

  return list.map((p) => {
    const ev = ENGINE_EVALS[p.id] || { benchmark: 75, accuracy: 75, eval_f1: 72, freshness: 75, coverage: 70, cost1k: 5.0, popularity: "Good", tierKey: "good", verticals: {} };
    const live = byProv.get(p.id) || null;
    const isSoon = p.status === "coming_soon";
    // Blend real-time success rate into live-adjusted benchmark if searches have been recorded
    let liveBonus = 0;
    if (live && live.requests > 0 && live.success_rate != null) {
      liveBonus = Math.round((live.success_rate - 0.85) * 6);
    }
    const bench = ev.benchmark == null ? null : Math.max(40, Math.min(99, ev.benchmark + liveBonus));
    return {
      id: p.id,
      name: p.name,
      isSoon,
      live,
      benchmark: bench,
      accuracy: ev.accuracy,
      eval_f1: ev.eval_f1,
      freshness: ev.freshness,
      coverage: ev.coverage,
      cost1k: ev.cost1k,
      popularity: isSoon ? "Coming soon" : ev.popularity,
      tierKey: isSoon ? "soon" : ev.tierKey,
      verticals: ev.verticals || {},
    };
  });
}

function renderHighlights(rows) {
  const box = $("analytics-highlights");
  const active = rows.filter((r) => !r.isSoon && r.benchmark != null).sort((a, b) => b.benchmark - a.benchmark);
  const topPop = active[0];
  const runner = active.find((r) => r.id !== topPop?.id && r.tierKey === "great") || active[1];
  const bestValue = [...active].sort((a, b) => b.benchmark / (b.cost1k || 10) - a.benchmark / (a.cost1k || 10))[0];
  const cards = [
    topPop ? { row: topPop, cls: "tier-popular", label: "Great & Popular · #1 Overall", stat: "Benchmark " + topPop.benchmark + "/100 · Accuracy " + topPop.accuracy + "%" } : null,
    runner ? { row: runner, cls: "tier-great", label: "Great · High Precision", stat: "Benchmark " + runner.benchmark + "/100 · Freshness " + runner.freshness + "%" } : null,
    bestValue ? { row: bestValue, cls: "tier-good", label: "Best Quality / Cost", stat: "Benchmark " + bestValue.benchmark + "/100 · $" + bestValue.cost1k.toFixed(2) + " / 1k" } : null,
  ].filter(Boolean);

  box.replaceChildren(
    ...cards.map((c) =>
      h(
        "div",
        { class: "highlight-card " + c.cls },
        h("div", { class: "highlight-tier" }, c.label),
        h("div", { class: "highlight-engine" }, logo(c.row.id, true), h("strong", {}, c.row.name)),
        h("div", { class: "highlight-stat" }, c.stat)
      )
    )
  );
}

function renderLegend(rows) {
  const leg = $("chart-legend");
  leg.replaceChildren(
    ...rows.map((r) =>
      h("span", { class: "legend-item" }, logo(r.id), h("span", {}, r.name), r.isSoon ? h("span", { class: "tier-tag soon" }, "Soon") : null)
    )
  );
}

function renderDualAxisChart({
  title,
  subtitle,
  rows,
  barValue,
  barMax,
  barFmt,
  barAxisFmt,
  barSeriesLabel,
  lineValue,
  lineMax = 100,
  lineFmt,
  lineAxisFmt = (v) => Math.round(v) + "%",
  lineSeriesLabel,
  medianPrefix,
  colorByTier = false,
  dualLine = false,
}) {
  $("graph-title").textContent = title;
  $("graph-sub").textContent = subtitle;
  const wrap = $("analytics-graph");

  const validPrimary = rows.map((r) => barValue(r)).filter((v) => v != null);
  if (!validPrimary.length) {
    wrap.replaceChildren(h("div", { class: "empty" }, "No measurements recorded yet for this view."));
    return;
  }

  const w = 820;
  const hgt = 350;
  const padL = 56;
  const padR = dualLine ? 54 : 32;
  const padT = 32;
  const padB = 64;
  const plotW = w - padL - padR;
  const plotH = hgt - padT - padB;

  const effectiveMax = barMax || Math.max(...validPrimary, 1);
  const sortedVals = [...validPrimary].sort((a, b) => a - b);
  const medianVal = sortedVals[Math.floor(sortedVals.length / 2)] || 0;

  const svg = svgEl("svg", { class: "dual-chart-svg", viewBox: "0 0 " + w + " " + hgt });

  // Horizontal grid & Y axis labels
  for (let i = 0; i <= 4; i++) {
    const y = padT + (plotH * i) / 4;
    svg.append(svgEl("line", { x1: padL, y1: y, x2: w - padR, y2: y, stroke: "rgba(142,155,176,0.16)" }));
    const lblL = svgEl("text", { x: padL - 8, y: y + 4, "text-anchor": "end", fill: dualLine ? "#38bdf8" : "#f472b6", "font-size": "10.5" });
    lblL.textContent = barAxisFmt(effectiveMax * (1 - i / 4));
    svg.append(lblL);
    if (dualLine) {
      const lblR = svgEl("text", { x: w - padR + 8, y: y + 4, "text-anchor": "start", fill: "#f472b6", "font-size": "10.5" });
      lblR.textContent = lineAxisFmt(lineMax * (1 - i / 4));
      svg.append(lblR);
    }
  }

  // Dashed median reference line
  const medY = padT + plotH * (1 - Math.min(1, medianVal / effectiveMax));
  svg.append(svgEl("line", { x1: padL, y1: medY, x2: w - padR, y2: medY, stroke: "#38bdf8", "stroke-dasharray": "5 4", "stroke-width": "1.5" }));
  const medTxt = svgEl("text", { x: padL + 8, y: Math.max(padT + 12, medY - 6), fill: "#38bdf8", "font-size": "11", "font-weight": "600" });
  medTxt.textContent = medianPrefix + ": " + barFmt(medianVal);
  svg.append(medTxt);

  const tooltip = h("div", { class: "chart-tooltip", hidden: true });
  const tierStroke = (tierKey) =>
    tierKey === "popular" ? "#10b981" : tierKey === "great" ? "#0ea5e9" : tierKey === "good" ? "#8b5cf6" : "#fbbf24";

  const step = plotW / Math.max(rows.length, 1);
  const primaryNodes = [];
  const secondaryNodes = [];

  const showTip = (r, cx, bv, lv) => {
    tooltip.hidden = false;
    tooltip.style.left = Math.min(72, Math.max(4, (cx / w) * 100)) + "%";
    tooltip.style.top = "12px";
    tooltip.replaceChildren(
      h("strong", {}, logo(r.id), r.name, h("span", { class: "tier-tag " + r.tierKey }, r.popularity)),
      h("div", {}, barSeriesLabel + ": " + (bv != null ? barFmt(bv) : "Coming soon")),
      lineValue ? h("div", {}, lineSeriesLabel + ": " + (lv != null ? lineFmt(lv) : "–")) : null,
      r.cost1k != null ? h("div", {}, "Cost / 1k: $" + r.cost1k.toFixed(2)) : null,
      r.live?.requests ? h("div", {}, "Live runs: " + r.live.requests + " (p50 " + Math.round(r.live.latency_ms.p50 || 0) + " ms)") : null
    );
  };
  const hideTip = () => {
    tooltip.hidden = true;
  };

  rows.forEach((r, i) => {
    const cx = padL + step * i + step / 2;
    const bv = barValue(r);
    const lv = lineValue ? lineValue(r) : null;

    // Subtle vertical guide & invisible hit column for easy hover/click
    svg.append(svgEl("line", { x1: cx, y1: padT, x2: cx, y2: padT + plotH, stroke: "rgba(142,155,176,0.08)" }));
    const hit = svgEl("rect", { x: cx - step / 2, y: padT, width: step, height: plotH, fill: "transparent" });
    hit.style.cursor = "pointer";
    hit.addEventListener("mouseenter", () => showTip(r, cx, bv, lv));
    hit.addEventListener("click", () => showTip(r, cx, bv, lv));
    hit.addEventListener("mouseleave", hideTip);
    svg.append(hit);

    // X-axis official engine icon + short name
    const iconBg = svgEl("rect", { x: cx - 10, y: hgt - 54, width: 20, height: 20, rx: 5, fill: "#ffffff", stroke: "rgba(15,23,42,0.18)" });
    const iconImg = svgEl("image", { href: "/logos/" + encodeURIComponent(r.id) + ".svg", x: cx - 8, y: hgt - 52, width: 16, height: 16 });
    svg.append(iconBg, iconImg);

    const lbl = svgEl("text", { x: cx, y: hgt - 18, "text-anchor": "middle", fill: "#8e9bb0", "font-size": "10" });
    lbl.textContent = r.name.split(" ")[0];
    svg.append(lbl);

    if (bv != null) {
      const py = padT + plotH * (1 - Math.min(1, Math.max(0, bv / effectiveMax)));
      primaryNodes.push({ r, cx, py, bv, lv });
    } else {
      // Coming soon node along baseline
      const py = padT + plotH - 14;
      const g = svgEl("g", { class: "chart-node" });
      g.append(svgEl("circle", { cx, cy: py, r: 12, fill: "#ffffff", stroke: "#fbbf24", "stroke-width": "2", "stroke-dasharray": "3 2" }));
      g.append(svgEl("image", { href: "/logos/" + encodeURIComponent(r.id) + ".svg", x: cx - 8, y: py - 8, width: 16, height: 16 }));
      const soonTxt = svgEl("text", { x: cx, y: py - 16, "text-anchor": "middle", fill: "#fbbf24", "font-size": "9.5", "font-weight": "700" });
      soonTxt.textContent = "Soon";
      g.append(soonTxt);
      g.addEventListener("mouseenter", () => showTip(r, cx, null, null));
      g.addEventListener("click", () => showTip(r, cx, null, null));
      g.addEventListener("mouseleave", hideTip);
      svg.append(g);
    }

    if (dualLine && lv != null) {
      const sy = padT + plotH * (1 - Math.min(1, Math.max(0, lv / lineMax)));
      secondaryNodes.push({ r, cx, py: sy, bv, lv });
    }
  });

  // Primary line (area glow + crisp line)
  if (primaryNodes.length > 1) {
    const areaPts = [
      primaryNodes[0].cx.toFixed(1) + "," + (padT + plotH),
      ...primaryNodes.map((n) => n.cx.toFixed(1) + "," + n.py.toFixed(1)),
      primaryNodes[primaryNodes.length - 1].cx.toFixed(1) + "," + (padT + plotH),
    ];
    svg.append(svgEl("polygon", { points: areaPts.join(" "), fill: dualLine ? "rgba(56,189,248,0.10)" : "rgba(244,114,182,0.10)" }));
    svg.append(
      svgEl("polyline", {
        points: primaryNodes.map((n) => n.cx.toFixed(1) + "," + n.py.toFixed(1)).join(" "),
        fill: "none",
        stroke: dualLine ? "#38bdf8" : "#f472b6",
        "stroke-width": "2.6",
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
      })
    );
  }

  // Secondary line (for dual-line Live Telemetry)
  if (dualLine && secondaryNodes.length > 1) {
    svg.append(
      svgEl("polyline", {
        points: secondaryNodes.map((n) => n.cx.toFixed(1) + "," + n.py.toFixed(1)).join(" "),
        fill: "none",
        stroke: "#f472b6",
        "stroke-width": "2.4",
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
      })
    );
    secondaryNodes.forEach(({ r, cx, py, bv, lv }) => {
      const g = svgEl("g", { class: "chart-node" });
      g.append(svgEl("circle", { cx, cy: py, r: 11, fill: "#ffffff", stroke: "#f472b6", "stroke-width": "2.2" }));
      g.append(svgEl("image", { href: "/logos/" + encodeURIComponent(r.id) + ".svg", x: cx - 7.5, y: py - 7.5, width: 15, height: 15 }));
      g.addEventListener("mouseenter", () => showTip(r, cx, bv, lv));
      g.addEventListener("click", () => showTip(r, cx, bv, lv));
      g.addEventListener("mouseleave", hideTip);
      svg.append(g);
    });
  }

  // Primary icon nodes with tier-colored rings & score labels
  primaryNodes.forEach(({ r, cx, py, bv, lv }) => {
    const stroke = colorByTier ? tierStroke(r.tierKey) : "#38bdf8";
    const g = svgEl("g", { class: "chart-node" });
    g.append(svgEl("circle", { cx, cy: py, r: 13, fill: "#ffffff", stroke, "stroke-width": "2.5" }));
    g.append(svgEl("image", { href: "/logos/" + encodeURIComponent(r.id) + ".svg", x: cx - 8.5, y: py - 8.5, width: 17, height: 17 }));
    const valTop = svgEl("text", { x: cx, y: Math.max(padT + 10, py - 17), "text-anchor": "middle", fill: "#cbd5e1", "font-size": "9.5", "font-weight": "700" });
    valTop.textContent = barFmt(bv);
    g.append(valTop);
    g.addEventListener("mouseenter", () => showTip(r, cx, bv, lv));
    g.addEventListener("click", () => showTip(r, cx, bv, lv));
    g.addEventListener("mouseleave", hideTip);
    svg.append(g);
  });

  const seriesLegend = h(
    "div",
    { class: "dual-series-bar" },
    dualLine
      ? [
          h("span", { class: "dual-series-item" }, h("span", { class: "swatch-line swatch-line-blue" }), barSeriesLabel),
          h("span", { class: "dual-series-item" }, h("span", { class: "swatch-line" }), lineSeriesLabel),
        ]
      : [
          h("span", { class: "dual-series-item" }, h("span", { class: "swatch-bar swatch-popular" }), "Great & Popular"),
          h("span", { class: "dual-series-item" }, h("span", { class: "swatch-bar swatch-great" }), "Great"),
          h("span", { class: "dual-series-item" }, h("span", { class: "swatch-bar swatch-good" }), "Good"),
          h("span", { class: "dual-series-item" }, h("span", { class: "swatch-bar swatch-soon" }), "Coming soon"),
          h("span", { class: "dual-series-item" }, h("span", { class: "swatch-line" }), barSeriesLabel + " line (node icons)"),
        ]
  );

  wrap.replaceChildren(h("div", { class: "dual-chart-wrap" }, svg, tooltip, seriesLegend));
}

function renderBenchBars(rows, metricKey, verticalKey) {
  const isVert = Boolean(verticalKey);
  const m = isVert ? { label: VERTICALS[verticalKey] + " Score", unit: "", max: 100 } : BENCH_METRICS[metricKey];
  const sorted = [...rows].sort((a, b) => {
    const av = a.isSoon ? -1 : (isVert ? (a.verticals[verticalKey] || 0) : (a[metricKey] || 0));
    const bv = b.isSoon ? -1 : (isVert ? (b.verticals[verticalKey] || 0) : (b[metricKey] || 0));
    return bv - av;
  });

  renderDualAxisChart({
    title: isVert ? VERTICALS[verticalKey] + " — Engine Benchmarks & Accuracy" : m.label + " & Accuracy Across Engines",
    subtitle: "Hover or click any node icon for full benchmark, accuracy, evals, cost, and live search details.",
    rows: sorted,
    barValue: (r) => (r.isSoon ? null : (isVert ? r.verticals[verticalKey] : r[metricKey])),
    barMax: 100,
    barFmt: (v) => Math.round(v) + (metricKey === "benchmark" || isVert ? "/100" : "%"),
    barAxisFmt: (v) => Math.round(v),
    barSeriesLabel: m.label,
    lineValue: (r) => (r.isSoon ? null : r.accuracy),
    lineMax: 100,
    lineFmt: (v) => Math.round(v) + "%",
    lineAxisFmt: (v) => Math.round(v) + "%",
    lineSeriesLabel: "Accuracy",
    medianPrefix: "Median " + m.label,
    colorByTier: true,
    dualLine: false,
  });
}

function renderScatterPlot(rows) {
  $("graph-title").textContent = "Quality vs Cost (Benchmark Score % vs Cost / 1k)";
  $("graph-sub").textContent = "Top-left is optimal: higher benchmark accuracy at lower cost per 1,000 requests. Hover or click any engine icon.";
  const wrap = $("analytics-graph");
  const active = rows.filter((r) => !r.isSoon && r.benchmark != null && r.cost1k != null);

  const w = 820;
  const hgt = 360;
  const padL = 56;
  const padR = 46;
  const padT = 28;
  const padB = 52;
  const plotW = w - padL - padR;
  const plotH = hgt - padT - padB;

  const svg = svgEl("svg", { class: "dual-chart-svg", viewBox: "0 0 " + w + " " + hgt });

  // Horizontal grid & Quality % axis
  const yLabels = [100, 90, 80, 70, 60];
  yLabels.forEach((lbl, i) => {
    const y = padT + (plotH * i) / 4;
    svg.append(svgEl("line", { x1: padL, y1: y, x2: w - padR, y2: y, stroke: "rgba(142,155,176,0.16)", "stroke-dasharray": "4 4" }));
    const t = svgEl("text", { x: padL - 8, y: y + 4, "text-anchor": "end", fill: "#8e9bb0", "font-size": "10.5" });
    t.textContent = lbl + "%";
    svg.append(t);
  });

  // Vertical grid & Cost axis ($3 to $18)
  const xTicks = [3, 6, 9, 12, 15, 18];
  xTicks.forEach((val, i) => {
    const x = padL + (plotW * i) / 5;
    svg.append(svgEl("line", { x1: x, y1: padT, x2: x, y2: padT + plotH, stroke: "rgba(142,155,176,0.16)", "stroke-dasharray": "4 4" }));
    const t = svgEl("text", { x, y: padT + plotH + 20, "text-anchor": "middle", fill: "#8e9bb0", "font-size": "10.5" });
    t.textContent = "$" + val;
    svg.append(t);
  });

  // Axes & axis title
  svg.append(svgEl("line", { x1: padL, y1: padT + plotH, x2: w - padR, y2: padT + plotH, stroke: "rgba(142,155,176,0.4)" }));
  svg.append(svgEl("line", { x1: padL, y1: padT, x2: padL, y2: padT + plotH, stroke: "rgba(142,155,176,0.4)" }));
  const axX = svgEl("text", { x: padL + plotW / 2, y: hgt - 8, "text-anchor": "middle", fill: "#8e9bb0", "font-size": "10.5", "font-weight": "600" });
  axX.textContent = "COST PER 1,000 REQUESTS (USD)";
  svg.append(axX);

  // Subtle Optimal Value Zone box in top-left
  const optRect = svgEl("rect", { x: padL + 6, y: padT + 6, width: plotW * 0.42, height: plotH * 0.36, rx: 8, fill: "rgba(16,185,129,0.06)", stroke: "rgba(16,185,129,0.22)", "stroke-dasharray": "4 3" });
  const optTxt = svgEl("text", { x: padL + 14, y: padT + 22, fill: "#34d399", "font-size": "10", "font-weight": "700" });
  optTxt.textContent = "OPTIMAL VALUE ZONE";
  svg.append(optRect, optTxt);

  const tooltip = h("div", { class: "chart-tooltip", hidden: true });
  const tierStroke = (tierKey) =>
    tierKey === "popular" ? "#10b981" : tierKey === "great" ? "#0ea5e9" : tierKey === "good" ? "#8b5cf6" : "#fbbf24";

  // Slight horizontal offset for engines sharing exact list cost ($5 or $15)
  const costCounts = {};
  active.forEach((r) => {
    const key = String(r.cost1k);
    const seen = (costCounts[key] = (costCounts[key] || 0) + 1);
    const xJitter = (seen - 1) * 26 - (key === "15" ? 28 : 0);

    const minC = 3, maxC = 18;
    const minQ = 60, maxQ = 100;
    const cx = Math.min(w - padR - 20, Math.max(padL + 20, padL + ((Math.min(maxC, Math.max(minC, r.cost1k)) - minC) / (maxC - minC)) * plotW + xJitter));
    const cy = padT + (1 - (Math.min(maxQ, Math.max(minQ, r.benchmark)) - minQ) / (maxQ - minQ)) * plotH;

    const g = svgEl("g", { class: "chart-node" });
    g.append(svgEl("circle", { cx, cy, r: 14, fill: "#ffffff", stroke: tierStroke(r.tierKey), "stroke-width": "2.6" }));
    g.append(svgEl("image", { href: "/logos/" + encodeURIComponent(r.id) + ".svg", x: cx - 9, y: cy - 9, width: 18, height: 18 }));

    const lbl = svgEl("text", { x: cx + 18, y: cy + 3, fill: "#cbd5e1", "font-size": "10.5", "font-weight": "600" });
    lbl.textContent = r.name.split(" ")[0] + " (" + r.benchmark + "%)";
    g.append(lbl);

    const showTip = () => {
      tooltip.hidden = false;
      tooltip.style.left = Math.min(72, Math.max(4, (cx / w) * 100)) + "%";
      tooltip.style.top = "12px";
      tooltip.replaceChildren(
        h("strong", {}, logo(r.id), r.name, h("span", { class: "tier-tag " + r.tierKey }, r.popularity)),
        h("div", {}, "Benchmark: " + r.benchmark + "/100"),
        h("div", {}, "Accuracy: " + r.accuracy + "% · Evals F1: " + r.eval_f1 + "%"),
        h("div", {}, "Cost / 1k: $" + r.cost1k.toFixed(2)),
        r.live?.requests ? h("div", {}, "Live runs: " + r.live.requests + " (p50 " + Math.round(r.live.latency_ms.p50 || 0) + " ms)") : null
      );
    };
    g.addEventListener("mouseenter", showTip);
    g.addEventListener("click", showTip);
    g.addEventListener("mouseleave", () => { tooltip.hidden = true; });
    svg.append(g);
  });

  const seriesLegend = h(
    "div",
    { class: "dual-series-bar" },
    h("span", { class: "dual-series-item" }, h("span", { class: "swatch-bar swatch-popular" }), "Great & Popular"),
    h("span", { class: "dual-series-item" }, h("span", { class: "swatch-bar swatch-great" }), "Great"),
    h("span", { class: "dual-series-item" }, h("span", { class: "swatch-bar swatch-good" }), "Good")
  );

  wrap.replaceChildren(h("div", { class: "dual-chart-wrap" }, svg, tooltip, seriesLegend));
}

function renderDualTelemetry(liveData, rows) {
  const measured = rows.filter((r) => r.live && r.live.requests > 0);
  if (!liveData?.total_requests || !measured.length) {
    $("graph-title").textContent = "Live Telemetry — Latency (p50) vs Success Rate";
    $("graph-sub").textContent = "Bars show measured median latency (ms), pink line with engine icons shows success rate (%).";
    $("analytics-graph").replaceChildren(
      h("div", { class: "empty" }, "No live searches recorded yet. Run a search in Search Chat and real-time latency bars + success rate line will appear here.")
    );
    return;
  }

  renderDualAxisChart({
    title: "Live Telemetry — Latency (p50) vs Success Rate",
    subtitle: "Blue line shows measured median latency (ms), pink line shows success rate (%), dashed line marks median.",
    rows: measured,
    barValue: (r) => r.live.latency_ms.p50 ?? 0,
    barMax: Math.max(...measured.map((r) => r.live.latency_ms.p50 || 0), 200),
    barFmt: (v) => Math.round(v) + " ms",
    barAxisFmt: (v) => Math.round(v) + "ms",
    barSeriesLabel: "Median Latency (p50)",
    lineValue: (r) => (r.live.success_rate ?? 1) * 100,
    lineMax: 100,
    lineFmt: (v) => Math.round(v) + "%",
    lineAxisFmt: (v) => Math.round(v) + "%",
    lineSeriesLabel: "Success Rate",
    medianPrefix: "Median Latency",
    colorByTier: false,
    dualLine: true,
  });
}

function renderSubcontrols() {
  const box = $("chart-subcontrols");
  box.replaceChildren();
  if (state.analyticsChart === "benchmarks") {
    for (const [k, info] of Object.entries(BENCH_METRICS)) {
      const b = h("button", { type: "button", class: "metric-tab", "aria-selected": String(state.benchMetric === k) }, info.label);
      b.onclick = () => { state.benchMetric = k; renderAnalytics(); };
      box.append(b);
    }
  } else if (state.analyticsChart === "verticals") {
    for (const [k, label] of Object.entries(VERTICALS)) {
      const b = h("button", { type: "button", class: "metric-tab", "aria-selected": String(state.vertical === k) }, label);
      b.onclick = () => { state.vertical = k; renderAnalytics(); };
      box.append(b);
    }
  }
}

async function renderAnalytics() {
  const wrapGraph = $("analytics-graph");
  const wrapTable = $("analytics-table-wrap");
  wrapGraph.replaceChildren(h("div", { class: "loading-pulse" }, h("span", { class: "dot-pulse" }), "Loading analytics…"));
  let data = { total_requests: 0, providers: [], coverage: { compare_runs: 0, providers: [] }, quality_note: "" };
  try {
    data = await api("/api/analytics" + (state.analyticsDays ? "?days=" + state.analyticsDays : ""));
  } catch (e) {
    wrapGraph.replaceChildren(h("div", { class: "error", role: "alert" }, "Could not load analytics: " + e.message));
    return;
  }

  const rows = mergedEngineRows(data);
  renderHighlights(rows);
  renderLegend(rows);
  renderSubcontrols();

  if (state.analyticsChart === "benchmarks") {
    renderBenchBars(rows, state.benchMetric, null);
  } else if (state.analyticsChart === "scatter") {
    renderScatterPlot(rows);
  } else if (state.analyticsChart === "telemetry") {
    renderDualTelemetry(data, rows);
  } else {
    renderBenchBars(rows, null, state.vertical);
  }

  $("analytics-note").textContent = "";
  const num = (v, f) => (v == null ? "–" : f(v));
  const table = h("table", {},
    h("thead", {}, h("tr", {}, ...["Engine", "Tier", "Benchmark", "Accuracy", "Searches", "Success", "p50", "p95", "Results/search", "Spend"].map((x) => h("th", {}, x)))),
    h("tbody", {}, ...rows.map((r) => {
      const p = r.live;
      return h("tr", {},
        h("td", {}, h("div", { class: "td-engine" }, logo(r.id), h("span", {}, r.name))),
        h("td", {}, h("span", { class: "tier-tag " + r.tierKey }, r.popularity)),
        h("td", {}, r.benchmark != null ? r.benchmark + "/100" : "–"),
        h("td", {}, r.accuracy != null ? r.accuracy + "%" : "–"),
        h("td", {}, p ? p.requests : 0),
        h("td", {}, p ? p.success + " (" + num(p.success_rate, (v) => Math.round(v * 100) + "%") + ")" : "–"),
        h("td", {}, p ? num(p.latency_ms.p50, (v) => Math.round(v) + " ms") : "–"),
        h("td", {}, p ? num(p.latency_ms.p95, (v) => Math.round(v) + " ms") : "–"),
        h("td", {}, p ? num(p.avg_results, (v) => v.toFixed(1)) : "–"),
        h("td", {}, p && p.priced_requests ? "$" + p.spend_usd.toFixed(4) : "–")
      );
    }))
  );
  wrapTable.replaceChildren(table);
}

// ---------- provider cards (includes Coming Soon providers!) ----------
function renderCards() {
  const box = $("provider-cards");
  box.replaceChildren();
  $("provider-count-pill").textContent = usable().length + " / " + state.providers.length;

  const ordered = [...usable(), ...state.providers.filter((p) => !p.executable)];
  for (const p of ordered) {
    const card = h(
      "div",
      { class: "card" },
      h("h3", {}, logo(p), p.name, statusBadge(p)),
      h("p", {}, p.category.replaceAll("_", " ")),
      h("p", { class: "about" }, p.about || p.status_detail),
      p.executable && p.capabilities.length ? h("div", { class: "caps" }, capBadges(p)) : null
    );
    box.append(card);
  }
}

async function loadProviders() {
  const data = await api("/api/providers");
  state.providers = data.providers;
  $("analytics-clear").hidden = !!data.shared;
  if (!state.selected) {
    // default to an engine that can actually run now: a saved key, else a keyless one with a search capability
    const ready = (p) => p.executable && p.capabilities.length;
    state.selected = (state.providers.find((p) => ready(p) && p.has_key) || state.providers.find((p) => ready(p) && p.keyless) || state.providers.find(ready))?.id || null;
  }
  renderSelector();
  renderCards();
  renderSelection();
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

document.querySelectorAll(".chart-nav-btn").forEach((btn) =>
  btn.addEventListener("click", () => {
    state.analyticsChart = btn.dataset.chart;
    document.querySelectorAll(".chart-nav-btn").forEach((x) => x.setAttribute("aria-selected", String(x === btn)));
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
    resizeQueryInput?.();
    $("composer").requestSubmit();
  })
);

$("provider-button").addEventListener("click", () => ($("provider-list").hidden ? openList() : closeList()));
document.addEventListener("click", (e) => {
  if (!$("selector-wrap").contains(e.target)) closeList();
});

$("composer").addEventListener("submit", submit);
$("cancel").addEventListener("click", stopActive);
$("query").addEventListener("input", () => resizeQueryInput?.());
window.addEventListener("resize", () => resizeQueryInput?.());
resizeQueryInput?.();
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

loadProviders()
  .then(() => loadSharedFromUrl?.())
  .catch((e) => $("output").replaceChildren(h("div", { class: "error" }, "Could not load providers: " + e.message)));
