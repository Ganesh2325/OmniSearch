// In-page UI check for the console. Runs against the real server, which talks to loopback MCP servers
// (tests/e2e/fake_mcp_http.py). Evaluated as one expression by run_ui_check.sh.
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

  // Words that must never appear on screen: connection, key and protocol details.
  const forbidden = /\bmcp\b|api[ -]?keys?|bearer|authorization|keyless|free tier|web_search|not billed|unpriced|third[- ]party/i;
  const clean = () => !forbidden.test(document.body.innerText);

  const turns = () => $$('.chat-turn');
  const last = () => turns()[turns().length - 1];
  const busy = () => !!last()?.querySelector('.loading-pulse');
  const send = async (q) => { const n = turns().length; $('#query').value = q; $('#composer').requestSubmit(); await waitFor(() => turns().length > n || $('#notice').textContent); };
  const search = async (q) => { await send(q); return waitFor(() => !busy()); };
  const choose = async (id) => { $('#provider-button').click(); $(`#provider-list li[data-id=${id}]`).click(); await sleep(30); };
  const titles = (root) => [...root.querySelectorAll('.result h3')].map((x) => x.textContent);
  const click = (root, re) => [...root.querySelectorAll('button')].find((b) => re.test(b.textContent)).click();

  // ---- connecting Google, Bing, Yahoo, DuckDuckGo and Brave from the page
  const five = ['google', 'bing', 'yahoo', 'duckduckgo', 'brave'];
  ok('before connecting, the five engines say Not connected', five.every((id) => $(`#provider-list li[data-id=${id}]`).textContent.includes('Not connected')));
  ok('the search screen offers to connect them', visible($('#connect-cta')) && $('#connect-cta').textContent === 'Connect Google, Bing, Yahoo, DuckDuckGo and Brave', $('#connect-cta').textContent);
  $('#provider-button').click();
  $('#provider-list li[data-id=google]').click();
  ok('clicking a not-connected engine opens the connect box', visible($('#connect-panel')) && document.activeElement === $('#connect-input') && $('#connect-input').type === 'password');
  ok('the connect box shows no key or connector wording', !/\bmcp\b|api[ -]?keys?/i.test(document.body.innerText), (document.body.innerText.match(/\bmcp\b|api[ -]?keys?/i) || [''])[0]);
  $('#connect-input').value = 'https://mcp.serpapi.com/wrong-key-0000000000000/mcp';
  $('#connect-panel').requestSubmit();
  ok('a wrong link is refused with a message', await waitFor(() => $('#connect-message').textContent.includes('not accepted')) && visible($('#connect-panel')));
  $('#connect-input').value = 'https://mcp.serpapi.com/e2e-serp-not-a-real-key/mcp';
  $('#connect-panel').requestSubmit();
  ok('the right link connects all five and hides the box', await waitFor(() => $('#connect-panel').hidden && five.every((id) => $(`#provider-list li[data-id=${id}] .badge.s-available`))), $('#connect-message').textContent);
  ok('success is confirmed and the box is emptied', $('#connect-result').textContent === 'Connected.' && $('#connect-input').value === '' && !visible($('#connect-cta')));
  ok('the pasted link is not kept in the browser', !JSON.stringify(localStorage).includes('e2e-serp') && !document.documentElement.outerHTML.includes('e2e-serp'));
  $('#nav-search').click();

  // ---- engines
  ok('every usable engine is Available on load, with no clicking', await waitFor(() => ['exa', 'tavily', 'parallel', 'firecrawl', 'you', 'google', 'bing', 'yahoo', 'duckduckgo', 'brave'].every((id) => $(`#provider-list li[data-id=${id}] .badge.s-available`))));
  ok('the composer has no Time or More results boxes', !$('#freshness') && !$('#deep') && !/More results|Time/.test($('#composer').innerText), $('#composer').innerText);
  const off = $$('#provider-list li[aria-disabled=true]');
  ok('2 engines are Coming soon and cannot be picked', off.length === 2 && off.every((li) => li.textContent.includes('Coming soon')), off.length);
  ok('10 engines can be picked and compared', $$('#engine-picks input').map((i) => i.value).sort().join() === 'bing,brave,duckduckgo,exa,firecrawl,google,parallel,tavily,yahoo,you');
  $('#provider-button').click();
  ok('engine list shows no connection or key details', clean(), (document.body.innerText.match(forbidden) || [''])[0]);
  $('#provider-button').click();
  ok('every provider logo actually loads', await waitFor(() => $$('#provider-list img').length === 12 && $$('#provider-list img').every((i) => i.complete && i.naturalWidth > 0)));
  ok('the new Exa logo is used', await (async () => (await (await fetch('/logos/exa.svg')).text()).includes('#1119ec'))());
  ok('the new Bing and You.com logos are used', $('#provider-list li[data-id=bing] img').getAttribute('src') === '/logos/bing.svg' && $('#provider-list li[data-id=you] img').getAttribute('src') === '/logos/you.svg');

  // ---- the five SerpApi engines
  for (const id of ['google', 'bing', 'yahoo', 'duckduckgo', 'brave']) {
    await choose(id);
    ok(id + ': a search returns its own listing', await search('agent frameworks ' + id) && last().querySelector('.result h3 a')?.href === 'https://' + id + '.example.net/a', last().textContent.slice(0, 120));
  }
  ok('the key never reaches the page', !document.documentElement.outerHTML.includes('e2e-serp') && clean(), (document.body.innerText.match(forbidden) || [''])[0]);
  $('#new-chat').click();
  state.threads.length = 0; renderHistory();
  $('#nav-analytics').click(); await sleep(200); $('#analytics-clear').click(); await sleep(400); $('#nav-search').click();

  // ---- results only, paging, recency
  await choose('exa');
  ok('search runs', await search('many latest AI news'));
  ok('query box is cleared for the next search', $('#query').value === '');
  const column = () => last().querySelector('.engine-col');
  ok('no status, time, count or connector pills above results', !last().querySelector('.meta-pill') && !/success|\d+ ms|\d+ results/i.test(column().innerText), column().innerText.slice(0, 160));
  ok('no key or connector wording on the results screen', clean(), (document.body.innerText.match(forbidden) || [''])[0]);
  ok('10 results on page 1', last().querySelectorAll('.result').length === 10);
  ok('recency detected from the wording and stated once', last().querySelectorAll('.turn-info').length === 1 && last().querySelector('.turn-info').textContent.includes('past month'));
  ok('dates are readable, not raw timestamps', /^\d{1,2} \w{3} \d{4}$/.test(last().querySelector('.result .date').textContent), last().querySelector('.result .date').textContent);
  ok('pager shows 2 pages', last().querySelector('.pager').textContent.includes('Page 1 of 2'));
  click(last(), /^Next$/); await sleep(50);
  ok('Next shows the remaining results', last().querySelector('.pager').textContent.includes('Page 2 of 2') && last().querySelectorAll('.result').length === 3);
  click(last(), /without a date/); await sleep(50);
  ok('undated results can be shown', titles(last()).includes('Exa story 4') && last().textContent.includes('No date'));
  click(last(), /older$/); await sleep(50);
  click(last(), /^Next$/); await sleep(50);
  ok('older results can be shown', titles(last()).includes('Exa story 16'), titles(last()).join());

  // ---- long, messy page text
  await search('long messy page');
  const snippet = () => last().querySelector('.result .snippet');
  ok('a long excerpt is shortened to 3 lines', snippet().offsetHeight <= 3.2 * parseFloat(getComputedStyle(snippet()).lineHeight), snippet().offsetHeight);
  ok('table and heading symbols are removed from the preview', !/\||##|\*\*|---/.test(snippet().textContent), snippet().textContent.slice(0, 120));
  ok('the text is shown once, not repeated', last().querySelectorAll('.result')[0].querySelectorAll('.snippet, .hl').length === 1);
  click(last(), /^Show more$/); await sleep(50);
  ok('Show more reveals the original text unchanged', snippet().textContent.includes('| Framework |') && snippet().classList.contains('open'));

  // ---- hostile content, errors
  await search('agent frameworks');
  ok('hostile markup is plain text, nothing executes', !last().querySelector('.result img, .result script') && window.__xss === undefined);
  ok('links open safely', last().querySelector('.result h3 a').rel === 'noopener noreferrer');
  await search('fail-exa now');
  ok('an engine error is a plain message with Retry', last().querySelector('.error') && last().querySelector('.retry-btn') && last().querySelector('.error').textContent.includes('busy right now'), last().querySelector('.error')?.textContent);
  ok('an error shows no key or connector wording', clean(), (document.body.innerText.match(forbidden) || [''])[0]);

  // ---- find more
  await search('agent frameworks');
  click(last(), /Find more results/);
  await waitFor(() => !busy() && last().textContent.includes('Also searched'));
  ok('Find more runs related searches and says which', last().querySelector('.turn-info').textContent.includes('Also searched'));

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

  // ---- compare
  $('#new-chat').click();
  $('.mode-btn[data-mode=compare]').click();
  ok('compare mode shows engine ticks, hides the single selector', visible($('#engine-picks')) && !visible($('#selector-wrap')));
  for (const box of $$('#engine-picks input')) if (['google', 'bing', 'yahoo', 'duckduckgo', 'brave'].includes(box.value)) box.click();
  await send('slow-tavily agent news many');
  ok('fast engines render while the slow one is still searching', await waitFor(() => last().querySelector('[data-engine=exa] .result')) && !!last().querySelector('.engine-col[data-engine=tavily] .loading-pulse'));
  ok('all 5 engines finish', await waitFor(() => !busy()));
  ok('one panel and one scorecard row per engine', last().querySelectorAll('.engine-col').length === 5 && last().querySelectorAll('.scorecard tbody tr').length === 5);

  const layout = () => {
    const grid = last().querySelector('.columns');
    const panels = [...grid.querySelectorAll('.engine-col')];
    const g = grid.getBoundingClientRect();
    const boxes = panels.map((p) => p.getBoundingClientRect());
    return {
      noSideScroll: grid.scrollWidth <= grid.clientWidth + 1 && document.documentElement.scrollWidth <= window.innerWidth,
      inside: boxes.every((b) => b.left >= g.left - 1 && b.right <= g.right + 1),
      sameWidth: Math.max(...boxes.map((b) => b.width)) - Math.min(...boxes.map((b) => b.width)) <= 1,
      sameHeight: Math.max(...boxes.map((b) => b.height)) - Math.min(...boxes.map((b) => b.height)) <= 1,
      rowsAligned: boxes.every((b) => boxes.filter((o) => Math.abs(o.top - b.top) < 40).every((o) => Math.abs(o.top - b.top) <= 1)),
      titlesInside: panels.every((p) => [...p.querySelectorAll('.result')].every((r) => r.scrollWidth <= r.clientWidth + 1)),
      minWidth: Math.round(Math.min(...boxes.map((b) => b.width))),
    };
  };
  let l = layout();
  ok('5 panels: aligned, equal size, nothing cut off', l.noSideScroll && l.inside && l.sameWidth && l.sameHeight && l.rowsAligned && l.titlesInside && l.minWidth >= 300, JSON.stringify(l));

  const row = (id) => [...last().querySelector(`.scorecard tr[data-engine=${id}]`).querySelectorAll('th, td')].map((td) => td.textContent);
  ok('scorecard: time, $0 cost, results, unique sources', /ms$/.test(row('tavily')[1]) && row('tavily')[2] === '$0' && row('tavily')[3] === '2' && row('tavily')[6] === '1', row('tavily').join('|'));
  ok('an engine with no dates shows a dash, not zero recent', row('parallel')[4] === '–', row('parallel').join('|'));
  last().querySelector('[data-engine=tavily] .vote').click(); await sleep(50);
  ok('rating a result fills the ratings column', row('tavily')[7] === '100% of 1', row('tavily').join('|'));
  const order = last().querySelector('.order'); order.value = 'newest'; order.dispatchEvent(new Event('change')); await sleep(50);
  ok('newest-first ordering works', !!last().querySelector('[data-engine=exa] .result'));
  ok('compare screen shows no key or connector wording', clean(), (document.body.innerText.match(forbidden) || [''])[0]);
  ok('search box leaves most of the screen to results', $('#composer-dock').offsetHeight < window.innerHeight * 0.3, $('#composer-dock').offsetHeight + '/' + window.innerHeight);

  // ---- all ten real engines at once
  $('#new-chat').click();
  for (const box of $$('#engine-picks input')) if (!box.checked) box.click();
  await send('agent frameworks everywhere');
  ok('all 10 engines answer in one comparison', await waitFor(() => !busy()) && last().querySelectorAll('.engine-col .result').length >= 9 && !last().querySelector('.error'), last().querySelector('.error')?.textContent);
  const ten = layout();
  ok('10 panels: aligned, equal size, nothing cut off', ten.noSideScroll && ten.inside && ten.sameWidth && ten.sameHeight && ten.rowsAligned && ten.titlesInside && ten.minWidth >= 300, JSON.stringify(ten));

  // ---- many engines: 14, built by copying real results under extra names
  const source = state.threads.flatMap((t) => t.turns).find((t) => t.query.startsWith('slow-tavily'));
  const many = JSON.parse(JSON.stringify(source));
  many.id = 'many-engines';
  many.engines = [];
  many.runs = {};
  for (let i = 1; i <= 14; i++) {
    const id = 'engine' + i;
    state.providers.push({ id, name: 'Engine number ' + i, logo: '/logos/exa.svg' });
    many.engines.push(id);
    many.runs[id] = JSON.parse(JSON.stringify(source.runs[source.engines[i % source.engines.length]]));
  }
  $('#output').append(renderTurn(many));
  await sleep(150);
  l = layout();
  ok('14 panels: aligned, equal size, nothing cut off', last().querySelectorAll('.engine-col').length === 14 && l.noSideScroll && l.inside && l.sameWidth && l.sameHeight && l.rowsAligned && l.titlesInside && l.minWidth >= 300, JSON.stringify(l));
  ok('14 engines: scorecard scrolls inside its own box', last().querySelector('.scorecard .table-wrap').scrollHeight > last().querySelector('.scorecard .table-wrap').clientHeight);
  last().remove();
  state.providers = state.providers.filter((p) => !/^engine\d+$/.test(p.id));

  // ---- analytics and providers
  $('#nav-analytics').click();
  ok('analytics built from real searches', await waitFor(() => $$('#analytics-table-wrap tbody tr').length === 10));
  ok('analytics shows no key or connector wording', clean(), (document.body.innerText.match(forbidden) || [''])[0]);
  $('#nav-providers').click();
  const cards = $$('#provider-cards .card');
  ok('12 engine cards, 2 Coming soon', cards.length === 12 && cards.filter((c) => c.textContent.includes('Coming soon')).length === 2);
  ok('no Check now buttons, and every card explains its engine', !cards.some((c) => c.querySelector('button')) && cards.every((c) => c.querySelector('.about')?.textContent.length > 40));
  ok('only xAI and OpenAI say Coming soon', cards.filter((c) => c.textContent.includes('Coming soon')).map((c) => c.querySelector('h3 img').getAttribute('src')).join() === '/logos/xai.svg,/logos/openai.svg');
  ok('engine cards show no key or connector details', clean(), (document.body.innerText.match(forbidden) || [''])[0]);
  $('#nav-search').click();
  ok('no horizontal page overflow', document.documentElement.scrollWidth <= window.innerWidth);

  out.failed = out.checks.filter((c) => !c.pass);
  out.summary = `${out.checks.length} checks, ${out.failed.length} failed, ${out.errors.length} page errors`;
  return JSON.stringify(out);
})()
