// Runs a built page's own scripts against a small stand-in for the browser.
//
// Looking up an element the page does not have gives null, as a browser does. The clock is fixed
// unless a test moves it, because the page asks for today's date.
const fs = require('fs');
const vm = require('vm');

function clock(now) {
  return class extends Date {
    constructor(...args) { super(...(args.length ? args : [now])); }
    static now() { return now; }
  };
}

function element(id) {
  const children = {};
  const classes = new Set();
  const heard = {};
  return {
    id, className: '', innerHTML: '', textContent: '', value: '', dataset: {}, style: {}, added: [],
    classList: {
      add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c),
      toggle: (c, on = !classes.has(c)) => (on ? classes.add(c) : classes.delete(c)),
    },
    addEventListener(kind, act) { heard[kind] = act; },
    fire(kind) { heard[kind].call(this, { target: this }); },
    removeChild() {}, remove() {}, setAttribute() {}, click() {},
    getAttribute: () => null, getContext: () => ({}),
    appendChild(child) { this.added.push(child); },
    querySelector(selector) { return (children[selector] ??= element(`${id} ${selector}`)); },
    querySelectorAll: () => [],
  };
}

function openPage(file, { storage = {}, kept = { ...storage }, cowork, now = '2026-12-18T15:00:00Z', full = false } = {}) {
  const html = fs.readFileSync(file, 'utf8');
  const data = (id) => html.split(`id="${id}">`)[1].split('</script>')[0];
  const nodes = {};
  const picked = {};   // what a test says is chosen, such as the grade button that is on
  const at = (selector) => {
    const id = /^#([\w-]+)/.exec(selector)[1];
    if (!html.includes(`id="${id}"`)) return null;
    if (/\.on$/.test(selector)) return picked[selector] ?? null;
    return (nodes[selector] ??= element(selector));
  };
  const all = (selector) => {
    if (selector === '#tabs .tab') return [at('#tab-all'), ...at('#tabs').added];
    return picked[selector] ?? [];
  };
  for (const id of ['seed-data', 'journal-config']) at(`#${id}`).textContent = data(id);
  const listeners = {};
  const window = {
    document: {
      getElementById: (id) => at(`#${id}`), querySelector: at, querySelectorAll: all,
      createElement: element,
    },
    Chart: class { destroy() {} },
    Blob: class { constructor(parts) { window.exported = parts.join(''); } },
    URL: { createObjectURL: () => '', revokeObjectURL() {} },
    localStorage: {
      getItem: (k) => kept[k] ?? null,
      setItem: (k, v) => { if (full) throw new Error('storage is full'); kept[k] = String(v); },
    },
    addEventListener(kind, act) { listeners[kind] = act; },
    Date: clock(Date.parse(now)), console: { log() {}, warn() {}, error() {} }, cowork,
  };
  window.window = window;
  vm.createContext(window);
  const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
  if (scripts.length !== 2) throw new Error(`expected the engine and the app, got ${scripts.length}`);
  for (const code of scripts) vm.runInContext(code, window);
  const text = (selector) => (at(selector).innerHTML || at(selector).textContent)
    .replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
  return {
    window, kept, picked, text,
    seed: JSON.parse(data('seed-data')),
    config: JSON.parse(data('journal-config')),
    run: (code) => vm.runInContext(code, window),
    get: (code) => JSON.parse(vm.runInContext(`JSON.stringify(${code})`, window)),
    tell: (kind, event) => listeners[kind](event),
    html: (selector) => at(selector).innerHTML,
    node: at,
    kpi: (id) => at(`#${id}`).querySelector('.value').textContent,
    rows: (table) => {
      const body = at(`#${table} tbody`).innerHTML;
      return body.includes('class="empty"') ? 0 : (body.match(/<tr/g) || []).length;
    },
  };
}

module.exports = { openPage };
