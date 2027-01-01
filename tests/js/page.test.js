// What the built page shows, how it keeps notes, and what Refresh does. test_page.py builds the
// page and the replies these tests read, then runs them.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const { openPage, database, settle } = require('./page.js');

const PAGE = process.env.JOURNAL_PAGE;
const REPLIES = JSON.parse(fs.readFileSync(process.env.JOURNAL_REPLIES, 'utf8'));
const NOTES = 'optionsTradeJournal.v1';
const REVIEWS = 'optionsTradeJournal.reviews.v1';
const KEY = 'Account A|DEMO 220/230C 04-17|2026-03-02|2026-03-12|Short|3#0';
const OTHER = 'Account A|FAKE 80C 07-31/10-16 CAL|2026-07-01|2026-07-20|Long|2#0';
const NOTE = { setup: 'Bear Call Spread', mistakes: ['Oversized'], grade: 'A', plan: 'yes',
  emotion: 2, pop: 70, rolled: false, risk: 330, notes: 'x', ts: 1 };
const withNotes = (notes) => ({ [NOTES]: JSON.stringify(notes) });
const saved = (page) => JSON.parse(page.kept[NOTES]);
const write = async (page, id, words) => {
  page.run(`openEditor(${JSON.stringify(id)})`);
  page.node('#m-notes').value = words;
  await page.node('#m-save').fire('click');
};

// SnapTrade's replies arrive as JSON text inside JSON text, which is how the app hands them over.
const wrap = (reply) => {
  const text = JSON.stringify(reply);
  return { content: [{ type: 'text', text }], structuredContent: { result: text }, isError: false };
};
// Like SnapTrade's server, it leaves out activity from before the start date it is given.
function snaptrade(change = (reply) => reply, asked = []) {
  return {
    async callTool(server, tool, input) {
      asked.push({ server, tool, ...input });
      const kind = tool.replace('snaptrade_get_', '');
      const reply = structuredClone(REPLIES[kind][input.account_id]);
      if (input.start_date) reply.activities = reply.activities.filter((a) => a.trade_date >= input.start_date);
      return wrap(change(reply, kind));
    },
  };
}
const refresh = async (page, change, asked) => {
  page.window.server = snaptrade(change, asked);
  page.run('mcp=server');
  await page.run('refreshFromSnaptrade()');
};
const countDraws = (page) => page.run('let draws=0; const drawn=renderAll; renderAll=()=>{ draws++; drawn(); }');
const pickYear = (page, year) => {
  page.node('#year-pick').value = year;
  page.node('#year-pick').fire('change');
};
const thisYear = (page) => page.opened.trades.filter((t) => t.exit_date.startsWith('2026'));

test('every table and total is filled from the snapshot', () => {
  const page = openPage(PAGE);
  assert.equal(page.rows('journal-table'), thisYear(page).length);
  assert.equal(page.rows('open-table'), page.opened.positions.length);
  for (const table of ['weekly-table', 'daily-table', 'top-winners', 'holdtime-table', 'premium-table',
    'capture-structure', 'structure-table']) {
    assert.ok(page.rows(table) >= 1, `${table} is empty`);
  }
  const total = thisYear(page).reduce((sum, t) => sum + t.trade_pl, 0);
  assert.equal(page.kpi('kpi-ytd'), page.run(`fmt$(${total})`));
});

// Five trades worked by hand. Today is Friday 2026-12-18, and its week starts on the 14th.
const FIVE = [
  ['Account A', '2025-12-30', 100, 1000], ['Account A', '2026-11-30', 200, 400],
  ['Account A', '2026-12-04', -50, 100], ['Account B', '2026-12-14', 30, -60],
  ['Account B', '2026-12-18', -80, 160],
].map(([account, exit_date, trade_pl, entry_cash]) => ({
  account, exit_date, trade_pl, entry_cash, entry_date: '2025-12-01', expiry: '2027-01-15',
  market: 'DEMO', underlying: 'DEMO', side: 'Long', size: 1, option_kind: 'CALL', bars_held: 1,
}));

test('the figures match five trades worked by hand', () => {
  const page = openPage(PAGE);
  page.run(`allTrades=${JSON.stringify(FIVE)}.map(enrich); assignIds(allTrades); currentYear='ALL'; renderAll()`);
  assert.equal(page.kpi('kpi-ytd'), '$100.00');
  assert.equal(page.kpi('kpi-mtd'), '-$100.00');
  assert.equal(page.kpi('kpi-wtd'), '-$50.00');
  const all = page.get('agg(allTrades)');
  assert.deepEqual([all.net, all.winRate, all.expectancy], [200, 60, 40]);
  const summary = page.get('computeSummary(allTrades)');
  assert.deepEqual([summary.grossP, summary.grossL, summary.wins, summary.losses, summary.maxDD],
    [330, -130, 3, 2, 100]);
  assert.match(page.text('#weekly-table tbody'),
    /2026-12-14 2 -\$50\.00 2026-11-30 2 \$150\.00 2025-12-29 1 \$100\.00/);
  assert.equal(page.text('#daily-table tbody'), ['2026-12-18 Account B 1 -$80.00', '2026-12-14 Account B 1 $30.00',
    '2026-12-04 Account A 1 -$50.00', '2026-11-30 Account A 1 $200.00', '2025-12-30 Account A 1 $100.00'].join(' '));
  assert.match(page.text('#premium-table tbody'), /10\.2%/); // kept 170 of 1,660 collected
  page.node('#tabs').added[1].fire('click');
  assert.equal(page.kpi('kpi-ytd'), '-$50.00');
  assert.equal(page.rows('journal-table'), 2);
});

test('year to date starts again in January', () => {
  const page = openPage(PAGE, { now: '2027-01-08T14:00:00Z' });
  assert.equal(page.kpi('kpi-ytd'), '$0.00');
  assert.equal(page.rows('journal-table'), thisYear(page).length);
});

test('the calendar shows every trading day', () => {
  const page = openPage(PAGE);
  pickYear(page, 'ALL');
  const days = new Set(page.opened.trades.map((t) => t.exit_date));
  for (const day of days) assert.ok(page.html('#calendar').includes(`title="${day}: `), day);
});

test('a page opened weeks later still shows what was open on the day its data is from', () => {
  const page = openPage(PAGE, { now: '2027-06-01T14:00:00Z' });
  assert.equal(page.rows('open-table'), 4);
  assert.deepEqual(page.get('allLeftOut'), openPage(PAGE).get('allLeftOut'));
});

// The built page with its data changed.
function pageWith(change) {
  const file = `${PAGE}.changed.html`;
  const html = fs.readFileSync(PAGE, 'utf8');
  const [, seed] = html.match(/id="seed-data">([\s\S]*?)<\/script>/);
  const data = JSON.parse(seed);
  change(data);
  fs.writeFileSync(file, html.replace(seed, () => JSON.stringify(data)));
  return openPage(file);
}
const fill = (day, symbol, op, units, amount) => ({
  id: `${day}${symbol}${op}`, trade_date: `${day}T00:00:00Z`, type: op.split('_')[0], option_type: op, units, amount, price: 1,
  option_symbol: { ticker: symbol, strike_price: 100, expiration_date: '2027-01-15', option_type: 'CALL', underlying_symbol: { symbol } },
});

test('a position takes its underlying from the fill that opened it, or else keeps its own', () => {
  const [first] = openPage(PAGE).seed.live;
  assert.notEqual(first.underlying, 'TEST');
  const page = pageWith(({ live }) => {
    live[0].underlying = 'TEST';
    live.push({ ...first, ticker: 'opened today', underlying: 'MOCK' });
  });
  const shown = page.get('allLive');
  assert.deepEqual([shown[0].underlying, shown.at(-1).underlying], [first.underlying, 'MOCK']);
});

test('what every account holds open is shown', () => {
  const page = pageWith(({ history }) => {
    history['Account A'].rows = [fill('2026-12-01', 'DEMO', 'BUY_TO_OPEN', 1, -100)];
    history['Account B'].rows = [fill('2026-12-02', 'MOCK', 'SELL_TO_OPEN', -1, 90)];
  });
  for (const held of [page.opened.positions, page.opened.lots]) {
    assert.deepEqual(held.map((p) => [p.account, p.underlying]), [['Account A', 'DEMO'], ['Account B', 'MOCK']]);
  }
});

test('trades that closed on one day count in the order they were opened', () => {
  const page = pageWith(({ history }) => {
    history['Account A'].rows = [
      fill('2026-11-02', 'FAKE', 'BUY_TO_OPEN', 1, -100), fill('2026-12-07', 'FAKE', 'SELL_TO_CLOSE', -1, 600),
    ];
    history['Account B'].rows = [
      fill('2026-11-02', 'MOCK', 'BUY_TO_OPEN', 1, -200), fill('2026-12-04', 'MOCK', 'SELL_TO_CLOSE', -1, 100),
      fill('2026-10-01', 'DEMO', 'BUY_TO_OPEN', 1, -600), fill('2026-12-07', 'DEMO', 'SELL_TO_CLOSE', -1, 100),
    ];
  });
  // Down 100, then down 500 more, then up 500.
  assert.deepEqual(page.opened.trades.map((t) => t.trade_pl), [-100, -500, 500]);
  assert.match(page.kpi('kpi-dd'), /600\.00/);
  assert.match(page.text('#stats-all'), /Max Drawdown[^A-Z]*600\.00/);
});

test('the day changes at local midnight', () => {
  const now = process.env.TZ === 'Asia/Tokyo' ? '2026-12-30T20:00:00Z' : '2027-01-01T03:00:00Z';
  const page = openPage(PAGE, { now });
  assert.equal(page.run('todayStr()'), '2026-12-31');
  assert.notEqual(page.kpi('kpi-ytd'), '$0.00');
});

test('account names come from the settings', () => {
  const page = openPage(PAGE);
  const labels = page.config.accounts.map((a) => a.label);
  assert.deepEqual(page.node('#tabs').added.map((tab) => tab.dataset.acct), labels);
  for (const label of labels) assert.ok(page.node('#subtitle').textContent.includes(label));
});

test('text from the broker, the settings and the notes cannot become part of the page', async () => {
  const bad = `"'><img src=x onerror=alert(1)>`;
  const page = openPage(PAGE);
  page.run(`allTrades=allTrades.slice(0,2).map(t=>({...t, market:${JSON.stringify(bad)},
      underlying:${JSON.stringify(bad)}, structure:${JSON.stringify(bad)}, account:${JSON.stringify(bad)},
      exit_reason:${JSON.stringify(bad)}}));
    allOpen=[{...allOpen[0], description:${JSON.stringify(bad)}, spread_type:${JSON.stringify(bad)}}];
    allLive=[{...allLive[0], underlying:${JSON.stringify(bad)}, account:${JSON.stringify(bad)}, pl:-9}];
    allOpenLots=[{...allOpenLots[0], ...allLive[0], date:'2026-11-01'}];
    allLeftOut=[{account:${JSON.stringify(bad)}, why:'unmarked', date:'2026-05-01', ticker:${JSON.stringify(bad)}, action:'Sold', size:1, cash:5}];
    ACCOUNTS[${JSON.stringify(bad)}]='x'; seed.history[${JSON.stringify(bad)}]={rows:[]}; ACCOUNT_COLORS[${JSON.stringify(bad)}]=${JSON.stringify(bad)}; assignIds(allTrades);
    ann={[allTrades[0].tradeId]:{setup:${JSON.stringify(bad)},grade:${JSON.stringify(bad)},
      mistakes:[${JSON.stringify(bad)}],emotion:${JSON.stringify(bad)}}}; renderAll()`);
  const drawn = ['#journal-table tbody', '#open-table tbody', '#openrisk-table tbody', '#risk-alert',
    '#daily-table tbody', '#underlying-table tbody', '#structure-table tbody', '#setup-table tbody',
    '#mistake-table tbody', '#capture-structure tbody', '#top-winners tbody', '#top-losers tbody',
    '#report-header', '#chart-legend', '#f-struct', '#left-out-table tbody'];
  for (const place of drawn) {
    assert.ok(page.node(place), `${place} is not on the page`);
    assert.doesNotMatch(page.html(place), /<img|"'|"&#39;|&#34;'/, place);
  }
  assert.match(page.html('#journal-table tbody'), /&#60;img/);
  page.run('allTrades=[]; allOpenLots=[]');
  for (const broken of ['option_positions', 'activities']) {
    await refresh(page, (reply, kind) => { if (kind === broken) throw new Error(bad); return reply; });
    assert.match(page.html('#status'), /&#60;img/);
    assert.doesNotMatch(page.html('#status'), /<img/);
  }
});

// A note is stored under this key. If the key's parts change, every note already written stops
// showing, and nothing else fails.
test('a note stays attached to its trade', () => {
  const page = openPage(PAGE, { storage: withNotes({ [KEY]: NOTE }) });
  assert.match(page.node('#prog-pct').textContent, /^1 \//);
  assert.match(page.text('#mistake-table tbody'), /Oversized 1 \$165\.00 0\.50R/);
  assert.match(page.text('#setup-table tbody'), /Bear Call Spread/);
  assert.match(page.text('#emotion-table tbody'), /Tilted/);
});

test('saving a note keeps every other note, and clearing removes only its own', async () => {
  const page = openPage(PAGE, { storage: withNotes({ [KEY]: NOTE }) });
  page.run(`openEditor(${JSON.stringify(OTHER)})`);
  page.node('#m-setup').value = ' Calendar ';
  page.node('#m-notes').value = 'closed early';
  page.node('#m-emo').value = '7';
  page.node('#m-pop').value = '65';
  page.node('#m-risk').value = '120';
  page.all('#m-mistakes .chip').find((chip) => chip.textContent === 'FOMO').fire('click');
  page.all('#m-grade button').find((b) => b.dataset.g === 'B').fire('click');
  page.all('#m-plan button').find((b) => b.dataset.p === 'no').fire('click');
  page.node('#m-rolled').fire('click');
  await page.node('#m-save').fire('click');
  const wrote = { setup: 'Calendar', notes: 'closed early', mistakes: ['FOMO'], grade: 'B', plan: 'no',
    emotion: 7, pop: 65, risk: 120, rolled: true, ts: Date.parse('2026-12-18T14:00:00Z') };
  assert.deepEqual(saved(page), { [KEY]: NOTE, [OTHER]: wrote });
  page.run(`openEditor(${JSON.stringify(KEY)})`);
  assert.equal(page.node('#m-notes').value, 'x');
  page.run(`openEditor(${JSON.stringify(OTHER)})`);
  assert.deepEqual(['#m-setup', '#m-notes', '#m-pop', '#m-risk'].map((id) => page.node(id).value),
    ['Calendar', 'closed early', 65, 120]);
  await page.node('#m-clear').fire('click');
  assert.deepEqual(saved(page), { [KEY]: NOTE });
});

test('opening a note and saving it untouched changes nothing in it', async () => {
  const full = { ...NOTE, mistakes: ['Oversized', 'FOMO'], rolled: true };
  const page = openPage(PAGE, { storage: withNotes({ [KEY]: full }) });
  page.run(`openEditor(${JSON.stringify(OTHER)})`); // so that nothing is left over from a blank form
  page.run(`openEditor(${JSON.stringify(KEY)})`);
  await page.node('#m-save').fire('click');
  assert.deepEqual({ ...saved(page)[KEY], ts: 0 }, { ...full, emotion: 2, ts: 0 });
});

test('a click outside the editor does not close it', () => {
  // Dragging to select text and letting go outside the box counts as one.
  const page = openPage(PAGE);
  page.run(`openEditor(${JSON.stringify(KEY)})`);
  page.node('#overlay').fire('click');
  assert.ok(page.node('#overlay').classList.contains('open'));
  page.node('#m-cancel').fire('click');
  assert.ok(!page.node('#overlay').classList.contains('open'));
});

test('the editor opens on the stored note, not on what this window remembers', async () => {
  const first = openPage(PAGE, { storage: withNotes({ [KEY]: NOTE }) });
  const newer = { ...NOTE, notes: 'from the other window' };
  first.kept[NOTES] = JSON.stringify({ [KEY]: newer });
  first.run(`openEditor(${JSON.stringify(KEY)})`);
  assert.equal(first.node('#m-notes').value, 'from the other window');
  await first.node('#m-save').fire('click');
  assert.equal(saved(first)[KEY].notes, 'from the other window');
});

test('a second window does not undo the first window\'s notes', async () => {
  const kept = {};
  const [first, second] = [openPage(PAGE, { kept }), openPage(PAGE, { kept })];
  await write(first, KEY, 'from the first');
  await write(second, OTHER, 'from the second');
  assert.deepEqual(Object.values(saved(second)).map((n) => n.notes), ['from the first', 'from the second']);
  first.tell('storage', { key: NOTES });
  assert.match(first.node('#prog-pct').textContent, /^2 \//);
});

for (const act of ['#m-save', '#m-clear']) {
  test(`a note another window changed is not undone by ${act}`, async () => {
    const kept = {};
    const [first, second] = [openPage(PAGE, { kept }), openPage(PAGE, { kept })];
    first.run(`openEditor(${JSON.stringify(KEY)})`);
    await write(second, KEY, 'the longer one');
    first.tell('storage', { key: NOTES });
    first.node('#m-notes').value = 'short';
    await first.node(act).fire('click');
    assert.equal(saved(first)[KEY].notes, 'the longer one');
    assert.match(first.node('#m-error').textContent, /Another window/);
    assert.equal(first.node('#m-notes').value, 'short');
    await write(first, KEY, 'after reading it');
    assert.equal(saved(first)[KEY].notes, 'after reading it');
  });
}

test('with storage switched off the page says so', async () => {
  const page = openPage(PAGE, { off: true });
  assert.equal(page.rows('journal-table'), thisYear(page).length);
  assert.match(page.node('#notes-alert').textContent, /notes .* cannot be read.*review log .* cannot be read/);
  await write(page, KEY, 'x');
  assert.match(page.node('#m-error').textContent, /cannot be read/);
});

test('a review the browser refuses to store says so', async () => {
  const today = JSON.stringify([{ type: 'daily', at: '2026-12-18T13:00:00Z' }]);
  for (const [type, log] of [['daily', '[]'], ['weekly', today], ['monthly', today]]) {
    const page = openPage(PAGE, { full: true, storage: { [REVIEWS]: log } });
    await page.run(`logReviewCascade('${type}')`);
    assert.match(page.node('#notes-alert').textContent, /refused to store the review/, type);
    assert.equal(page.node(`#rev-${type}`).textContent, 'never');
  }
});

for (const broken of ['{"half":', '[]', 'null', '7']) {
  test(`saved notes that cannot be read are never written over: ${broken}`, async () => {
    const page = openPage(PAGE, { storage: { [NOTES]: broken } });
    assert.match(page.node('#notes-alert').textContent, /cannot be read/);
    await write(page, KEY, 'new');
    assert.equal(page.kept[NOTES], broken);
    assert.match(page.node('#m-error').textContent, /cannot be read/);
  });
}

test('a note the browser refuses to store stays in the open editor', async () => {
  const page = openPage(PAGE, { full: true });
  await write(page, KEY, 'long thoughts');
  assert.match(page.node('#m-error').textContent, /refused/);
  assert.equal(page.node('#overlay').classList.contains('open'), true);
  assert.equal(page.node('#m-notes').value, 'long thoughts');
  assert.match(page.node('#prog-pct').textContent, /^0 \//);
});

test('a note whose trade is gone is exported, and the page does not mention it', () => {
  const lost = 'Account A|DEMO  261120P00200000|2026-10-01|2026-10-09|Short|1#0';
  const older = 'Account A|DEMO  250620P00200000|2025-06-01|2025-06-09|Short|1#0';
  const page = openPage(PAGE, {
    storage: withNotes({ [KEY]: NOTE, [lost]: { notes: 'where did it go', risk: 777 }, [older]: { notes: 'last year' } }),
  });
  assert.equal(page.node('#notes-alert').textContent, '');
  page.node('#export-btn').fire('click');
  for (const words of ['where did it go', 'last year', '"Oversized"', '"777"', '"330"']) assert.ok(page.window.exported.includes(words));
  assert.equal(page.window.exported.split('\n').length, 1 + page.opened.trades.length + 2);
});

test('two trades with the same details get different keys', () => {
  const page = openPage(PAGE);
  const keys = page.run(`(() => { const t = { account: 'A', market: 'DEMO', entry_date: 'd',
    exit_date: 'e', side: 'Long', size: 1 }; const two = [{ ...t }, { ...t }]; assignIds(two);
    return two.map((x) => x.tradeId).join(); })()`);
  assert.equal(keys, 'A|DEMO|d|e|Long|1#0,A|DEMO|d|e|Long|1#1');
});

test('one R is half the entry premium until the slider or a trade says otherwise', () => {
  const page = openPage(PAGE);
  assert.equal(page.run('riskOf({ entry_cash: -200 })'), 100);
  const moved = openPage(PAGE, { storage: { 'optionsTradeJournal.stopPct': '80' } });
  assert.equal(moved.run('riskOf({ entry_cash: 200 })'), 160);
});

test('a review is logged once a day, and a monthly one covers the shorter ones', async () => {
  const page = openPage(PAGE);
  const logged = () => JSON.parse(page.kept[REVIEWS] || '[]').map((r) => r.type).sort().join();
  await page.run("logReview('daily')");
  await page.run("logReview('daily')");
  assert.equal(logged(), 'daily');
  await page.run("logReviewCascade('monthly')");
  assert.equal(logged(), 'daily,monthly,weekly');
  assert.equal(page.node('#last-review').textContent, '2026-12-18');
});

test('a review warning goes away once a review can be stored', async () => {
  const page = openPage(PAGE, { full: true });
  await page.run("logReviewCascade('daily')");
  assert.notEqual(page.node('#notes-alert').textContent, '');
  page.makeRoom();
  await page.run("logReviewCascade('daily')");
  assert.equal(page.node('#notes-alert').textContent, '');
});

test('a review counts for the local day, and an unreadable log is left alone', async () => {
  const now = process.env.TZ === 'Asia/Tokyo' ? '2026-12-16T20:00:00Z' : '2026-12-18T03:00:00Z';
  const page = openPage(PAGE, { now });
  await write(page, KEY, 'late');
  assert.equal(page.node('#last-review').textContent, '2026-12-17');
  assert.equal(page.node('#review-streak').textContent, '1 day(s)');
  for (const broken of ['[{', 'null', '{}']) {
    const other = openPage(PAGE, { storage: { [REVIEWS]: broken } });
    await other.run("logReviewCascade('weekly')");
    assert.equal(other.kept[REVIEWS], broken);
  }
});

test('an open position is flagged once it is losing after more than seven days', () => {
  const page = openPage(PAGE);
  const flagged = (pl, opened) => page.run(`computeOpenRisk(
    [{ account: 'A', underlying: 'DEMO', expiry: '2027-01-15', kind: 'PUT', pl: ${pl} }],
    [{ account: 'A', underlying: 'DEMO', expiry: '2027-01-15', kind: 'PUT', date: '${opened}' }],
    '2026-12-18')[0].flagged`);
  assert.equal(flagged(-1, '2026-12-10'), true);
  assert.equal(flagged(-1, '2026-12-11'), false);
  assert.equal(flagged(1, '2026-12-01'), false);
  assert.equal(page.run('posPL(2, 150, -3)'), -150);
});

test('the year picked limits the tables, and the to-date figures stay on today', () => {
  const five = openPage(PAGE);
  five.run(`allTrades=${JSON.stringify(FIVE)}.map(enrich); assignIds(allTrades)`);
  pickYear(five, '2025');
  assert.deepEqual(['kpi-ytd', 'kpi-mtd', 'kpi-wtd'].map(five.kpi), ['$100.00', '-$100.00', '-$50.00']);
  assert.equal(five.kpi('kpi-gains'), five.run("fmtT(100)+' / '+fmtT(0)"));
  assert.match(five.kpi('kpi-win'), /^100/);
  const page = openPage(PAGE);
  const ytd = page.kpi('kpi-ytd');
  const of = (year) => page.opened.trades.filter((t) => t.exit_date.startsWith(year)).length;
  assert.ok(of('2025') > 0 && of('2026') > 0);
  pickYear(page, '2025');
  assert.equal(page.rows('journal-table'), of('2025'));
  assert.equal(page.kpi('kpi-ytd'), ytd);
  pickYear(page, 'ALL');
  assert.equal(page.rows('journal-table'), page.opened.trades.length);
  assert.match(page.html('#year-pick'), /value="2026".*value="2025".*value="ALL"/);
});

const backupFile = (entries, reviews = []) => JSON.stringify(
  { kind: 'options-trade-journal-backup', version: 1, entries, reviews });

test('saved notes can be read back, and the newer of two notes is kept', async () => {
  const page = openPage(PAGE, { storage: withNotes({ [KEY]: NOTE }) });
  page.node('#save-notes').fire('click');
  const file = page.window.exported;
  assert.deepEqual(JSON.parse(file).entries, { [KEY]: NOTE });
  const empty = openPage(PAGE);
  await empty.run(`restoreNotes(${JSON.stringify(file)})`);
  assert.deepEqual(saved(empty), { [KEY]: NOTE });
  const [older, newer] = [{ notes: 'older', ts: NOTE.ts - 1 }, { notes: 'newer', ts: NOTE.ts + 1 }];
  const at = '2026-12-01T12:00:00Z';
  await page.run(`restoreNotes(${JSON.stringify(backupFile({ [KEY]: older, [OTHER]: older }, [{ type: 'daily', at }]))})`);
  assert.deepEqual(saved(page), { [KEY]: NOTE, [OTHER]: older });
  assert.deepEqual(JSON.parse(page.kept[REVIEWS]), [{ type: 'daily', at }]);
  await page.run(`restoreNotes(${JSON.stringify(backupFile({ [KEY]: newer }))})`);
  assert.equal(saved(page)[KEY].notes, 'newer');
  for (const wrong of ['{', '[]', '{"kind":"other","entries":{}}']) {
    await page.run(`restoreNotes(${JSON.stringify(wrong)})`);
    assert.match(page.text('#status'), /nothing was changed/);
  }
  assert.equal(saved(page)[KEY].notes, 'newer');
});

// ---- on claude.ai ----

const MONTH = KEY.split('|')[3].slice(0, 7);
const online = async (docs = {}, more = {}) => {
  const db = more.db || database(docs);
  const files = [];
  const parts = { db, mcp: snaptrade(), downloads: { save: async (file) => { files.push(file); } }, ...more.parts };
  const page = openPage(PAGE, { ...more, claude: { use: async (name) => parts[name] ?? null } });
  do await settle(); while (/Fetching|connecting/.test(page.text('#status')));
  return { page, db, files };
};

test('on claude.ai the notes come from the database, and none are kept in the browser', async () => {
  const { page, db } = await online({ [MONTH]: { notes: { [KEY]: NOTE } }, 'review-log': { reviews: {}, stopPct: 80 } });
  assert.match(page.node('#prog-pct').textContent, /^1 \//);
  assert.equal(page.node('#notes-alert').textContent, '');
  assert.equal(page.run('riskOf({ entry_cash: 200 })'), 160);
  await write(page, OTHER, 'from here');
  assert.equal(page.node('#overlay').classList.contains('open'), false);
  const month = OTHER.split('|')[3].slice(0, 7);
  assert.equal(db.docs[month].notes[OTHER].notes, 'from here');
  assert.deepEqual(db.docs[MONTH].notes[KEY], NOTE);
  assert.match(page.node('#prog-pct').textContent, /^2 \//);
  assert.deepEqual(Object.values(db.docs['review-log'].reviews).map((r) => r.type), ['daily']);
  assert.equal(db.docs['review-log'].stopPct, 80);
  page.run(`openEditor(${JSON.stringify(OTHER)})`);
  await page.node('#m-clear').fire('click');
  assert.equal(db.docs[month].notes[OTHER], null);
  assert.match(page.node('#prog-pct').textContent, /^1 \//);
  assert.equal(page.kept[NOTES], undefined);
});

test('a save draws the page once, and news of the review log alone does not', async () => {
  const { page, db } = await online({ [MONTH]: { notes: {} }, '2026-07': { notes: { [OTHER]: NOTE } } });
  countDraws(page);
  const draws = () => { const n = page.get('draws'); page.run('draws=0'); return n; };
  await write(page, KEY, 'the first of the day'); // logs a review too
  assert.equal(Object.keys(db.docs['review-log'].reviews).length, 1);
  assert.equal(draws(), 1);
  assert.notEqual(page.node('#last-review').textContent, 'never');
  db.watching[0].next(db.snapshot()); // the same notes again
  assert.equal(draws(), 0);
  const turned = (v) => (v && typeof v === 'object' && !Array.isArray(v)
    ? Object.fromEntries(Object.entries(v).reverse().map(([k, x]) => [k, turned(x)])) : v);
  const again = db.snapshot();
  again.docs = again.docs.map((d) => ({ ...d, data: () => turned(d.data()) })).reverse();
  db.watching[0].next(again); // and again, with everything in another order
  assert.equal(draws(), 0);
  const other = (await online({}, { db })).page;
  await write(other, KEY, 'the same note, changed elsewhere');
  assert.equal(draws(), 1);
  other.run(`openEditor(${JSON.stringify(KEY)})`);
  other.all('#m-grade button')[0].fire('click'); // the words stay as they are
  await other.node('#m-save').fire('click');
  assert.equal(draws(), 1);
  await other.run("logReview('monthly')");
  assert.equal(draws(), 0);
  assert.notEqual(page.node('#rev-monthly').textContent, 'never');
  other.node('#stop-slider').value = 80;
  other.node('#stop-slider').fire('input');
  await other.node('#stop-slider').fire('change');
  assert.equal(draws(), 1);
  assert.equal(page.run('riskOf({ entry_cash: 200 })'), 160);
  other.run(`openEditor(${JSON.stringify(KEY)})`);
  await other.node('#m-clear').fire('click');
  assert.equal(draws(), 1);
});

test('a note whose news arrives after its save is drawn then', async () => {
  const { page, db } = await online({ [MONTH]: { notes: {} } });
  countDraws(page);
  db.quiet = true;
  await write(page, KEY, 'x');
  assert.equal(page.node('#overlay').classList.contains('open'), false);
  assert.equal(page.get('draws'), 0);
  db.watching[0].next(db.snapshot());
  assert.equal(page.get('draws'), 1);
  assert.match(page.node('#prog-pct').textContent, /^1 \//);
});

test('a click on a journal row opens its note', () => {
  const page = openPage(PAGE);
  const body = page.node('#journal-table tbody');
  let drawn = ''; let rows = []; // new rows each time the table is written, as in a browser
  body.querySelectorAll = (selector) => {
    assert.equal(selector, 'tr');
    if (drawn !== body.innerHTML) {
      drawn = body.innerHTML;
      rows = [...drawn.matchAll(/data-id="([^"]+)"/g)].map(([, id]) => (
        { dataset: { id }, addEventListener(kind, act) { this[kind] = act; } }));
    }
    return rows;
  };
  body.innerHTML = '';
  page.run('renderAll()');
  const row = body.querySelectorAll('tr')[1];
  row.click();
  assert.equal(page.node('#overlay').classList.contains('open'), true);
  assert.equal(page.get('editing'), row.dataset.id);
});

test('the tables empty when nothing matches', () => {
  const page = openPage(PAGE);
  page.run("fSym='NO SUCH SYMBOL'; renderJournalTable()");
  assert.equal(page.rows('journal-table'), 0);
  page.run('allTrades=[]; renderAll()');
  assert.equal(page.rows('daily-table'), 0);
});

test('saving a note in a file draws the page once', async () => {
  const page = openPage(PAGE);
  countDraws(page);
  await write(page, KEY, 'x');
  assert.equal(page.get('draws'), 1);
});

// Each += on innerHTML has the browser read the whole table again, so a long one took seconds.
for (const table of ['journal', 'daily']) {
  test(`the ${table} table is written in one go`, () => {
    const page = openPage(PAGE);
    const body = page.node(`#${table}-table tbody`);
    let writes = 0;
    const { get, set } = Object.getOwnPropertyDescriptor(body, 'innerHTML');
    Object.defineProperty(body, 'innerHTML', { get, set(html) { writes++; set.call(this, html); } });
    page.run('renderAll()');
    assert.equal(writes, 1);
    assert.ok(page.rows(`${table}-table`) > 2);
  });
}

test('two devices do not undo each other', async () => {
  const db = database();
  const [{ page: first }, { page: second }] = [await online({}, { db }), await online({}, { db })];
  first.run(`openEditor(${JSON.stringify(KEY)})`);
  await write(second, OTHER, 'another trade');
  await write(second, KEY, 'the longer one');
  assert.match(first.node('#prog-pct').textContent, /^2 \//);
  first.node('#m-notes').value = 'short';
  await first.node('#m-save').fire('click');
  assert.match(first.node('#m-error').textContent, /Another window/);
  assert.equal(first.node('#m-notes').value, 'short');
  assert.equal(db.docs[MONTH].notes[KEY].notes, 'the longer one');
});

test('two devices adding the first notes and reviews of a month keep both', async () => {
  const { page: first, db } = await online();
  const { page: second } = await online({}, { db });
  const save = () => first.run(`writeNote(${JSON.stringify(KEY)}, {notes:'one', ts:1}, '')`);
  db.busy = true; // the other device is creating the month
  assert.match(await save(), /try again/);
  assert.deepEqual(db.docs, {});
  db.busy = false;
  db.onTurn = () => { db.docs[MONTH] = { notes: { [KEY.replace('DEMO', 'FAKE')]: { notes: 'two', ts: 1 } } }; };
  assert.equal(await save(), '');
  assert.deepEqual(Object.values(db.docs[MONTH].notes).map((n) => n.notes).sort(), ['one', 'two']);
  db.onTurn = () => {};
  await first.run("logReviewCascade('monthly')");
  await Promise.all([first.run("writeLog({reviews:[{type:'daily', at:'2026-01-01'}]})"),
    second.run("writeLog({reviews:[{type:'daily', at:'2026-01-02'}], stopPct:80})")]);
  assert.equal(Object.keys(db.docs['review-log'].reviews).length, 5);
  assert.equal(first.get('loadReviews()').length, 5);
});

test('a copy kept from an earlier visit is shown, and nothing is written from it', async () => {
  const db = Object.assign(database({ [MONTH]: { notes: { [KEY]: { ...NOTE, ts: 99 } } },
    'review-log': { reviews: { a: { type: 'monthly', at: '2026-01-01' } } } }), { slow: true });
  const before = structuredClone(db.docs);
  const { page, files } = await online({}, { db });
  const old = database({ [MONTH]: { notes: { [KEY]: NOTE } } });
  db.watching[0].next(old.snapshot(true));
  assert.match(page.node('#prog-pct').textContent, /^1 \//);
  assert.match(page.node('#notes-alert').textContent, /Loading the notes/);
  page.run(`openEditor(${JSON.stringify(KEY)})`);
  assert.equal(page.node('#m-notes').value, 'x');
  await page.node('#m-save').fire('click');
  assert.match(page.node('#m-error').textContent, /have not loaded/);
  await page.run("logReview('daily')");
  await page.run(`restoreNotes(${JSON.stringify(backupFile({ [KEY]: { notes: 'old', ts: 5 } }))})`);
  page.node('#save-notes').fire('click');
  await settle();
  assert.deepEqual(files, []);
  assert.deepEqual(db.docs, before);
});

test('saving and restoring leave the other notes of the month alone', async () => {
  const [second, third] = ['FAKE', 'TEST'].map((name) => KEY.replace('DEMO', name));
  const words = (db) => Object.values(db.docs).flatMap((d) => Object.values(d.notes || {})).map((n) => n.notes).sort();
  const { page, db } = await online({ [MONTH]: { notes: { [second]: { notes: 'b', ts: 1 } } } });
  await write(page, KEY, 'a');
  assert.deepEqual(words(db), ['a', 'b']);
  await page.run(`restoreNotes(${JSON.stringify(backupFile({ [third]: { notes: 'c', ts: 1 },
    [KEY.replace('DEMO', 'MORE')]: { notes: 'd', ts: 1 }, [OTHER]: { notes: 'e', ts: 1 } }))})`);
  assert.deepEqual(words(db), ['a', 'b', 'c', 'd', 'e']);
});

test('news still on its way does not cost a note or a review', async () => {
  const { page, db } = await online({ [MONTH]: { notes: {} } });
  db.quiet = true;
  db.docs[MONTH].notes[KEY] = { notes: 'from the phone', ts: 9 };
  await write(page, KEY, 'from here');
  assert.match(page.node('#m-error').textContent, /Another window/);
  assert.equal(db.docs[MONTH].notes[KEY].notes, 'from the phone');
  await page.run("logReview('weekly')");
  await page.run("logReview('daily')");
  const added = [{ type: 'monthly', at: '2026-01-01' }];
  await page.run(`restoreNotes(${JSON.stringify(backupFile({}, added))})`);
  assert.equal(Object.keys(db.docs['review-log'].reviews).length, 3);
});

test('a restore keeps a newer note another device saved a moment ago', async () => {
  const { page, db } = await online({ [MONTH]: { notes: {} } });
  db.docs[MONTH].notes[KEY] = { notes: 'from the phone', ts: 9 }; // not yet told to this page
  await page.run(`restoreNotes(${JSON.stringify(backupFile({ [KEY]: { notes: 'old', ts: 5 } }))})`);
  assert.equal(db.docs[MONTH].notes[KEY].notes, 'from the phone');
  assert.match(page.text('#status'), /0 notes restored\. 1 were already here/);
});

test('words typed while a note is being saved keep the editor open', async () => {
  const { page, db } = await online();
  page.run(`openEditor(${JSON.stringify(KEY)})`);
  page.node('#m-notes').value = 'first half';
  const saving = page.node('#m-save').fire('click');
  page.node('#m-notes').value = 'first half and the second';
  await saving;
  assert.equal(db.docs[MONTH].notes[KEY].notes, 'first half');
  assert.ok(page.node('#overlay').classList.contains('open'));
  assert.match(page.node('#m-error').textContent, /not saved yet/);
  await page.node('#m-save').fire('click');
  assert.equal(db.docs[MONTH].notes[KEY].notes, 'first half and the second');
  assert.ok(!page.node('#overlay').classList.contains('open'));
});

test('a trade opened again during its save cannot put the old words back', async () => {
  const { page, db } = await online({ [MONTH]: { notes: { [KEY]: NOTE } } });
  db.quiet = true;
  page.run(`openEditor(${JSON.stringify(KEY)})`);
  page.node('#m-notes').value = 'the new words';
  const saving = page.node('#m-save').fire('click');
  page.node('#m-cancel').fire('click');
  page.run(`openEditor(${JSON.stringify(KEY)})`);
  await saving;
  assert.equal(page.node('#m-notes').value, 'x');
  await page.node('#m-save').fire('click');
  assert.match(page.node('#m-error').textContent, /Another window/);
  assert.equal(db.docs[MONTH].notes[KEY].notes, 'the new words');
});

test('an address in an error is shown without what follows its question mark', () => {
  assert.equal(openPage(PAGE).run("why({message:'failed: /api/v1/x?userSecret=abc&b=1 (refused)'})"), 'failed: /api/v1/x (refused)');
});

test('a note claude.ai does not store stays in the open editor', async () => {
  const { page, db } = await online();
  db.broken = 'offline';
  await write(page, KEY, 'long thoughts');
  assert.match(page.node('#m-error').textContent, /did not store the note \(offline\)/);
  assert.equal(page.node('#m-notes').value, 'long thoughts');
  assert.equal(page.node('#overlay').classList.contains('open'), true);
  await page.run("logReview('daily')");
  assert.match(page.node('#notes-alert').textContent, /did not store the review log/);
});

test('until the notes arrive the page says so and saves nothing', async () => {
  const db = Object.assign(database({ [MONTH]: { notes: { [KEY]: NOTE } } }), { slow: true });
  const { page } = await online({}, { db });
  assert.match(page.node('#notes-alert').textContent, /Loading the notes/);
  await write(page, KEY, 'x');
  assert.match(page.node('#m-error').textContent, /have not loaded/);
  db.watching[0].next({ ...db.snapshot(true), docs: [], empty: true }); // an empty cache is not an answer
  assert.match(page.node('#notes-alert').textContent, /Loading the notes/);
  db.watching[0].next(db.snapshot());
  assert.equal(page.node('#notes-alert').textContent, '');
  await page.node('#m-save').fire('click');
  assert.match(page.node('#m-error').textContent, /Another window/);
  assert.deepEqual(db.docs[MONTH].notes[KEY], NOTE);
  db.watching[0].error({ code: 'permission_denied' });
  assert.match(page.node('#notes-alert').textContent, /stopped updating \(permission_denied\)/);
  page.node('#save-notes').fire('click');
  assert.match(page.text('#status'), /no file was saved/);
  const none = await online({}, { parts: { db: null } });
  assert.match(none.page.node('#notes-alert').textContent, /cannot be opened/);
});

test('files are saved through claude.ai, and notes are restored into the database', async () => {
  const { page, db, files } = await online({ [MONTH]: { notes: { [KEY]: NOTE } } });
  page.node('#save-notes').fire('click');
  page.node('#export-btn').fire('click');
  await settle();
  assert.deepEqual(files.map((f) => f.filename), ['options-journal-notes-2026-12-18.json', 'options-trade-journal.csv']);
  const cleared = { [KEY]: NOTE, [OTHER]: { notes: 'restored', ts: 5 } };
  await page.run(`restoreNotes(${JSON.stringify(backupFile(cleared))})`);
  assert.match(page.text('#status'), /1 notes restored\. 1 were already here/);
  assert.equal(db.docs[OTHER.split('|')[3].slice(0, 7)].notes[OTHER].notes, 'restored');
  assert.deepEqual(db.docs[MONTH].notes[KEY], NOTE);
});

test('on claude.ai the page refreshes when it opens, asking only for recent days', async () => {
  const asked = [];
  const { page } = await online({}, { parts: { mcp: snaptrade(undefined, asked) } });
  assert.match(page.html('#status'), /class="ok".*Refreshed/);
  assert.equal(page.node('#refresh-btn').disabled, false);
  const histories = asked.filter((a) => a.tool === 'snaptrade_get_activities');
  assert.equal(histories.length, page.config.accounts.length);
  for (const { server, account_id: id, start_date: start } of histories) {
    assert.equal(server, 'host:snaptrade');
    const days = REPLIES.activities[id].activities.map((a) => a.trade_date.slice(0, 10)).sort();
    assert.equal(Date.parse(days.at(-1)) - Date.parse(start), 7 * 86400000);
  }
});

test('without SnapTrade the page shows the snapshot and says why', async () => {
  const off = () => { throw Object.assign(new Error('no server'), { code: 'server_not_connected' }); };
  for (const mcp of [null, snaptrade(off)]) {
    const { page } = await online({}, { parts: { mcp } });
    assert.match(page.text('#status'), /^Snapshot .*works only in the Claude desktop app/);
    assert.equal(page.rows('journal-table'), thisYear(page).length);
  }
});

test('what the totals leave out is listed for the account and the year on screen', async () => {
  const page = openPage(PAGE);
  const shown = () => page.node('#left-out').style.display === 'block';
  const count = () => page.text('#left-out-count');
  assert.equal(page.rows('left-out-table'), 2); // the sample's lone close and its unreported expiry
  assert.equal(count(), 'From the broker: 2 entries are left out of the 2026 totals');
  assert.match(page.text('#left-out-table tbody'),
    /2026-03-20 Account A Sold 1 TEST 260417C00065000 \$80\.00 No It closes an option/);
  assert.match(page.text('#left-out-table tbody'),
    /2026-07-17 Account A Bought 1 FAKE 260717C00095000 -\$60\.00 No The option has expired/);
  page.node('#tabs').added[1].fire('click');
  assert.ok(!shown());
  page.node('#tabs').added[0].fire('click');
  assert.ok(shown());
  pickYear(page, '2025');
  assert.ok(!shown());
  pickYear(page, 'ALL');
  assert.ok(shown());
  assert.equal(count(), 'From the broker: 2 entries are left out of the totals');
  pickYear(page, '2026');

  // A refresh rebuilds the list. The ids of stored fills are in the page, so a repeat of one is seen.
  const total = page.kpi('kpi-ytd');
  await refresh(page, (reply) => {
    if (!reply.activities) return reply;
    const last = reply.activities.filter((a) => a.option_symbol).at(-1);
    if (reply.account_id !== page.config.accounts[0].id) {
      return { ...reply, activities: [...reply.activities, { ...last, id: 'other', type: 'BUY', option_type: '' }] };
    }
    return { ...reply, activities: [...reply.activities, { ...last, id: page.seed.history['Account A'].rows[0].id },
      { ...last, id: 'new', type: 'SELL', option_type: '' }] };
  });
  assert.equal(count(), 'From the broker: 3 entries are left out of the 2026 totals, and 1 entry is in doubt');
  assert.match(page.text('#left-out-table tbody'), /No The broker did not say/);
  assert.match(page.text('#left-out-table tbody'), /In doubt The history holds more than one copy/);
  assert.equal(page.kpi('kpi-ytd'), total);
  page.node('#tabs').added[1].fire('click');
  assert.equal(count(), 'From the broker: 1 entry is left out of the 2026 totals');
});

test('every reason a fill is listed has its words', () => {
  const page = openPage(PAGE);
  const words = {
    unmatched: 'No It closes an option, and no opening fill is left for it to close.',
    unmarked: 'No The broker did not say whether it opened or closed a position.',
    expired: 'No The option has expired, and the history does not say how it ended.',
    'no size': 'No The broker sent no number of contracts.',
    'event cash': 'Not its cash An option ends at $0 here, and the broker sent cash with this ending.',
    'no amount': 'In doubt The broker sent no amount, or $0 without a price of $0, so any trade it is in counts it as $0.',
    'no price': 'Not affected The broker sent no price. Profit comes from the cash, not the price.',
    repeated: 'In doubt The history holds more than one copy of it under one id, '
      + 'and each copy is matched like any other fill.',
  };
  assert.match(fs.readFileSync(PAGE, 'utf8'), /Cash<\/th><th>In the totals\?<\/th><th>Why it is here<\/th><\/tr>/);
  for (const [why, said] of Object.entries(words)) {
    page.run(`allLeftOut=[{...allLeftOut[0], why:${JSON.stringify(why)}, size:3}]; renderAll()`);
    assert.ok(page.text('#left-out-table tbody').endsWith(said), page.text('#left-out-table tbody'));
    assert.match(page.text('#left-out-table tbody'), /Sold 3 TEST/);
  }
  page.run(`allLeftOut=${JSON.stringify([...Object.keys(words), 'no price'])}.map((why)=>({...allLeftOut[0], why}));
    allLeftOut.push({...allLeftOut.at(-1), date:'2019-05-01'}); renderAll()`);
  assert.equal(page.text('#left-out-count'),
    'From the broker: 4 entries are left out of the 2026 totals, 3 entries are in doubt, and 2 entries have no price');
  page.run(`allLeftOut=[{...allLeftOut[0], date:'2019-05-01'}]; renderAll()`);
  assert.match(page.html('#year-pick'), /Closed in 2019/);
});

test('a refresh adds a new trade and takes a corrected one, without counting any twice', async () => {
  const page = openPage(PAGE);
  const [{ id }] = page.config.accounts;
  const { from } = page.seed.history['Account A'];
  const recent = REPLIES.activities[id].activities.filter((a) => a.trade_date >= from && a.option_symbol);
  assert.ok(recent.length > 0);
  const before = page.get('allTrades').length;
  const fill = (day, op, units, amount) => ({ ...structuredClone(recent[0]), trade_date: `${day}T00:00:00Z`,
    type: op.split('_')[0], option_type: op, units, amount,
    option_symbol: { ...recent[0].option_symbol, ticker: 'MOCK  270115C00050000', strike_price: 50, option_type: 'CALL',
      expiration_date: '2027-01-15', underlying_symbol: { symbol: 'MOCK' } } });
  let done = false;
  await refresh(page, (reply) => {
    if (!reply.activities || done) return reply;
    done = true;
    return { ...reply, activities: [...reply.activities, fill('2026-12-17', 'BUY_TO_OPEN', 1, -100), fill('2026-12-18', 'SELL_TO_CLOSE', -1, 160)] };
  });
  const after = page.get('allTrades');
  assert.equal(after.length, before + 1);
  assert.equal(after.find((t) => t.underlying === 'MOCK' && t.exit_date === '2026-12-18').trade_pl, 60);
});

test('a call that may work if repeated is repeated once', async () => {
  let calls = 0;
  const busy = { ...snaptrade(), async callTool() { calls += 1; throw Object.assign(new Error('busy'), { retryable: true, retryAfterMs: 1 }); } };
  const page = openPage(PAGE);
  page.window.server = busy;
  page.run('mcp=server');
  await page.run("ask('activities',{}).catch(()=>{})");
  assert.equal(calls, 2);
});

test('outside the desktop app the page says it cannot refresh', () => {
  const page = openPage(PAGE);
  assert.match(page.text('#status'), /works only in the Claude desktop app/);
  assert.equal(page.node('#refresh-btn').disabled, true);
});

// The second clock is in the next year, when the settings still ask for trades since 2026.
for (const now of ['2026-12-18T14:00:00Z', '2027-01-04T14:00:00Z']) {
  test(`refreshing with the same history changes nothing, on ${now.slice(0, 10)}`, async () => {
    const page = openPage(PAGE, { now, storage: withNotes({ [KEY]: NOTE }) });
    // Python rounds a price's profit to the cent and the browser does not, so both are rounded here.
    const sorted = (rows) => rows.map((r) => JSON.stringify(
      'pl' in r ? { ...r, pl: Math.round(r.pl * 1e4) / 1e4 } : r, Object.keys(r).sort())).sort();
    const everything = () => ['allTrades', 'allOpen', 'allOpenLots', 'allLive'].map((n) => sorted(page.get(n)));
    const before = everything();
    await refresh(page);
    assert.match(page.html('#status'), /class="ok".*Refreshed .*\(latest trade: [^)]+\)$/);
    assert.deepEqual(everything(), before);
    assert.match(page.node('#prog-pct').textContent, /^1 \//);
  });
}

test('refreshing replaces prices', async () => {
  const page = openPage(PAGE);
  const before = page.get('allLive');
  await refresh(page, (reply) => {
    for (const p of reply.option_positions || []) p.price += 1;
    return reply;
  });
  page.get('allLive').forEach((p, i) => assert.ok(Math.abs(p.pl - before[i].pl - 100 * p.units) < 0.001));
});

const failures = {
  'the call fails': () => { throw new Error('timeout'); },
  'an error comes back': () => ({ error: 'denied' }),
  'no positions arrive': (reply) => ({ ...reply, option_positions: [] }),
};
for (const [what, spoil] of Object.entries(failures)) {
  test(`old prices stay and are called old when ${what}`, async () => {
    const page = openPage(PAGE);
    page.run("allLive.push({ ...allLive[0], account: 'Account B' })");
    const [mine, theirs] = ['Account A', 'Account B'].map((a) => page.get('allLive').filter((p) => p.account === a));
    let first = true; // Account A is asked first
    await refresh(page, (reply, kind) => {
      if (kind !== 'option_positions') return reply;
      if (first) { first = false; return spoil(reply); }
      return { ...reply, option_positions: [] };
    });
    const before = mine;
    assert.equal(theirs.length, 1);
    assert.deepEqual(page.get('allLive'), before);
    assert.match(page.text('#status'), /some prices are missing or old for Account A/);
    assert.match(page.html('#status'), /class="err"/);
  });
}

test('a position with no price keeps its old one, and the others move', async () => {
  const page = openPage(PAGE);
  const before = page.get('allLive');
  await refresh(page, (reply) => {
    (reply.option_positions || []).forEach((p, i) => { p.price = i ? p.price + 1 : null; });
    return reply;
  });
  const after = page.get('allLive');
  assert.deepEqual(after[0], before[0]);
  assert.deepEqual(after.slice(1).map((p) => p.price), before.slice(1).map((p) => p.price + 1));
  assert.match(page.text('#status'), /some prices are missing or old for Account A/);
});

test('an open position the reply leaves out is not called complete', async () => {
  const page = openPage(PAGE);
  await refresh(page, (reply) => (
    reply.option_positions ? { ...reply, option_positions: reply.option_positions.slice(1) } : reply));
  assert.match(page.text('#status'), /some prices are missing or old for Account A/);
});

test('a position with no name is left out and not called complete', async () => {
  const page = openPage(PAGE);
  await refresh(page, (reply) => {
    if (reply.option_positions?.length) delete reply.option_positions[0].symbol.option_symbol.ticker;
    return reply;
  });
  assert.equal(page.get('allLive').length, 6);
  assert.match(page.text('#status'), /some prices are missing or old for Account A/);
});

test('an empty history does not clear an account that only has open positions', async () => {
  const page = openPage(PAGE);
  page.run('allTrades=[]');
  await refresh(page, (reply) => ({ ...reply, activities: [] }));
  assert.match(page.text('#status'), /Refresh failed/);
  assert.equal(page.rows('open-table'), 4);
});

test("the page gives each account's latest trade, before and after a refresh", async () => {
  // One account's history can lack today's fills while the other's has them.
  const page = openPage(PAGE);
  const { trades, lots } = page.opened;
  const days = (label) => [
    ...trades.filter((t) => t.account === label).map((t) => t.exit_date),
    ...lots.filter((l) => l.account === label).map((l) => l.date)].sort();
  const [a, b] = ['Account A', 'Account B'].map((label) => days(label).at(-1));
  assert.ok(page.text('#status').includes(`(latest trade: Account A ${a}, Account B ${b})`));
  let histories = 0;
  await refresh(page, (reply) => (reply.activities && ++histories === 1
    ? { ...reply, activities: reply.activities.filter((x) => !x.trade_date.startsWith(a)) } : reply));
  const [, after, other] = /latest trade: Account A (\S+), Account B (\S+)\)/.exec(page.text('#status'));
  assert.ok(after < a);
  assert.equal(other, b);
  page.run('allTrades=[]; allOpenLots=[]');
  assert.equal(page.run('throughDay()'), 'latest trade: Account A —, Account B —');
});

test('a history that lost trades is not called complete', async () => {
  const page = openPage(PAGE);
  await refresh(page, (reply) => (reply.activities ? { ...reply, activities: reply.activities.slice(0, 1) } : reply));
  assert.match(page.text('#status'), /the history is shorter than before/);
  await refresh(page, (reply) => { // asking again does not make it whole
    if (reply.activities) return { ...reply, activities: reply.activities.slice(0, 1) };
    return { ...reply, option_positions: reply.option_positions.slice(0, 1) };
  });
  assert.match(page.text('#status'), /the history is shorter than before.*, and some prices are missing or old for Account A/);
  await refresh(page);
  assert.doesNotMatch(page.text('#status'), /but/);
});

test('a failed or empty history says so and keeps the trades on screen', async () => {
  let histories = 0;
  const breaks = [
    () => { throw new Error('offline'); },
    (reply) => ({ ...reply, activities: [] }),
    // The second account fails after the first has answered.
    (reply) => { if (reply.activities && ++histories === 2) throw new Error('offline'); return reply; },
  ];
  for (const change of breaks) {
    const page = openPage(PAGE);
    await refresh(page, change);
    assert.match(page.text('#status'), /Refresh failed.*(offline|empty history)/);
    assert.equal(page.rows('journal-table'), thisYear(page).length);
  }
});
