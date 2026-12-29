// Opens a built page the way a browser does, and prints its trade count and total.
// Run it before the page goes anywhere: node tests/js/totals.js <page>
const { openPage } = require('./page.js');

const page = openPage(process.argv[2], { now: new Date().toISOString() });
const shown = page.get('viewTrades().map((t)=>t.trade_pl)');
const total = shown.reduce((sum, pl) => sum + pl, 0);
console.log(`${shown.length} trades closed in ${page.config.year}, ${total.toFixed(2)} in all, ${page.run('throughDay()')}`);
