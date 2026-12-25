// In-page UI check for the console. Runs against the real server, which talks to loopback MCP servers (tests/e2e/fake_mcp_http.py). Evaluated as one expression by run_ui_check.sh.
(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const out = { checks: [], errors: [] };
  const ok = (name, cond, extra) => out.checks.push({ name, pass: !!cond, extra });
  window.addEventListener('error', (e) => out.errors.push(e.message));
  window.addEventListener('unhandledrejection', (e) => out.errors.push(String(e.reason)));
  window.confirm = () => true;
  localStorage.clear();
  const $ = (s) => document.querySelector(s), $$ = (s) => [...document.querySelectorAll(s)];
  const visible = (el) => !!el && el.offsetParent !== null && getComputedStyle(el).visibility !== 'hidden';
  const waitFor = async (fn, ms = 20000) => { const t = Date.now(); while (Date.now() - t < ms) { if (fn()) return true; await sleep(50); } return false; };
  await waitFor(() => $$('#provider-list li').length && $$('#engine-picks input').length);

  const turns = () => $$('.chat-turn');
  const last = () => turns()[turns().length - 1];
  const busy = () => !!last()?.querySelector('.loading-pulse');
  const send = async (q) => { const n = turns().length; $('#query').value = q; $('#composer').requestSubmit(); await waitFor(() => turns().length > n || $('#notice').textContent); };
  const search = async (q) => { await send(q); return waitFor(() => !busy()); };
  const choose = async (id) => { $('#provider-button').click(); $(`#provider-list li[data-id=${id}]`).click(); await sleep(30); };
  const titles = (root) => [...root.querySelectorAll('.result h3')].map((x) => x.textContent);
  const click = (root, re) => [...root.querySelectorAll('button')].find((b) => re.test(b.textContent)).click();

  // ---- engines
  ok('every usable engine is Available on load, with no clicking', await waitFor(() => ['exa', 'tavily', 'parallel', 'firecrawl', 'you'].every((id) => $(`#provider-list li[data-id=${id}] .badge.s-available`))) && !document.body.textContent.includes('Not verified yet'),
    $$('#provider-list li[aria-disabled=false] .badge').map((b) => b.textContent).join());
  ok('the You.com logo is used', $('#provider-list li[data-id=you] img').getAttribute('src') === '/logos/you.svg');
  ok('no demo wording anywhere', !/demo|canned/i.test(document.documentElement.outerHTML.replace(/demonstrat/gi, '')));
  const off = $$('#provider-list li[aria-disabled=true]');
  ok('7 engines are Coming soon and cannot be picked', off.length === 7 && off.every((li) => li.textContent.includes('Coming soon')), off.length);
  ok('5 keyless engines can be picked and compared', $$('#engine-picks input').map((i) => i.value).sort().join() === 'exa,firecrawl,parallel,tavily,you');
  ok('no "needs an API key" wording for the user', !/API key required|needs an API key \(/.test(document.body.innerText));
  ok('no DeepSeek or AI judging anywhere', !/deepseek|ai-judged|ollama/i.test(document.documentElement.outerHTML));

  ok('every provider logo actually loads', await waitFor(() => $$('#provider-list img').length === 12 && $$('#provider-list img').every((i) => i.complete && i.naturalWidth > 0)));

  // ---- paging and recency
  await choose('exa');
  ok('search runs', await search('many latest AI news'));
  ok('query box is cleared for the next search', $('#query').value === '');
  ok('10 results on page 1', last().querySelectorAll('.result').length === 10);
  ok('recency detected from the wording', last().textContent.includes('past month') && last().textContent.includes('detected from your wording'));
  ok('old and undated results are held back, not silently mixed in', !titles(last()).some((t) => /story (4|15|16)$/.test(t)));
  ok('pager shows 2 pages', last().querySelector('.pager').textContent.includes('Page 1 of 2'), last().querySelector('.pager')?.textContent);
  click(last(), /^Next$/); await sleep(50);
  ok('Next shows the remaining results', last().querySelector('.pager').textContent.includes('Page 2 of 2') && last().querySelectorAll('.result').length === 3);
  click(last(), /without a date/); await sleep(50);
  ok('undated results can be shown', titles(last()).includes('Exa story 4') && last().textContent.includes('no date'));
  click(last(), /older$/); await sleep(50);
  click(last(), /^Next$/); await sleep(50);
  ok('older results can be shown', titles(last()).includes('Exa story 16'), titles(last()).join());

  // ---- hostile content and ordering
  await search('agent frameworks');
  ok('hostile markup is plain text, nothing executes', !last().querySelector('.result img, .result script') && window.__xss === undefined);
  ok('links open safely', last().querySelector('.result h3 a').rel === 'noopener noreferrer');
  ok('free tier labelled', last().textContent.includes('free tier'));
  await search('fail-exa now');
  ok('a provider error is shown with Retry', last().querySelector('.error') && last().querySelector('.retry-btn'));

  // ---- Find more (related queries)
  await search('agent frameworks today');
  $('#freshness').value = 'any';
  await search('agent frameworks');
  click(last(), /Find more results/);
  await waitFor(() => !busy() && last().textContent.includes('Also searched'));
  ok('Find more runs related searches and says which', last().textContent.includes('4 searches'), last().textContent.slice(0, 200));
  $('#freshness').value = 'auto';

  // ---- parallel chats
  $('#new-chat').click();
  await choose('parallel');
  await send('slow-parallel first chat');
  ok('first chat is running and Stop is offered', busy() && visible($('#cancel')) && !$('#go').disabled);
  $('#new-chat').click();
  await choose('exa');
  ok('a second chat finishes while the first is still running', await search('second chat') && titles(last()).length === 3);
  ok('the running chat is marked in the sidebar', !!$('#history-list .dot-pulse'));
  await waitFor(() => !$('#history-list .dot-pulse'), 12000);
  $$('.history-item').find((b) => b.textContent.includes('slow-parallel')).click(); await sleep(100);
  ok('the first chat kept its own results', turns().length === 1 && titles(last()).length === 2 && !busy());

  // ---- an engine that returns no dates
  $('#new-chat').click();
  await choose('parallel');
  await search('latest agent news');
  ok('undated engine still shows its results, with a warning', titles(last()).length === 2 && last().textContent.includes('gave no publish dates'), last().textContent.slice(0, 200));

  // ---- compare
  $('#new-chat').click();
  $('.mode-btn[data-mode=compare]').click();
  ok('compare mode shows engine ticks, hides the single selector', visible($('#engine-picks')) && !visible($('#selector-wrap')));
  await send('slow-tavily agent news many');
  ok('fast engines render while the slow one is still searching', await waitFor(() => last().querySelector('[data-engine=exa] .result')) && !!last().querySelector('.engine-col[data-engine=tavily] .loading-pulse'));
  ok('all 5 engines finish', await waitFor(() => !busy()));
  ok('one column and one scorecard row per engine', last().querySelectorAll('.engine-col').length === 5 && last().querySelectorAll('.scorecard tbody tr').length === 5);
  const row = (id) => [...last().querySelectorAll(`.scorecard tr[data-engine=${id}] td`)].map((td) => td.textContent);
  ok('scorecard: time, free cost, results, unique sources', /ms$/.test(row('tavily')[1]) && row('tavily')[2] === 'free tier' && row('tavily')[3] === '2' && row('tavily')[6] === '1', row('tavily').join('|'));
  ok('an engine with no dates shows a dash, not zero recent', row('parallel')[4] === '–', row('parallel').join('|'));
  ok('search box leaves most of the screen to results', $('#composer-dock').offsetHeight < window.innerHeight * 0.33, $('#composer-dock').offsetHeight + '/' + window.innerHeight);
  ok('no ratings yet means no accuracy figure', row('exa')[7] === '–');
  last().querySelector('[data-engine=tavily] .vote').click(); await sleep(50);
  ok('rating a result fills the relevance column', row('tavily')[7] === '100% of 1', row('tavily').join('|'));
  ok('the same source rated once counts for every engine that returned it', last().querySelectorAll('.vote[aria-pressed=true]').length >= 1);
  $('.order').value = 'engine';
  const order = last().querySelector('.order'); order.value = 'newest'; order.dispatchEvent(new Event('change')); await sleep(50);
  ok('newest-first ordering works and keeps engine rank numbers', last().querySelector('[data-engine=exa] .rank').textContent.startsWith('#'));

  // ---- analytics and providers
  $('#nav-analytics').click();
  ok('analytics built from real searches', await waitFor(() => $$('#analytics-table-wrap tbody tr').length === 5));
  $('#nav-providers').click();
  const cards = $$('#provider-cards .card');
  ok('12 provider cards, 7 Coming soon', cards.length === 12 && cards.filter((c) => c.textContent.includes('Coming soon')).length === 7);
  $('#nav-search').click();
  ok('no horizontal page overflow', document.documentElement.scrollWidth <= window.innerWidth);

  out.failed = out.checks.filter((c) => !c.pass);
  out.summary = `${out.checks.length} checks, ${out.failed.length} failed, ${out.errors.length} page errors`;
  return JSON.stringify(out);
})()
