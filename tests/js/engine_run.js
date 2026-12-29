// Runs the page's engine on the JSON given on stdin and prints what it built, for test_parity.py.
const path = require('path');
const engine = require(path.join(__dirname, '../../src/options_journal/web/engine.js'));
const { activities, today, year } = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = {};
for (const [label, rows] of Object.entries(activities)) {
  const built = engine.buildTrades(rows, label, { today, year });
  out[label] = { trades: built.trades, open_positions: built.openPositions, open_lots: built.openLots, left_out: built.leftOut };
}
process.stdout.write(JSON.stringify(out));
