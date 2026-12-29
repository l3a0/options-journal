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
  let inner = '';
  let words = '';
  return {
    id, value: '', dataset: {}, style: {}, added: [],
    // Setting either one replaces the element's whole content.
    get textContent() { return words; },
    set textContent(text) { words = String(text); inner = ''; this.added = []; },
    get innerHTML() { return inner; },
    set innerHTML(html) { inner = html; words = ''; this.added = []; },
    get className() { return [...classes].join(' '); },
    set className(names) { classes.clear(); names.split(' ').filter(Boolean).forEach((c) => classes.add(c)); },
    classList: {
      add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c),
      toggle: (c, on = !classes.has(c)) => (on ? classes.add(c) : classes.delete(c)),
    },
    addEventListener(kind, act) { heard[kind] = act; },
    fire(kind) { return (heard[kind] || this[`on${kind}`])?.call(this, { target: this }); },
    removeChild() {}, remove() {}, setAttribute() {}, click() {},
    getAttribute: () => null, getContext: () => ({}),
    appendChild(child) { this.added.push(child); },
    querySelector(selector) { return (children[selector] ??= element(`${id} ${selector}`)); },
    querySelectorAll: () => [],
  };
}

function openPage(file, { storage = {}, kept = { ...storage }, claude, now = '2026-12-18T14:00:00Z', full = false, off = false } = {}) {
  const html = fs.readFileSync(file, 'utf8');
  const data = (id) => html.split(`id="${id}">`)[1].split('</script>')[0];
  const nodes = {};
  const at = (selector) => {
    const id = /^#([\w-]+)/.exec(selector)[1];
    if (!html.includes(`id="${id}"`)) return null;
    if (/\.on$/.test(selector)) return all(selector)[0] ?? null;
    return (nodes[selector] ??= element(selector.replace(/^#/, '')));
  };
  const all = (selector) => {
    if (selector === '#tabs .tab') return [at('#tab-all'), ...at('#tabs').added];
    // The editor's buttons, read from the page, and the chips it adds itself.
    const [, id, kind, on] = /^#([\w-]+) (button|\.chip)(\.on)?$/.exec(selector) || [];
    if (!id) return [];
    const found = kind === '.chip' ? at(`#${id}`).added : (nodes[`${id} buttons`] ??= buttons(id));
    return found.filter((node) => !on || node.classList.contains('on'));
  };
  const buttons = (id) => {
    const markup = html.split(`id="${id}">`)[1].split('</div>')[0];
    return [...markup.matchAll(/<button data-(\w)="(\w+)"/g)].map(([, key, value]) => (
      Object.assign(element(value), { dataset: { [key]: value } })));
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
      getItem: (k) => { if (off) throw new Error('storage is off'); return kept[k] ?? null; },
      setItem: (k, v) => { if (full || off) throw new Error('storage is full'); kept[k] = String(v); },
    },
    addEventListener(kind, act) { listeners[kind] = act; },
    Date: clock(Date.parse(now)), console: { log() {}, warn() {}, error() {} }, claude, setTimeout, clearTimeout,
  };
  window.window = window;
  vm.createContext(window);
  const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
  if (scripts.length !== 2) throw new Error(`expected the engine and the app, got ${scripts.length}`);
  for (const code of scripts) vm.runInContext(code, window);
  const text = (selector) => (at(selector).innerHTML || at(selector).textContent)
    .replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
  const get = (code) => JSON.parse(vm.runInContext(`JSON.stringify(${code})`, window));
  return {
    window, kept, makeRoom: () => { full = false; }, text, all,
    seed: JSON.parse(data('seed-data')),
    config: JSON.parse(data('journal-config')),
    run: (code) => vm.runInContext(code, window),
    get,
    opened: { trades: get('allTrades'), lots: get('allOpenLots'), positions: get('allOpen') }, // before any refresh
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

// Stands in for the page's database on claude.ai. Two pages may share one. Like the real one, it
// gives a document's fields back in its own order, and update() refuses a document that is not
// there and leaves the fields it is not given. While `quiet`, no page hears of a write, as when
// the news of it is still on its way.
function database(docs = {}) {
  const inOrder = (v) => (v && typeof v === 'object' && !Array.isArray(v)
    ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, inOrder(v[k])])) : v);
  const isMap = (v) => v && typeof v === 'object' && !Array.isArray(v);
  const merge = (old, add) => Object.fromEntries([...new Set([...Object.keys(old), ...Object.keys(add)])]
    .map((k) => [k, !(k in add) ? old[k] : isMap(old[k]) && isMap(add[k]) ? merge(old[k], add[k]) : add[k]]));
  const watching = [];
  const read = (id) => ({ id, exists: id in docs, data: () => (id in docs ? inOrder(docs[id]) : undefined) });
  const snapshot = (fromCache = false) => {
    const all = Object.keys(docs).map(read);
    return { docs: all, size: all.length, empty: !all.length, metadata: { fromCache } };
  };
  const write = async (id, next) => {
    if (db.broken) throw Object.assign(new Error(db.broken), { code: 'unavailable' });
    docs[id] = structuredClone(next);
    if (!db.quiet) watching.forEach((w) => w.next(snapshot()));
  };
  const turns = {};
  const db = {
    docs, watching, snapshot, broken: '', busy: false, quiet: false, onTurn() {},
    collection: (name) => {
      if (name !== 'notes') throw new TypeError(name);
      return {
        doc: (id) => ({
          get: async () => read(id),
          set: (data) => write(id, data),
          acquire: async ({ holder }) => {
            db.onTurn();
            return { acquired: !db.busy && (turns[id] ??= holder) === holder };
          },
          update: async (data) => {
            if (!(id in docs)) throw Object.assign(new Error('no such document'), { code: 'invalid_argument' });
            return write(id, merge(docs[id], data));
          },
        }),
        onSnapshot(next, error) { watching.push({ next, error }); if (!db.slow) next(snapshot()); },
      };
    },
  };
  return db;
}

const settle = () => new Promise((done) => { setTimeout(done, 5); });

module.exports = { openPage, database, settle };
