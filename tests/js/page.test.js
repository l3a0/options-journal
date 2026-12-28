// What the built page shows, and what Refresh does. test_page.py builds the page and the
// replies these tests read, then runs them.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const { openPage } = require('./page.js');

const PAGE = process.env.JOURNAL_PAGE;
const REPLIES = JSON.parse(fs.readFileSync(process.env.JOURNAL_REPLIES, 'utf8'));
const NOTES = 'optionsTradeJournal.v1';
const REVIEWS = 'optionsTradeJournal.reviews.v1';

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
const settle = (page) => page.run('refreshFromSnaptrade()');

test('every table and total is filled from the snapshot', () => {
  const page = openPage(PAGE);
  assert.equal(page.rows('journal-table'), page.seed.trades.length);
  assert.equal(page.rows('open-table'), page.seed.open_positions.length);
  for (const table of ['weekly-table', 'daily-table', 'top-winners', 'holdtime-table', 'premium-table',
    'capture-structure', 'structure-table']) {
    assert.ok(page.rows(table) >= 1, `${table} is empty`);
  }
  const total = page.seed.trades.reduce((sum, t) => sum + t.trade_pl, 0);
  const shown = page.node('#kpi-ytd').querySelector('.value').textContent;
  assert.equal(shown, page.run(`fmt$(${total})`));
});

test('account names come from the settings', () => {
  const page = openPage(PAGE);
  const labels = page.config.accounts.map((a) => a.label);
  assert.deepEqual(page.node('#tabs').added.map((tab) => tab.dataset.acct), labels);
  for (const label of labels) assert.ok(page.node('#subtitle').textContent.includes(label));
});

// A note is stored under this key. If the key's parts change, every note already written stops
// showing, and nothing else fails.
test('a note stays attached to its trade', () => {
  const key = 'Account A|DEMO 220/230C 04-17|2026-03-02|2026-03-12|Short|3#0';
  const note = { setup: 'Bear Call Spread', mistakes: ['Oversized'], grade: 'A', plan: 'yes',
    emotion: 2, pop: 70, rolled: false, risk: 330, notes: 'x', ts: 1 };
  const page = openPage(PAGE, { storage: { [NOTES]: JSON.stringify({ [key]: note }) } });
  assert.match(page.node('#prog-pct').textContent, /^1 \//);
  assert.match(page.text('#mistake-table tbody'), /Oversized 1 \$165\.00 0\.50R/);
  assert.match(page.text('#setup-table tbody'), /Bear Call Spread/);
  assert.match(page.text('#emotion-table tbody'), /Tilted/);
});

test('two trades with the same details get different keys', () => {
  const page = openPage(PAGE);
  const keys = page.run(`(() => { const t = { account: 'A', market: 'M', entry_date: 'd',
    exit_date: 'e', side: 'Long', size: 1 }; const two = [{ ...t }, { ...t }]; assignIds(two);
    return two.map((x) => x.tradeId).join(); })()`);
  assert.equal(keys, 'A|M|d|e|Long|1#0,A|M|d|e|Long|1#1');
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

test('refreshing with the same history changes no trade', async () => {
  const page = openPage(PAGE, { cowork: snaptrade() });
  await settle(page);
  assert.match(page.html('#status'), /Live/);
  const before = page.seed.trades.map((t) => `${t.account} ${t.market} ${t.exit_date} ${t.size}`);
  const after = JSON.parse(page.run('JSON.stringify(allTrades)'))
    .map((t) => `${t.account} ${t.market} ${t.exit_date} ${t.size}`);
  assert.deepEqual(after.sort(), before.sort());
});

test('refreshing replaces prices, and keeps the old ones when none arrive', async () => {
  const page = openPage(PAGE);
  const snapshot = page.html('#openrisk-table tbody');
  const refresh = async (change) => {
    page.run('window').cowork = snaptrade(change);
    await settle(page);
    return page.html('#openrisk-table tbody');
  };
  const live = await refresh((reply) => {
    for (const p of reply.option_positions || []) p.price *= 1.5;
    return reply;
  });
  assert.notEqual(live, snapshot);
  const kept = await refresh((reply) => (reply.option_positions ? { ...reply, option_positions: [] } : reply));
  assert.equal(kept, live);
});

test('a failed refresh says so and keeps the trades on screen', async () => {
  const cowork = { callMcpTool: async () => { throw new Error('offline'); } };
  const page = openPage(PAGE, { cowork });
  await settle(page);
  assert.match(page.text('#status'), /Refresh failed.*offline/);
  assert.equal(page.rows('journal-table'), page.seed.trades.length);
});
