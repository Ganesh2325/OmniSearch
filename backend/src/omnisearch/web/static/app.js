"use strict";
// Provider data is untrusted. Everything is inserted as text nodes via h(); markup is never parsed.

const STATUS_LABEL = {
  available: "Available", api_key_required: "API key required", integration_restricted: "Integration restricted",
  limited_capability: "Limited capability", partner_integration_required: "Partner integration required",
  coming_soon: "Coming soon", temporarily_unavailable: "Temporarily unavailable",
};
const CAP_LABEL = {
  raw_web_results: "Raw results", semantic_search: "Semantic", grounded_ai_answer: "AI answer", content_extraction: "Extraction",
  website_crawling: "Crawl", news_search: "News", domain_filtering: "Domain filter", freshness_filtering: "Freshness",
  pagination: "Pagination", region_filtering: "Region", language_filtering: "Language", page_excerpts: "Excerpts",
};
const state = { providers: [], demo: false, mode: "single", selected: null, picks: new Set(), controller: null };
const $ = (id) => document.getElementById(id);

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v; else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
}
function safeHref(url) {
  try { const u = new URL(url); return u.protocol === "https:" || u.protocol === "http:" ? u.href : null; } catch { return null; }
}
const byId = (id) => state.providers.find((p) => p.id === id);
const logo = (p) => h("span", { class: "logo", "aria-hidden": "true" }, p.name.slice(0, 1));
const statusBadge = (p) => state.demo && p.executable
  ? h("span", { class: "badge demo" }, "Demo data")
  : h("span", { class: "badge s-" + p.status }, STATUS_LABEL[p.status] || p.status);
function capBadges(p) {
  const caps = p.capabilities.map((c) => h("span", { class: "badge" }, CAP_LABEL[c] || c));
  if (!p.capabilities.length) caps.push(h("span", { class: "badge" }, "No search capability"));
  return caps;
}

async function api(path, body, signal) {
  const opts = body === undefined ? { signal } : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal };
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({ error: "Unexpected response" }));
  if (!res.ok) throw new Error(data.error || "Request failed (" + res.status + ")");
  return data;
}

// ---------- provider selector ----------
function renderSelector() {
  const list = $("provider-list");
  list.replaceChildren();
  for (const p of state.providers) {
    const li = h("li", { role: "option", tabindex: p.executable ? "0" : "-1", "aria-disabled": String(!p.executable), "aria-selected": String(state.selected === p.id), "data-id": p.id },
      logo(p),
      h("div", { class: "opt-main" }, h("strong", {}, p.name), h("span", { class: "badge" }, p.category.replaceAll("_", " ")), statusBadge(p)),
      h("div", { class: "opt-desc" }, p.executable ? p.description : p.status_detail),
      h("div", { class: "caps" }, capBadges(p)),
    );
    const choose = () => { if (!p.executable) return; state.selected = p.id; closeList(); renderSelection(); };
    li.addEventListener("click", choose);
    li.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choose(); }
      if (e.key === "ArrowDown") { e.preventDefault(); (li.nextElementSibling || li).focus(); }
      if (e.key === "ArrowUp") { e.preventDefault(); (li.previousElementSibling || li).focus(); }
      if (e.key === "Escape") { closeList(); $("provider-button").focus(); }
    });
    list.append(li);
  }
}
function openList() { $("provider-list").hidden = false; $("provider-list").scrollTop = 0; $("provider-button").setAttribute("aria-expanded", "true"); (document.querySelector('#provider-list li[tabindex="0"]') || {}).focus?.({ preventScroll: true }); }
function closeList() { $("provider-list").hidden = true; $("provider-button").setAttribute("aria-expanded", "false"); }
function renderSelection() {
  const p = byId(state.selected);
  $("sel-name").textContent = p ? p.name : "Choose provider";
  $("sel-logo").textContent = p ? p.name.slice(0, 1) : "?";
  document.querySelectorAll("#provider-list li").forEach((li) => li.setAttribute("aria-selected", String(li.dataset.id === state.selected)));
  renderControls();
}

// ---------- controls: only filters the provider supports ----------
function activeProviders() { return state.mode === "compare" ? [...state.picks].map(byId).filter(Boolean) : [byId(state.selected)].filter(Boolean); }
function renderControls() {
  const act = activeProviders();
  const filters = $("filters");
  filters.replaceChildren();
  if (state.mode !== "recommend" && act.length && act.every((p) => p.supported_filters.includes("freshness"))) {
    const sel = h("select", { id: "freshness", "aria-label": "Freshness" }, h("option", { value: "" }, "Any time"),
      ...["day", "week", "month", "year"].map((v) => h("option", { value: v }, "Past " + v)));
    filters.append(sel);
  }
  if (state.mode !== "recommend") {
    filters.append(h("select", { id: "max-results", "aria-label": "Results per provider" }, ...[5, 10, 20].map((n) => h("option", { value: n, selected: n === 10 }, n + " results"))));
  }
  $("answer-wrap").hidden = !(state.mode !== "recommend" && act.length && act.some((p) => p.supports_answer));
  $("compare-picks").hidden = state.mode !== "compare";
  $("selector-wrap").hidden = state.mode !== "single";
  $("go").textContent = state.mode === "recommend" ? "Recommend" : state.mode === "compare" ? "Compare" : "Search";
}
function renderPicks() {
  const box = $("compare-picks");
  box.replaceChildren();
  for (const p of state.providers.filter((x) => x.executable)) {
    const cb = h("input", { type: "checkbox", value: p.id, checked: state.picks.has(p.id) });
    cb.addEventListener("change", () => { cb.checked ? state.picks.add(p.id) : state.picks.delete(p.id); renderControls(); });
    box.append(h("label", {}, cb, p.name));
  }
}

// ---------- rendering results ----------
function resultCard(r, provider) {
  const href = safeHref(r.url);
  const title = href ? h("a", { href, target: "_blank", rel: "noopener noreferrer" }, r.title) : h("span", {}, r.title);
  return h("article", { class: "result" },
    h("div", { class: "dom" }, h("span", { class: "rank" }, "#" + r.rank), " ", r.source_domain || r.display_url || "", provider ? " · " + provider : "", r.published_at ? " · " + r.published_at : ""),
    h("h3", {}, title),
    r.snippet ? h("p", {}, r.snippet) : null,
    ...r.highlights.slice(0, 2).map((x) => h("div", { class: "hl" }, x)),
    h("div", { class: "dom" }, r.display_url || r.url),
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
  const meta = h("div", { class: "meta" }, h("strong", {}, p ? p.name : resp.provider), h("span", {}, resp.status),
    h("span", {}, resp.metrics.latency_ms + " ms"), h("span", {}, resp.results.length + " results"), h("span", {}, costText(resp.cost)),
    resp.is_demo ? h("span", { class: "badge demo" }, "DEMO DATA") : null,
    resp.usage.credits != null ? h("span", {}, resp.usage.credits + (resp.usage.credits === 1 ? " credit" : " credits")) : null,
    resp.metrics.attempts > 1 ? h("span", {}, resp.metrics.attempts + " attempts") : null);
  wrap.append(meta);
  if (resp.status !== "success") { wrap.append(h("div", { class: "error", role: "alert" }, (STATUS_LABEL[resp.error_kind] || resp.error_kind || "Error") + ": " + resp.error_message)); return wrap; }
  if (resp.answer) wrap.append(h("div", { class: "answer" }, h("b", {}, "AI-generated answer (" + (resp.answer.generated_by || "provider") + ")"), h("p", {}, resp.answer.text), h("small", {}, "Original results are listed below.")));
  if (!resp.results.length) wrap.append(h("div", { class: "empty" }, "No results returned."));
  resp.results.forEach((r) => wrap.append(resultCard(r)));
  return wrap;
}
function renderSingle(resp) { $("output").replaceChildren(providerBlock(resp)); }
function renderCompare(data) {
  const out = $("output");
  const c = data.comparison;
  const sum = h("table", {}, h("thead", {}, h("tr", {}, ...["Provider", "Status", "Results", "Unique", "Shared", "Domain diversity", "Latency", "Cost"].map((x) => h("th", {}, x)))),
    h("tbody", {}, ...c.providers.map((p) => {
      const r = data.responses.find((x) => x.provider === p.provider);
      return h("tr", {}, h("td", {}, byId(p.provider)?.name || p.provider), h("td", {}, p.status), h("td", {}, p.result_count), h("td", {}, p.unique_sources), h("td", {}, p.shared_sources),
        h("td", {}, p.domain_diversity), h("td", {}, p.latency_ms + " ms"), h("td", {}, costText(r.cost)));
    })));
  const stats = h("div", { class: "meta" }, h("span", {}, c.total_results + " results"), h("span", {}, c.distinct_sources + " distinct sources"), h("span", {}, c.common_sources + " shared by 2+ providers"),
    h("span", {}, c.duplicate_percentage + "% duplicate"), ...c.overlap.map((o) => h("span", {}, o.a + " vs " + o.b + " overlap " + Math.round(o.jaccard * 100) + "%")),
    data.responses.some((r) => r.is_demo) ? h("span", { class: "badge demo" }, "DEMO DATA") : null);
  const side = h("div", { class: "columns" }, ...data.responses.map(providerBlock));
  const merged = h("div", { hidden: true }, h("p", { class: "meta" }, c.merged_note),
    ...c.merged.map((m) => h("article", { class: "result" }, h("div", { class: "dom" }, m.providers.map((p) => p + " #" + m.ranks[p]).join(" · ")), h("h3", {}, (() => { const href = safeHref(m.url); return href ? h("a", { href, target: "_blank", rel: "noopener noreferrer" }, m.title) : m.title; })()), m.snippet ? h("p", {}, m.snippet) : null, h("div", { class: "dom" }, m.url))));
  const b1 = h("button", { type: "button", "aria-pressed": "true" }, "Side by side");
  const b2 = h("button", { type: "button", "aria-pressed": "false" }, "Consolidated");
  b1.onclick = () => { side.hidden = false; merged.hidden = true; b1.setAttribute("aria-pressed", "true"); b2.setAttribute("aria-pressed", "false"); };
  b2.onclick = () => { side.hidden = true; merged.hidden = false; b2.setAttribute("aria-pressed", "true"); b1.setAttribute("aria-pressed", "false"); };
  out.replaceChildren(stats, sum, h("div", { class: "view-toggle" }, b1, b2), side, merged);
}
function renderRecommend(d) {
  const rows = (items, title) => items.length ? [h("h3", {}, title), ...items.map((r) => h("article", { class: "result" }, h("strong", {}, byId(r.provider)?.name || r.provider), " score " + r.score, h("ul", {}, ...r.reasons.map((x) => h("li", {}, x)))))] : [];
  $("output").replaceChildren(
    h("div", { class: "meta" }, h("span", {}, "Intent: " + d.intent.name.replaceAll("_", " ")), h("span", {}, "confidence " + d.intent.confidence), h("span", {}, "source: " + d.intent.source),
      d.intent.signals.length ? h("span", {}, "signals: " + d.intent.signals.join(", ")) : null, d.demo ? h("span", { class: "badge demo" }, "demo: all providers treated as connected") : null),
    ...rows(d.recommended, "Recommended (connected)"), ...rows(d.suitable_but_unavailable, "Suitable but not connected"),
    d.recommended.length || d.suitable_but_unavailable.length ? null : h("div", { class: "empty" }, "No provider fits this query."),
    h("p", { class: "meta" }, d.note));
}

// ---------- provider cards ----------
function renderCards() {
  const box = $("provider-cards");
  box.replaceChildren();
  for (const p of state.providers) {
    const card = h("div", { class: "card" }, h("h3", {}, logo(p), p.name, statusBadge(p)),
      h("p", {}, p.category.replaceAll("_", " ")), h("p", {}, p.executable ? p.description : p.status_detail), h("div", { class: "caps" }, capBadges(p)),
      p.rate_limit_note ? h("p", {}, p.rate_limit_note) : null);
    if (p.executable) {
      const out = h("p", { role: "status" }, "");
      const btn = h("button", { type: "button" }, "Test connection");
      btn.onclick = async () => {
        btn.disabled = true; out.textContent = "Testing…";
        try { const r = await api("/api/providers/test", { provider: p.id }); out.textContent = r.message; await loadProviders(); } catch (e) { out.textContent = e.message; }
        btn.disabled = false;
      };
      card.append(btn, out);
    }
    card.append(h("p", {}, h("a", { href: safeHref(p.docs_url) || "#", target: "_blank", rel: "noopener noreferrer" }, "Documentation")));
    box.append(card);
  }
}

// ---------- actions ----------
async function submit(e) {
  e.preventDefault();
  const query = $("query").value.trim();
  if (!query) return;
  const out = $("output");
  state.controller?.abort();
  state.controller = new AbortController();
  $("go").disabled = true; $("cancel").hidden = false;
  out.replaceChildren(h("div", { class: "loading" }, "Searching…"));
  const body = { query, max_results: Number($("max-results")?.value || 10), freshness: $("freshness")?.value || null, include_answer: !$("answer-wrap").hidden && $("include-answer").checked };
  try {
    if (state.mode === "single") {
      if (!state.selected) throw new Error("Choose a search provider first");
      renderSingle(await api("/api/search", { ...body, provider: state.selected }, state.controller.signal));
    } else if (state.mode === "compare") {
      if (state.picks.size < 2) throw new Error("Select at least two providers to compare");
      renderCompare(await api("/api/compare", { ...body, providers: [...state.picks] }, state.controller.signal));
    } else {
      renderRecommend(await api("/api/recommend", { query }, state.controller.signal));
    }
  } catch (err) {
    out.replaceChildren(err.name === "AbortError" ? h("div", { class: "empty" }, "Search cancelled.") : h("div", { class: "error", role: "alert" }, err.message,
      " ", h("button", { type: "button", id: "retry" }, "Retry")));
    document.getElementById("retry")?.addEventListener("click", () => $("composer").requestSubmit());
  } finally { $("go").disabled = false; $("cancel").hidden = true; }
}
async function loadProviders() {
  const data = await api("/api/providers");
  state.providers = data.providers; state.demo = data.demo;
  $("demo-banner").hidden = !data.demo;
  if (!state.selected) state.selected = (state.providers.find((p) => p.executable && p.has_key) || state.providers.find((p) => p.executable))?.id || null;
  renderSelector(); renderPicks(); renderCards(); renderSelection();
}

document.querySelectorAll(".modes button").forEach((b) => b.addEventListener("click", () => {
  state.mode = b.dataset.mode;
  document.querySelectorAll(".modes button").forEach((x) => x.setAttribute("aria-selected", String(x === b)));
  $("output").replaceChildren(); renderControls();
}));
$("provider-button").addEventListener("click", () => ($("provider-list").hidden ? openList() : closeList()));
document.addEventListener("click", (e) => { if (!$("selector-wrap").contains(e.target)) closeList(); });
$("composer").addEventListener("submit", submit);
$("cancel").addEventListener("click", () => state.controller?.abort());
$("query").addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") $("composer").requestSubmit(); });
loadProviders().catch((e) => $("output").replaceChildren(h("div", { class: "error" }, "Could not load providers: " + e.message)));
