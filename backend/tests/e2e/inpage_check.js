// In-page UI check for the console. Runs against the real server, which talks to a loopback MCP server
// (tests/e2e/fake_mcp_http.py). Evaluated as one expression by run_ui_check.sh.
(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const out = { checks: [], errors: [] };
  const ok = (name, cond, extra) => out.checks.push({ name, pass: !!cond, extra });
  window.addEventListener('error', (e) => out.errors.push(e.message));
  window.confirm = () => true;
  const $ = (s) => document.querySelector(s), $$ = (s) => [...document.querySelectorAll(s)];
  const visible = (el) => !!el && el.offsetParent !== null && getComputedStyle(el).visibility !== 'hidden';
  const waitFor = async (fn, ms = 20000) => { const t = Date.now(); while (Date.now() - t < ms) { if (fn()) return true; await sleep(100); } return false; };
  const text = () => document.body.innerText;
  await waitFor(() => $$('#provider-list li').length);

  const choose = async (id) => { $('#provider-button').click(); $(`#provider-list li[data-id=${id}]`).click(); await sleep(50); };
  const search = async (q, done) => {
    const before = $$('.chat-turn').length;
    $('#query').value = q; $('#composer').requestSubmit();
    return waitFor(() => $$('.chat-turn').length > before && !$('.loading-pulse') && (done ? done() : true));
  };
  const lastTurn = () => $$('.chat-turn')[$$('.chat-turn').length - 1];

  // ---- nothing demo-like anywhere
  const html = document.documentElement.outerHTML.toLowerCase();
  ok('no demo wording or banner anywhere in the page', !/demo|canned|simulate-error/.test(html.replace(/demonstrat/g, '')) && !$('.banner'));

  // ---- provider selector reflects real capability
  ok('11 providers listed', $$('#provider-list li').length === 11);
  ok('3 unavailable providers are disabled (bing, xai, openai)', $$('#provider-list li[aria-disabled=true]').length === 3);
  ok('Bing explains why it cannot be used', $('#provider-list li[data-id=bing]').textContent.includes('retired'));
  ok('keyless MCP providers start as "Not verified yet", never Available', $('#provider-list li[data-id=exa]').textContent.includes('Not verified yet') && $$('.badge.s-available').length === 0);
  ok('every provider row shows an official logo image', $$('#provider-list li img').length === 11 && $$('#provider-list li img').every((i) => i.getAttribute('src').startsWith('/logos/')));
  $('#provider-button').click();
  ok('dropdown opens', visible($('#provider-list')) && $('#provider-button').getAttribute('aria-expanded') === 'true');
  $('#provider-list li[data-id=bing]').click();
  ok('a disabled provider cannot be selected', $('#sel-name').textContent !== 'Microsoft Bing');
  await choose('exa');
  ok('selecting Exa updates the composer', $('#sel-name').textContent === 'Exa' && !visible($('#provider-list')));

  // ---- real search through the selected provider's MCP server
  ok('Exa search returns results', await search('agent frameworks', () => $$('.result').length > 0));
  let turn = lastTurn();
  ok('3 result cards with ranks 1-3', turn.querySelectorAll('.result').length === 3 && turn.querySelector('.rank').textContent === '#1');
  ok('first result URL is the provider-returned one', turn.querySelector('.result h3 a').href === 'https://arxiv.org/abs/2501.00001');
  ok('result shows provider date and snippet text', turn.textContent.includes('2025-02-01') && turn.textContent.includes('orchestration patterns'));
  ok('free keyless calls are labelled free tier, not as a price estimate', turn.textContent.includes('free tier') && !turn.textContent.includes('list-price estimate'));
  ok('the response says it came through MCP and which tool', turn.textContent.includes('via MCP · web_search_exa'));
  ok('links open safely', turn.querySelector('.result h3 a').rel === 'noopener noreferrer' && turn.querySelector('.result h3 a').target === '_blank');
  ok('hostile markup in results is plain text, nothing executed', !turn.querySelector('.result img, .result script') && window.__xss === undefined);
  ok('no fabricated demo or AI summary is added to the listing', !/demo|ai-generated/i.test(turn.textContent));
  ok('Exa becomes Available after a real successful call', await waitFor(() => $('#provider-list li[data-id=exa]').textContent.includes('Available')));

  // ---- provider error is shown, not hidden
  ok('a tool error is shown as an alert with a retry button', await search('fail-exa please', () => $('.error')));
  ok('the error names the problem', lastTurn().textContent.toLowerCase().includes('rate limit') || $('.error').textContent.toLowerCase().includes('rate limit'));
  ok('a failed provider response offers Retry', !!lastTurn().querySelector('.retry-btn'));

  // ---- a different provider (SSE reply, markdown output)
  await choose('parallel');
  ok('Parallel search returns results from its own server', await search('agent frameworks', () => lastTurn().querySelectorAll('.result').length === 2));
  ok('Parallel results are the markdown links the server returned', lastTurn().querySelector('.result h3 a').href === 'https://docs.example.org/agents' && lastTurn().textContent.includes('neutral comparison'));

  // ---- genuine empty result
  await choose('firecrawl');
  ok('Firecrawl "no results" is shown as an empty result, not an error', await search('zzzz', () => lastTurn().textContent.includes('No results returned')) && !lastTurn().querySelector('.error'));

  // ---- provider that needs a key and has none
  await choose('brave');
  ok('a keyed provider without a key explains the missing key', await search('anything', () => lastTurn().querySelector('.error')) && /api key/i.test(lastTurn().textContent));

  // ---- third-party gateway engines
  for (const [id, label] of [['google', 'Google Search'], ['duckduckgo', 'DuckDuckGo']]) {
    await choose(id);
    ok(label + ': composer discloses the third-party host before searching', $('#privacy').textContent.includes('third-party service') && $('#privacy').textContent.includes('127.0.0.1'));
    ok(label + ': search returns the gateway result', await search('agent frameworks', () => lastTurn().querySelector('.result')));
    ok(label + ': result link and third-party label', lastTurn().querySelector('.result h3 a').href === 'https://one.example/' + id && lastTurn().textContent.includes('third party'));
  }

  // ---- the Yahoo pin offers no search tool
  await choose('yahoo');
  ok('Yahoo explains its server has no web-search tool', await search('private words', () => lastTurn().querySelector('.error')) && lastTurn().textContent.includes('check_ip'));
  ok('Yahoo shows no results and drops to Limited capability', !lastTurn().querySelector('.result') && await waitFor(() => $('#provider-list li[data-id=yahoo]').textContent.includes('Limited capability')));

  // ---- analytics are measured, not invented
  $('#nav-analytics').click();
  ok('analytics table built from the searches just run', await waitFor(() => $('#analytics-table-wrap table')));
  const rows = $$('#analytics-table-wrap tbody tr').map((r) => r.innerText.replace(/\s+/g, ' '));
  const exaRow = rows.find((r) => r.startsWith('Exa')) || '';
  ok('Exa row counts 2 searches (1 succeeded, 1 rate-limited error)', /^Exa\s+2\s+1 \(50%\)\s+1/.test(exaRow), exaRow);
  ok('Parallel and Firecrawl rows exist, Brave (skipped, never called) does not', rows.some((r) => r.startsWith('Parallel')) && rows.some((r) => r.startsWith('Firecrawl')) && !rows.some((r) => r.startsWith('Brave')), JSON.stringify(rows));
  ok('no stray "null" text rendered in analytics', !/\bnull\b/.test($('#analytics-view').innerText));
  ok('graph bars are drawn with sample counts', $$('#analytics-graph .graph-row').length >= 2 && $('#analytics-graph').textContent.includes('n=2'));
  $('.metric-tab[data-metric=success_rate]').click();
  await sleep(500);
  ok('metric tabs switch the graph', $('#graph-title').textContent === 'Success rate' && $('#analytics-graph').textContent.includes('50%'));
  ok('the page says quality scores need human-reviewed judgments', $('#analytics-note').textContent.includes('human-reviewed'));
  ok('analytics view has no tier labels', $$('#analytics-view .tier-tag, #analytics-view .podium-card').length === 0);

  // ---- providers tab
  $('#nav-providers').click();
  ok('11 provider cards', $$('#provider-cards .card').length === 11);
  const exaCard = $$('#provider-cards .card').find((c) => c.querySelector('h3').textContent.includes('Exa'));
  ok('Exa card shows MCP host, keyless, and its verified status', exaCard.textContent.includes('Connects through MCP at 127.0.0.1') && exaCard.textContent.includes('no key needed') && exaCard.textContent.includes('Available'));
  const googleCard = $$('#provider-cards .card').find((c) => c.querySelector('h3').textContent.includes('Google'));
  ok('Google card names the third party and is Available after its real search', googleCard.textContent.includes('Third-party service') && googleCard.textContent.includes('Available'));
  ok('the key never appears in the page', !document.documentElement.outerHTML.includes('jk_e2e'));
  const parCard = $$('#provider-cards .card').find((c) => c.querySelector('h3').textContent.includes('Parallel'));
  parCard.querySelector('button').click();
  ok('Test connection reports a real handshake', await waitFor(() => parCard.textContent.includes('Connected (keyless)') || $$('#provider-cards .card').some((c) => c.textContent.includes('Parallel') && c.textContent.includes('Connected (keyless)'))));

  // ---- clearing data
  $('#nav-analytics').click();
  await waitFor(() => $('#analytics-table-wrap table'));
  $('#analytics-clear').click();
  ok('clear data empties analytics', await waitFor(() => $('#analytics-graph').textContent.includes('No searches recorded yet')));
  ok('no horizontal overflow at the current width', document.documentElement.scrollWidth <= window.innerWidth);

  out.failed = out.checks.filter((c) => !c.pass);
  out.summary = `${out.checks.length} checks, ${out.failed.length} failed, ${out.errors.length} page errors`;
  return JSON.stringify(out);
})()
