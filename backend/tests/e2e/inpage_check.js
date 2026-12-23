// In-page UI check for the local console, run against a live server in DEMO mode.
// Evaluated as an expression by tests/e2e/run_ui_check.sh (agent-browser `eval`).
(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const out = { checks: [], errors: [] };
  const ok = (name, cond, extra) => out.checks.push({ name, pass: !!cond, extra });
  window.addEventListener('error', (e) => out.errors.push(e.message));
  const $ = (s) => document.querySelector(s), $$ = (s) => [...document.querySelectorAll(s)];
  const waitFor = async (fn, ms = 20000) => { const t = Date.now(); while (Date.now() - t < ms) { if (fn()) return true; await sleep(100); } return false; };
  await waitFor(() => $$('#provider-list li').length);

  // Wrap fetch once: record requests, and inject hostile content into one real search response.
  const sent = [];
  const orig = window.fetch;
  window.fetch = async (u, o) => {
    if (o && o.body) sent.push({ u, body: JSON.parse(o.body) });
    const r = await orig(u, o);
    if (u === '/api/search') {
      const d = await r.json();
      d.results[0].title = '<img src=x onerror=window.__xss=1>Evil title';
      d.results[0].snippet = '<script>window.__xss=2</script> snippet';
      d.results[1].url = 'javascript:window.__xss=3';
      return new Response(JSON.stringify(d), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }
    return r;
  };
  const visible = (el) => !!el && el.offsetParent !== null && getComputedStyle(el).visibility !== 'hidden'; // actually rendered
  const submit = () => $('#composer').requestSubmit();
  const setQuery = (v) => { $('#query').value = v; };

  ok('demo banner visible', visible($('#demo-banner')));
  ok('single mode: compare checkboxes are NOT rendered', !visible($('#compare-picks')));
  ok('single mode: AI-answer toggle NOT rendered for Brave', !visible($('#answer-wrap')));
  ok('single mode: provider selector rendered', visible($('#provider-button')));
  ok('11 providers listed', $$('#provider-list li').length === 11);
  ok('7 providers disabled (restricted/planned)', $$('#provider-list li[aria-disabled=true]').length === 7);
  ok('default selection is Brave', $('#sel-name').textContent === 'Brave Search');
  ok('no provider claims Available in demo', $$('.badge.s-available').length === 0);
  ok('Google shows its real restriction', $('#provider-list li[data-id=google]').textContent.includes('closed to new customers'));
  $('#provider-button').click();
  ok('dropdown opens + aria-expanded', visible($('#provider-list')) && $('#provider-button').getAttribute('aria-expanded') === 'true');
  $('#provider-list li[data-id=google]').click();
  ok('restricted provider cannot be selected', $('#sel-name').textContent === 'Brave Search');
  $('#provider-list li[data-id=exa]').click();
  ok('Exa selectable and closes the list', $('#sel-name').textContent === 'Exa' && !visible($('#provider-list')));
  ok('Exa: freshness filter rendered, AI-answer toggle not rendered', !visible($('#answer-wrap')) && visible($('#freshness')));
  $('#provider-button').click();
  $('#provider-list li[data-id=tavily]').click();
  ok('Tavily: AI answer toggle rendered', visible($('#answer-wrap')));
  $('#provider-button').click();
  $('#provider-list li[data-id=brave]').click();
  ok('Brave: freshness rendered, AI answer not', visible($('#freshness')) && !visible($('#answer-wrap')));

  setQuery('agent frameworks'); $('#freshness').value = 'week'; submit();
  ok('single search renders results', await waitFor(() => $$('.result').length > 0));
  const s = (sent.find((x) => x.u === '/api/search') || {}).body || {};
  ok('request carries provider + filters', s.provider === 'brave' && s.freshness === 'week' && s.query === 'agent frameworks', JSON.stringify(s));
  ok('6 result cards', $$('.result').length === 6);
  ok('DEMO DATA badge shown', $$('.meta .badge.demo').length >= 1);
  ok('hostile title rendered as literal text', $$('.result h3')[0].textContent.includes('<img src=x onerror'));
  ok('no injected elements', $$('.result img, .result script').length === 0);
  ok('xss payloads never executed', window.__xss === undefined);
  ok('javascript: URL is not a link', $$('.result')[1].querySelectorAll('h3 a').length === 0);
  ok('web links are noopener noreferrer', $$('.result')[2].querySelector('h3 a').rel === 'noopener noreferrer');
  ok('cost labelled as list-price estimate', $('.meta').textContent.includes('list-price estimate'));

  $('[data-mode=compare]').click();
  ok('compare mode: single selector not rendered, picks rendered', !visible($('#selector-wrap')) && visible($('#compare-picks')));
  submit();
  ok('needs two providers', await waitFor(() => $('.error') && $('.error').textContent.includes('at least two')));
  for (const id of ['brave', 'exa', 'tavily']) { const cb = $(`#compare-picks input[value=${id}]`); cb.checked = true; cb.dispatchEvent(new Event('change')); }
  setQuery('agent frameworks simulate-error:exa'); submit();
  ok('compare renders table', await waitFor(() => $('table')));
  ok('compare sends 3 providers', ((sent.find((x) => x.u === '/api/compare') || {}).body || { providers: [] }).providers.length === 3);
  ok('table row per provider', $$('tbody tr').length === 3);
  ok('failed provider is an alert; the others still show results', $$('.columns .error[role=alert]').length === 1 && $$('.columns .result').length > 0);
  ok('stats show shared sources and duplicate %', $('.meta').textContent.includes('shared by 2+ providers') && $('.meta').textContent.includes('duplicate'));
  ok('no credential text anywhere on the page', !document.body.textContent.includes('demo-not-a-real-key'));
  $$('button').find((b) => b.textContent === 'Consolidated').click();
  ok('consolidated view notes order is not a provider ranking', document.body.textContent.includes('not any provider'));

  $('[data-mode=recommend]').click();
  setQuery('Find recent research papers about multi-agent AI frameworks'); submit();
  ok('recommend renders', await waitFor(() => $('#output').textContent.includes('Intent')));
  const rec = $('#output').textContent;
  ok('recommend: academic intent, Exa, reasons', rec.includes('academic research') && rec.includes('Exa') && rec.includes('semantic search'));
  ok('recommend: states it never auto-runs', rec.includes('never run automatically'));
  ok('recommend sent only the query', JSON.stringify(sent[sent.length - 1].body) === JSON.stringify({ query: 'Find recent research papers about multi-agent AI frameworks' }));
  ok('provider cards render for all 11', $$('#provider-cards .card').length === 11);

  // leave the compare view on screen for the screenshot
  $('[data-mode=compare]').click(); setQuery('agent frameworks simulate-error:exa'); submit(); await waitFor(() => $('table'));
  ok('no horizontal overflow at current width', document.documentElement.scrollWidth <= window.innerWidth);
  out.failed = out.checks.filter((c) => !c.pass);
  out.summary = `${out.checks.length} checks, ${out.failed.length} failed, ${out.errors.length} page errors`;
  return JSON.stringify(out);
})()
