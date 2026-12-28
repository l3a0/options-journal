// Runs a built page's own scripts against a small stand-in for the browser.
//
// The clock is fixed, because the page asks for today's date when it refreshes and the sample's
// open options would otherwise expire.
const fs = require('fs');
const vm = require('vm');

const NOW = Date.parse('2026-12-18T15:00:00Z');
class FixedDate extends Date {
  constructor(...args) { super(...(args.length ? args : [NOW])); }
  static now() { return NOW; }
}

function element(id) {
  const children = {};
  const classes = new Set();
  return {
    id, className: '', innerHTML: '', textContent: '', value: '', dataset: {}, style: {}, added: [],
    classList: {
      add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c),
      toggle: (c, on = !classes.has(c)) => (on ? classes.add(c) : classes.delete(c)),
    },
    addEventListener() {}, removeChild() {}, remove() {}, setAttribute() {},
    getAttribute: () => null, getContext: () => ({}),
    appendChild(child) { this.added.push(child); },
    querySelector(selector) { return (children[selector] ??= element(`${id} ${selector}`)); },
    querySelectorAll: () => [],
  };
}

function openPage(file, { storage = {}, cowork } = {}) {
  const html = fs.readFileSync(file, 'utf8');
  const data = (id) => html.split(`id="${id}">`)[1].split('</script>')[0];
  const nodes = {};
  const at = (selector) => (nodes[selector] ??= element(selector));
  for (const id of ['seed-data', 'journal-config']) at(`#${id}`).textContent = data(id);
  const kept = { ...storage };
  const quiet = { log() {}, warn() {}, error() {} };
  const window = {
    document: {
      getElementById: (id) => at(`#${id}`), querySelector: at, querySelectorAll: () => [],
      createElement: element,
    },
    Chart: class { destroy() {} },
    localStorage: {
      getItem: (k) => kept[k] ?? null, setItem: (k, v) => { kept[k] = String(v); },
      removeItem: (k) => { delete kept[k]; },
    },
    Date: FixedDate, console: quiet, cowork, setTimeout, clearTimeout,
  };
  window.window = window;
  vm.createContext(window);
  const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
  if (scripts.length !== 2) throw new Error(`expected the engine and the app, got ${scripts.length}`);
  for (const code of scripts) vm.runInContext(code, window);
  return {
    seed: JSON.parse(data('seed-data')),
    config: JSON.parse(data('journal-config')),
    kept,
    run: (code) => vm.runInContext(code, window),
    html: (selector) => at(selector).innerHTML,
    text: (selector) => at(selector).innerHTML.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim(),
    node: at,
    rows: (table) => {
      const body = at(`#${table} tbody`).innerHTML;
      return body.includes('class="empty"') ? 0 : (body.match(/<tr/g) || []).length;
    },
  };
}

module.exports = { openPage };
