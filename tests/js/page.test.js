// What the built page shows, how it keeps notes, and what Refresh does. test_page.py builds the
// page and the replies these tests read, then runs them.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const { openPage } = require('./page.js');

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
const write = (page, id, words) => {
  page.run(`openEditor(${JSON.stringify(id)})`);
  page.node('#m-notes').value = words;
  page.node('#m-save').fire('click');
};

// SnapTrade's replies arrive as JSON text inside JSON text, which is how the app hands them over.
const wrap = (reply) => {
  const text = JSON.stringify(reply);
  return { content: [{ type: 'text', text }], structuredContent: { result: text }, isError: false };
};
function snaptrade(change = (reply) => reply) {
  return {
    async callMcpTool(name, { account_id: id }) {
      const kind = name.replace('mcp__snaptrade__snaptrade_get_', '');
      return wrap(change(structuredClone(REPLIES[kind][id]), kind));
    },
  };
}
const refresh = async (page, change) => {
  page.window.cowork = snaptrade(change);
  await page.run('refreshFromSnaptrade()');
};

test('every table and total is filled from the snapshot', () => {
  const page = openPage(PAGE);
  assert.equal(page.rows('journal-table'), page.seed.trades.length);
  assert.equal(page.rows('open-table'), page.seed.open_positions.length);
  for (const table of ['weekly-table', 'daily-table', 'top-winners', 'holdtime-table', 'premium-table',
    'capture-structure', 'structure-table']) {
    assert.ok(page.rows(table) >= 1, `${table} is empty`);
  }
  const total = page.seed.trades.reduce((sum, t) => sum + t.trade_pl, 0);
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
  page.run(`allTrades=${JSON.stringify(FIVE)}.map(enrich); assignIds(allTrades); renderAll()`);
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
  assert.match(page.text('#premium-table tbody'), /10\.2%/); // kept 170 of 1,660 collected
  page.node('#tabs').added[1].fire('click');
  assert.equal(page.kpi('kpi-ytd'), '-$50.00');
  assert.equal(page.rows('journal-table'), 2);
});

test('year to date starts again in January', () => {
  const page = openPage(PAGE, { now: '2027-01-08T14:00:00Z' });
  assert.equal(page.kpi('kpi-ytd'), '$0.00');
  assert.equal(page.rows('journal-table'), page.seed.trades.length);
});

test('the calendar shows every trading day', () => {
  const page = openPage(PAGE);
  const days = new Set(page.seed.trades.map((t) => t.exit_date));
  for (const day of days) assert.ok(page.html('#calendar').includes(`title="${day}: `), day);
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
    ACCOUNTS[${JSON.stringify(bad)}]='x'; ACCOUNT_COLORS[${JSON.stringify(bad)}]=${JSON.stringify(bad)}; assignIds(allTrades);
    ann={[allTrades[0].tradeId]:{setup:${JSON.stringify(bad)},grade:${JSON.stringify(bad)},
      mistakes:[${JSON.stringify(bad)}],emotion:${JSON.stringify(bad)}}}; renderAll()`);
  const drawn = ['#journal-table tbody', '#open-table tbody', '#openrisk-table tbody', '#risk-alert',
    '#daily-table tbody', '#underlying-table tbody', '#structure-table tbody', '#setup-table tbody',
    '#mistake-table tbody', '#capture-structure tbody', '#top-winners tbody', '#top-losers tbody',
    '#report-header', '#chart-legend', '#f-struct'];
  for (const place of drawn) {
    assert.ok(page.node(place), `${place} is not on the page`);
    assert.doesNotMatch(page.html(place), /<img|"'|"&#39;|&#34;'/, place);
  }
  assert.match(page.html('#journal-table tbody'), /&#60;img/);
  page.run('allTrades=[]; allOpenLots=[]');
  for (const broken of ['mcp__snaptrade__snaptrade_get_option_positions', 'mcp__snaptrade__snaptrade_get_activities']) {
    page.window.cowork = { callMcpTool: async (name) => {
      if (name === broken) throw new Error(bad);
      return wrap({ activities: [], option_positions: [] });
    } };
    await page.run('refreshFromSnaptrade()');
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

test('saving a note keeps every other note, and clearing removes only its own', () => {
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
  page.node('#m-save').fire('click');
  const wrote = { setup: 'Calendar', notes: 'closed early', mistakes: ['FOMO'], grade: 'B', plan: 'no',
    emotion: 7, pop: 65, risk: 120, rolled: true, ts: Date.parse('2026-12-18T14:00:00Z') };
  assert.deepEqual(saved(page), { [KEY]: NOTE, [OTHER]: wrote });
  page.run(`openEditor(${JSON.stringify(KEY)})`);
  assert.equal(page.node('#m-notes').value, 'x');
  page.run(`openEditor(${JSON.stringify(OTHER)})`);
  assert.deepEqual(['#m-setup', '#m-notes', '#m-pop', '#m-risk'].map((id) => page.node(id).value),
    ['Calendar', 'closed early', 65, 120]);
  page.node('#m-clear').fire('click');
  assert.deepEqual(saved(page), { [KEY]: NOTE });
});

test('opening a note and saving it untouched changes nothing in it', () => {
  const full = { ...NOTE, mistakes: ['Oversized', 'FOMO'], rolled: true };
  const page = openPage(PAGE, { storage: withNotes({ [KEY]: full }) });
  page.run(`openEditor(${JSON.stringify(OTHER)})`); // so that nothing is left over from a blank form
  page.run(`openEditor(${JSON.stringify(KEY)})`);
  page.node('#m-save').fire('click');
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

test('the editor opens on the stored note, not on what this window remembers', () => {
  const first = openPage(PAGE, { storage: withNotes({ [KEY]: NOTE }) });
  const newer = { ...NOTE, notes: 'from the other window' };
  first.kept[NOTES] = JSON.stringify({ [KEY]: newer });
  first.run(`openEditor(${JSON.stringify(KEY)})`);
  assert.equal(first.node('#m-notes').value, 'from the other window');
  first.node('#m-save').fire('click');
  assert.equal(saved(first)[KEY].notes, 'from the other window');
});

test('a second window does not undo the first window\'s notes', () => {
  const kept = {};
  const [first, second] = [openPage(PAGE, { kept }), openPage(PAGE, { kept })];
  write(first, KEY, 'from the first');
  write(second, OTHER, 'from the second');
  assert.deepEqual(Object.values(saved(second)).map((n) => n.notes), ['from the first', 'from the second']);
  first.tell('storage', { key: NOTES });
  assert.match(first.node('#prog-pct').textContent, /^2 \//);
});

for (const act of ['#m-save', '#m-clear']) {
  test(`a note another window changed is not undone by ${act}`, () => {
    const kept = {};
    const [first, second] = [openPage(PAGE, { kept }), openPage(PAGE, { kept })];
    first.run(`openEditor(${JSON.stringify(KEY)})`);
    write(second, KEY, 'the longer one');
    first.tell('storage', { key: NOTES });
    first.node('#m-notes').value = 'short';
    first.node(act).fire('click');
    assert.equal(saved(first)[KEY].notes, 'the longer one');
    assert.match(first.node('#m-error').textContent, /Another window/);
    assert.equal(first.node('#m-notes').value, 'short');
    write(first, KEY, 'after reading it');
    assert.equal(saved(first)[KEY].notes, 'after reading it');
  });
}

test('with storage switched off the page says so', () => {
  const page = openPage(PAGE, { off: true });
  assert.equal(page.rows('journal-table'), page.seed.trades.length);
  assert.match(page.node('#notes-alert').textContent, /notes .* cannot be read.*review log .* cannot be read/);
  write(page, KEY, 'x');
  assert.match(page.node('#m-error').textContent, /cannot be read/);
});

test('a review the browser refuses to store says so', () => {
  const today = JSON.stringify([{ type: 'daily', at: '2026-12-18T13:00:00Z' }]);
  for (const [type, log] of [['daily', '[]'], ['weekly', today], ['monthly', today]]) {
    const page = openPage(PAGE, { full: true, storage: { [REVIEWS]: log } });
    page.run(`logReviewCascade('${type}')`);
    assert.match(page.node('#notes-alert').textContent, /refused to store the review/, type);
    assert.equal(page.node(`#rev-${type}`).textContent, 'never');
  }
});

for (const broken of ['{"half":', '[]', 'null', '7']) {
  test(`saved notes that cannot be read are never written over: ${broken}`, () => {
    const page = openPage(PAGE, { storage: { [NOTES]: broken } });
    assert.match(page.node('#notes-alert').textContent, /cannot be read/);
    write(page, KEY, 'new');
    assert.equal(page.kept[NOTES], broken);
    assert.match(page.node('#m-error').textContent, /cannot be read/);
  });
}

test('a note the browser refuses to store stays in the open editor', () => {
  const page = openPage(PAGE, { full: true });
  write(page, KEY, 'long thoughts');
  assert.match(page.node('#m-error').textContent, /refused/);
  assert.equal(page.node('#overlay').classList.contains('open'), true);
  assert.equal(page.node('#m-notes').value, 'long thoughts');
  assert.match(page.node('#prog-pct').textContent, /^0 \//);
});

test('a note whose trade is gone is counted and exported', () => {
  const lost = 'Account A|DEMO  261120P00200000|2026-10-01|2026-10-09|Short|1#0';
  const older = 'Account A|DEMO  250620P00200000|2025-06-01|2025-06-09|Short|1#0';
  const page = openPage(PAGE, {
    storage: withNotes({ [KEY]: NOTE, [lost]: { notes: 'where did it go', risk: 777 }, [older]: { notes: 'last year' } }),
  });
  assert.match(page.node('#notes-alert').textContent, /^1 note matches no trade/);
  page.node('#export-btn').fire('click');
  for (const words of ['where did it go', 'last year', '"Oversized"', '"777"', '"330"']) assert.ok(page.window.exported.includes(words));
  assert.equal(page.window.exported.split('\n').length, 1 + page.seed.trades.length + 2);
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

test('a review is logged once a day, and a monthly one covers the shorter ones', () => {
  const page = openPage(PAGE);
  const logged = () => JSON.parse(page.kept[REVIEWS] || '[]').map((r) => r.type).sort().join();
  page.run("ensureReviewed('daily')");
  page.run("ensureReviewed('daily')");
  assert.equal(logged(), 'daily');
  page.run("logReviewCascade('monthly')");
  assert.equal(logged(), 'daily,monthly,weekly');
  assert.equal(page.node('#last-review').textContent, '2026-12-18');
});

test('a review warning goes away once a review can be stored', () => {
  const page = openPage(PAGE, { full: true });
  page.run("logReviewCascade('daily')");
  assert.notEqual(page.node('#notes-alert').textContent, '');
  page.makeRoom();
  page.run("logReviewCascade('daily')");
  assert.equal(page.node('#notes-alert').textContent, '');
});

test('a review counts for the local day, and an unreadable log is left alone', () => {
  const now = process.env.TZ === 'Asia/Tokyo' ? '2026-12-16T20:00:00Z' : '2026-12-18T03:00:00Z';
  const page = openPage(PAGE, { now });
  write(page, KEY, 'late');
  assert.equal(page.node('#last-review').textContent, '2026-12-17');
  assert.equal(page.node('#review-streak').textContent, '1 day(s)');
  for (const broken of ['[{', 'null', '{}']) {
    const other = openPage(PAGE, { storage: { [REVIEWS]: broken } });
    other.run("logReviewCascade('weekly')");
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
  const { trades, open_lots: lots } = page.seed;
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
  await refresh(page, (reply) => (reply.activities ? { ...reply, activities: reply.activities.slice(0, 90) } : reply));
  assert.match(page.text('#status'), /the history is shorter than before/);
  await refresh(page, (reply) => { // asking again does not make it whole
    if (reply.activities) return { ...reply, activities: reply.activities.slice(0, 90) };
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
    assert.equal(page.rows('journal-table'), page.seed.trades.length);
  }
});
