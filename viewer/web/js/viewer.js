// assetscan viewer. Every request is relative ("api/..."), so the page works at
// / and under a prefix such as /assetscan/ behind the hub's nginx. The server
// reads the run folders; this page only shows them, uploads new run folders
// picked from a stick, and links to the CSV exports.

import STRINGS from './strings.js';
import {
  buildHash, consentState, facet, fold, groupRuns, matches, osFamily, parseHash, showTime, sortBy,
} from './model.js';

const $ = (id) => document.getElementById(id);
const pad = (n) => String(n).padStart(2, '0');
const LANGUAGES = { en: { name: 'English', tag: 'en' }, pt: { name: 'Português', tag: 'pt-BR' } };
const STORAGE_KEY = 'ui-lang'; // shared with the hub and portmap when they share an address

const SHEET = ['asset_id', 'serial_number', 'mac_addr_wifi', 'mac_addr_eth', 'mac_addr_extra', 'type', 'user_id',
  'department', 'model', 'manufacturer', 'os', 'extra_hw_info', 'key_type', 'hostname', 'acquired_in',
  'receipt_number', 'location', 'status', 'approved_to_connect', 'last_log_change'];
// Sheet columns assetscan never reads from the machine; the sheet fills them.
const NOT_COLLECTED = new Set(['asset_id', 'department', 'location', 'acquired_in', 'receipt_number', 'status', 'approved_to_connect']);
const HARDWARE = ['cpu', 'ram', 'disk', 'gpu', 'board', 'bios'];
const MACHINE_SEARCH = ['hostname', 'asset_id', 'serial_number', 'user_id', 'email', 'department', 'location', 'model',
  'manufacturer', 'os', 'mac_addr_wifi', 'mac_addr_eth', 'mac_addr_extra', 'cpu', 'key'];
const FILTERS = { type: 'type', os: 'os_family', mfr: 'manufacturer', dept: 'department', consent: 'consent' };
// A filter on a blank value is kept in the hash as "~".
const BLANK = '~';
const unblank = (v) => (v === BLANK ? '' : v);
const EXPORTS = ['hardware', 'software', 'software_detail', 'consent', 'extra_hw_info', 'other_information', 'hardware_history'];

const ui = {
  lang: detectLang(),
  status: null,
  machines: [],
  software: [],
  consents: [],
  loaded: false,
  error: '',
  open: new Set(), // software rows shown with their machines
  importing: false,
  importLog: [],
  delimiter: 'comma',
};
const details = new Map(); // machine key -> api/machine answer

// ---------------------------------------------------------------- language

function stored() {
  try { return localStorage.getItem(STORAGE_KEY); } catch { return null; }
}

function remember(code) {
  try { localStorage.setItem(STORAGE_KEY, code); } catch { /* lasts until the page is closed */ }
}

function detectLang() {
  const asked = new URLSearchParams(location.search).get('lang');
  if (asked in LANGUAGES) { remember(asked); return asked; }
  if (stored() in LANGUAGES) return stored();
  for (const tag of navigator.languages ?? [navigator.language]) {
    const base = String(tag).toLowerCase().split('-')[0];
    if (base in LANGUAGES) return base;
  }
  return 'en';
}

const t = (key, params = {}) =>
  (STRINGS[ui.lang][key] ?? STRINGS.en[key] ?? key).replace(/\{(\w+)\}/g, (m, n) => (n in params ? params[n] : m));
const when = (utc) => showTime(utc, LANGUAGES[ui.lang].tag);

// ---------------------------------------------------------------- dom

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === 'class') { if (value) node.className = value; }
    else if (key === 'dataset') Object.assign(node.dataset, value);
    else if (key === 'style') Object.assign(node.style, value); // CSSOM: the CSP refuses style attributes
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (value != null && value !== false) node.setAttribute(key, value === true ? '' : value);
  }
  node.append(...children.flat().filter((c) => c != null && c !== false));
  return node;
}

const dash = (v) => (v == null || v === '' ? '—' : String(v));
const state = (s, word) => el('span', { class: 'state', 'data-state': s }, word);
const consentWord = (a) => state(consentState(a), t(`consent.${a || 'none'}`));

function panel(title, { meta, id, head } = {}, ...body) {
  const titleId = `${id ?? fold(title).replace(/[^a-z0-9]+/g, '-')}-title`;
  return el('section', { class: 'panel', id, 'aria-labelledby': titleId },
    el('header', { class: 'panel__head' },
      el('h2', { class: 'panel__title', id: titleId }, title),
      head ?? (meta != null ? el('span', { class: 'panel__meta' }, meta) : null)),
    el('div', { class: 'panel__body' }, ...body));
}

function empty(text) {
  return el('p', { class: 'empty' }, text);
}

function link(hash, text, cls = 'pick') {
  return el('a', { class: cls, href: hash }, text);
}

const machineHash = (key) => buildHash({ machine: key });
// "HP" + "HP ProDesk 400" reads better as "HP ProDesk 400".
const modelName = (m) => (fold(m.model).startsWith(fold(m.manufacturer)) ? m.model : [m.manufacturer, m.model].filter(Boolean).join(' '));

function readout(label, value) {
  return el('div', { class: 'readout' }, el('span', { class: 'readout__value' }, value), el('span', { class: 'readout__label' }, label));
}

// A sortable table. columns: [{ key, label, num, cell(row) }]
function table(columns, rows, sort, onSort, label) {
  const head = columns.map((c) => {
    const active = sort && sort.key === c.key;
    const aria = active ? (sort.dir > 0 ? 'ascending' : 'descending') : null;
    const text = c.label;
    return el('th', { scope: 'col', class: c.num ? 'num' : null, 'aria-sort': onSort ? (aria ?? 'none') : null },
      onSort ? el('button', { class: 'sort', type: 'button', onclick: () => onSort(c.key) }, text,
        el('span', { class: 'sort__mark', 'aria-hidden': 'true' }, active ? (sort.dir > 0 ? '▲' : '▼') : '')) : text);
  });
  return el('div', { class: 'scroll' }, el('table', { class: 'data', 'aria-label': label },
    el('thead', {}, el('tr', {}, head)),
    el('tbody', {}, rows.map((r) => (r instanceof Node ? r : el('tr', {}, columns.map((c) => {
      const v = c.cell ? c.cell(r) : r[c.key];
      const blank = v == null || v === '';
      return el('td', { class: [c.num ? 'num' : '', blank ? 'dim' : '', c.cls ?? ''].filter(Boolean).join(' ') || null },
        blank ? '—' : v);
    })))))));
}

function searchBox(id, value, placeholder, oninput) {
  const input = el('input', { id, type: 'search', value: value ?? '', placeholder, 'aria-label': placeholder,
    autocomplete: 'off', spellcheck: 'false' });
  input.addEventListener('input', () => oninput(input.value));
  return el('label', { class: 'search' }, el('span', { class: 'search__label' }, t('find')), input, el('kbd', {}, '/'));
}

// ---------------------------------------------------------------- data

async function api(path) {
  const res = await fetch(`api/${path}`, { cache: 'no-store', signal: AbortSignal.timeout(30000) });
  let body;
  try { body = await res.json(); } catch { throw new Error(`HTTP ${res.status}`); }
  if (!res.ok) throw Object.assign(new Error(body.error || `HTTP ${res.status}`), { status: res.status });
  return body;
}

async function load() {
  try {
    const [status, machines, software, consents] = await Promise.all([
      api('status'), api('machines'), api('software'), api('consents')]);
    ui.status = status;
    ui.machines = machines.machines.map((m) => ({ ...m, os_family: osFamily(m.os) }));
    ui.software = software.software;
    ui.consents = consents.consents;
    ui.error = '';
    details.clear();
  } catch (err) {
    ui.error = err.message;
  }
  ui.loaded = true;
}

// ---------------------------------------------------------------- frame

function drawFrame() {
  document.documentElement.lang = LANGUAGES[ui.lang].tag;
  for (const node of document.querySelectorAll('[data-i18n]')) node.textContent = t(node.dataset.i18n);
  const lang = $('lang');
  lang.textContent = LANGUAGES[ui.lang === 'en' ? 'pt' : 'en'].name;
  lang.title = t('language');
  $('readouts').setAttribute('aria-label', t('totals'));
  $('nav').setAttribute('aria-label', t('views'));
  const s = ui.status;
  $('readouts').replaceChildren(...(s ? [
    readout(t('readout.machines'), pad(s.machines)),
    readout(t('readout.runs'), pad(s.runs)),
    readout(t('readout.programs'), pad(s.programs)),
  ] : []));
  const foot = [el('span', {}, `assetscan viewer ${s?.version ?? ''}`)];
  if (s) {
    foot.push(el('span', {}, t('foot.last', { when: s.last_run ? when(s.last_run) : '—' })));
    foot.push(el('span', {}, t('foot.declined', { n: s.declined })));
  }
  $('foot').replaceChildren(...foot);
  // Behind the hub the page sits under a path; served on its own (at /) there is no hub.
  $('hub-link').hidden = location.pathname === '/' || location.pathname === '/index.html';
}

function drawTabs(view) {
  const tabs = [['machines', t('tab.machines')], ['software', t('tab.software')], ['consent', t('tab.consent')],
    ['transfer', t('tab.transfer')]];
  const current = view === 'machine' ? 'machines' : view;
  $('tabs').replaceChildren(...tabs.map(([id, label]) =>
    el('a', { class: `tab${id === current ? ' active' : ''}`, href: buildHash({ view: id }),
      'aria-current': id === current ? 'page' : null }, label)));
}

function render() {
  const route = parseHash(location.hash);
  drawFrame();
  drawTabs(route.view);
  const root = $('view');
  root.setAttribute('aria-busy', ui.loaded ? 'false' : 'true');
  const parts = [];
  if (ui.error) parts.push(el('p', { class: 'notice notice--fault', role: 'alert' }, t('loadFailed', { error: ui.error })));
  if (!ui.loaded) parts.push(el('p', { class: 'notice' }, t('loading')));
  else if (route.view === 'machine') parts.push(...viewMachine(route));
  else if (route.view === 'software') parts.push(...viewSoftware(route));
  else if (route.view === 'consent') parts.push(...viewConsent(route));
  else if (route.view === 'transfer') parts.push(...viewTransfer());
  else parts.push(...viewMachines(route));
  const focused = document.activeElement?.id;
  const caret = document.activeElement?.selectionStart;
  root.replaceChildren(...parts);
  // Typing in a search box redraws the view; keep the caret where it was.
  if (focused && $(focused) && $(focused).tagName === 'INPUT') {
    $(focused).focus();
    if (caret != null) $(focused).setSelectionRange(caret, caret);
  }
}

// Changes the hash without adding a history entry for every key typed.
function update(patch, { push = false } = {}) {
  const next = { ...parseHash(location.hash), ...patch };
  if (next.view === 'machine') delete next.view;
  else delete next.machine;
  const hash = buildHash(next);
  if (push) location.hash = hash;
  else { history.replaceState(null, '', hash); render(); }
}

function sorter(route, defaults) {
  const sort = { key: route.sort || defaults.key, dir: route.dir === 'desc' ? -1 : route.dir === 'asc' ? 1 : defaults.dir };
  const onSort = (key) => update({ sort: key, dir: sort.key === key && sort.dir > 0 ? 'desc' : 'asc' });
  return { sort, onSort };
}

// ---------------------------------------------------------------- machines

function bars(title, field, param, route, rows) {
  const counts = facet(rows, field).slice(0, 8);
  const max = Math.max(1, ...counts.map((c) => c.count));
  return el('div', { class: 'facet' },
    el('h3', { class: 'group-title' }, title),
    counts.length ? el('ul', { class: 'bars' }, counts.map(({ value, count }) => {
      const on = route[param] === (value || BLANK);
      return el('li', {},
        el('button', { class: 'bar', type: 'button', 'aria-pressed': on ? 'true' : 'false',
          onclick: () => update({ [param]: on ? undefined : value || BLANK }) },
        el('span', { class: 'bar__label' }, value || t('blank')),
        el('span', { class: 'bar__track', 'aria-hidden': 'true' }, el('span', { class: 'bar__fill', style: { width: `${(count / max) * 100}%` } })),
        el('span', { class: 'bar__count' }, String(count))));
    })) : empty(t('none')));
}

function viewMachines(route) {
  const all = ui.machines;
  if (!all.length) {
    return [panel(t('tab.machines'), {}, empty(t('machines.empty')),
      el('p', { class: 'hint' }, link(buildHash({ view: 'transfer' }), t('machines.goImport')))) ];
  }
  const active = Object.entries(FILTERS).filter(([p]) => route[p] != null);
  const filtered = all.filter((m) => active.every(([p, f]) => (m[f] ?? '') === unblank(route[p]))
    && matches(m, route.q, MACHINE_SEARCH));
  const { sort, onSort } = sorter(route, { key: 'hostname', dir: 1 });
  const rows = sortBy(filtered, sort.key, sort.dir);

  const chips = active.map(([p]) => el('button', { class: 'chip', type: 'button', onclick: () => update({ [p]: undefined }),
    title: t('filter.remove') }, `${t(`filter.${p}`)}: ${unblank(route[p]) || t('blank')} ✕`));

  const columns = [
    { key: 'hostname', label: 'hostname', cell: (m) => link(machineHash(m.key), m.hostname || m.key) },
    { key: 'asset_id', label: 'asset_id' },
    { key: 'type', label: 'type' },
    { key: 'model', label: 'model', cell: (m) => modelName(m), cls: 'wrap' },
    { key: 'os', label: 'os', cls: 'wrap' },
    { key: 'user_id', label: 'user_id' },
    { key: 'department', label: 'department' },
    { key: 'collected_utc', label: t('col.lastScan'), cell: (m) => when(m.collected_utc), cls: 'time' },
    { key: 'programs', label: t('col.programs'), num: true },
    { key: 'consent', label: t('col.consent'), cell: (m) => consentWord(m.consent) },
  ];

  return [
    panel(t('machines.breakdown'), { meta: t('machines.breakdownHint') },
      el('div', { class: 'facets' },
        bars(t('filter.type'), 'type', 'type', route, all),
        bars(t('filter.os'), 'os_family', 'os', route, all),
        bars(t('filter.mfr'), 'manufacturer', 'mfr', route, all),
        bars(t('filter.dept'), 'department', 'dept', route, all))),
    panel(t('tab.machines'), { meta: t('count', { shown: rows.length, total: all.length }) },
      el('div', { class: 'toolbar' }, searchBox('q', route.q, t('machines.search'), (q) => update({ q })), chips),
      rows.length ? table(columns, rows, sort, onSort, t('tab.machines')) : empty(t('noMatch'))),
  ];
}

// ---------------------------------------------------------------- one machine

function pairs(entries, { notCollected } = {}) {
  return el('dl', { class: 'pairs' }, entries.map(([k, v]) => el('div', { class: 'pair' },
    el('dt', {}, k),
    el('dd', { class: v ? null : 'dim' }, v ? String(v) : (notCollected?.has(k) ? t('machine.fromSheet') : '—')))));
}

function viewMachine(route) {
  const key = route.machine;
  const back = el('p', { class: 'crumbs' }, link(buildHash({ view: 'machines' }), `◀ ${t('machine.back')}`, 'hub-link hub-link--dark'));
  const d = details.get(key);
  if (!d) {
    api(`machine?key=${encodeURIComponent(key)}`)
      .then((answer) => { details.set(key, answer); render(); })
      .catch((err) => { details.set(key, { error: err.message }); render(); });
    return [back, el('p', { class: 'notice' }, t('loading'))];
  }
  if (d.error) return [back, el('p', { class: 'notice notice--fault' }, d.error)];

  const hw = d.hardware;
  const latestConsent = d.consents.at(-1);
  const out = [back,
    panel(hw.hostname || key, {
      id: 'machine',
      head: latestConsent ? consentWord(latestConsent.accepted) : null,
    },
    el('p', { class: 'line' },
      el('span', {}, key), el('span', {}, t('machine.lastScan', { when: when(d.collected_utc) })),
      el('span', {}, t('machine.runs', { n: d.runs.length })),
      d.collected_by ? el('span', {}, t('machine.by', { who: d.collected_by })) : null,
      el('span', {}, d.elevated ? t('machine.admin') : t('machine.notAdmin'))),
    d.warnings.length ? el('ul', { class: 'problems problems--warn' }, d.warnings.map((w) => el('li', {}, w))) : null),
    panel(t('machine.sheet'), { meta: t('machine.sheetHint') },
      pairs(SHEET.map((k) => [k, hw[k]]), { notCollected: NOT_COLLECTED })),
  ];
  const extra = HARDWARE.filter((k) => d.extra_hw[k]);
  if (extra.length) out.push(panel(t('machine.hardware'), {}, pairs(extra.map((k) => [k, d.extra_hw[k]]))));
  const other = Object.entries(d.other_info).filter(([, v]) => v);
  if (other.length) out.push(panel('other_information', { meta: t('machine.otherHint') }, pairs(other)));

  const sw = d.software.filter((r) => matches(r, route.sq, ['name', 'publisher', 'version']));
  out.push(panel(t('tab.software'), { meta: t('count', { shown: sw.length, total: d.software.length }) },
    el('div', { class: 'toolbar' }, searchBox('sq', route.sq, t('software.search'), (sq) => update({ sq }))),
    sw.length ? table([
      { key: 'name', label: 'name', cls: 'strong' }, { key: 'version', label: 'version' }, { key: 'publisher', label: 'publisher' },
      { key: 'install_date', label: 'install_date' }, { key: 'architecture', label: 'architecture' },
      { key: 'scope', label: 'scope' }, { key: 'source', label: 'source' },
    ], sortBy(sw, 'name'), null, null, t('tab.software')) : empty(t('noMatch'))));

  if (d.changes) {
    const c = d.changes;
    const items = [
      ...c.added.map((x) => el('li', { 'data-change': 'added' }, `${x.name} ${x.version}`)),
      ...c.removed.map((x) => el('li', { 'data-change': 'removed' }, `${x.name} ${x.version}`)),
      ...c.changed.map((x) => el('li', { 'data-change': 'changed' }, `${x.name} ${x.from} → ${x.to}`)),
    ];
    out.push(panel(t('machine.changes', { when: when(c.since) }), {
      meta: t('machine.changesCount', { added: c.added.length, removed: c.removed.length, changed: c.changed.length }) },
    items.length ? el('ul', { class: 'changes' }, items) : empty(t('machine.noChanges'))));
  }

  out.push(panel(t('machine.history'), {},
    table([
      { key: 'collected_utc', label: t('col.when'), cell: (r) => when(r.collected_utc), cls: 'time' },
      { key: 'user_id', label: 'user_id' },
      { key: 'programs', label: t('col.programs'), num: true },
      { key: 'name', label: t('col.folder'), cls: 'dim' },
    ], d.runs, null, null, t('machine.history')),
    d.consents.length ? table([
      { key: 'consent_date', label: 'consent_date', cls: 'time' }, { key: 'email', label: 'email' },
      { key: 'accepted', label: 'accepted', cell: (r) => consentWord(r.accepted) }, { key: 'method', label: 'method' },
    ], [...d.consents].reverse(), null, null, t('tab.consent')) : null));
  return out;
}

// ---------------------------------------------------------------- software

function viewSoftware(route) {
  const all = ui.software;
  const total = ui.machines.length;
  if (!all.length) return [panel(t('tab.software'), {}, empty(t('software.empty')))];
  const names = new Map(ui.machines.map((m) => [m.key, m.hostname || m.key]));
  const filtered = all.filter((s) => matches(s, route.q, ['name', 'publisher']));
  const { sort, onSort } = sorter(route, { key: 'machines', dir: -1 });
  const rows = [];
  for (const s of sortBy(filtered, sort.key, sort.dir)) {
    const open = ui.open.has(s.name);
    const toggle = () => { if (open) ui.open.delete(s.name); else ui.open.add(s.name); render(); };
    rows.push(el('tr', { 'aria-current': open ? 'true' : null },
      el('td', { class: 'strong' }, el('button', { class: 'pick', type: 'button', 'aria-expanded': open ? 'true' : 'false', onclick: toggle }, s.name)),
      el('td', { class: s.publisher ? null : 'dim' }, dash(s.publisher)),
      el('td', { class: 'num' }, el('span', { class: 'meter' },
        el('span', { class: 'meter__track', 'aria-hidden': 'true' }, el('span', { class: 'meter__fill', style: { width: `${(s.machines / Math.max(1, total)) * 100}%` } })),
        `${s.machines}/${total}`)),
      el('td', {}, s.versions.slice(0, 3).map((v) => el('span', { class: 'tag' }, `${v.version || '?'} ×${v.machines}`)),
        s.versions.length > 3 ? el('span', { class: 'tag tag--more' }, `+${s.versions.length - 3}`) : null)));
    if (open) {
      rows.push(el('tr', { class: 'sub' }, el('td', { colspan: '4' },
        el('ul', { class: 'hosts' }, s.keys.map((k) => el('li', {}, link(machineHash(k), names.get(k) ?? k)))))));
    }
  }
  const columns = [
    { key: 'name', label: 'title' }, { key: 'publisher', label: 'publisher' },
    { key: 'machines', label: t('col.machines'), num: true }, { key: 'versions', label: t('col.versions') },
  ];
  return [panel(t('tab.software'), { meta: t('count', { shown: filtered.length, total: all.length }) },
    el('p', { class: 'hint' }, t('software.hint')),
    el('div', { class: 'toolbar' }, searchBox('q', route.q, t('software.search'), (q) => update({ q }))),
    filtered.length ? table(columns, rows, sort, onSort, t('tab.software')) : empty(t('noMatch')))];
}

// ---------------------------------------------------------------- consent

function viewConsent(route) {
  const all = ui.consents;
  if (!all.length) return [panel(t('tab.consent'), {}, empty(t('consent.empty')))];
  const counts = facet(all, 'accepted');
  const filtered = all.filter((c) => (route.answer == null || c.accepted === unblank(route.answer))
    && matches(c, route.q, ['hostname', 'user_id', 'email', 'asset_id', 'serial_number']));
  const { sort, onSort } = sorter(route, { key: 'collected_utc', dir: -1 });
  const columns = [
    { key: 'collected_utc', label: t('col.when'), cell: (c) => when(c.collected_utc), cls: 'time' },
    { key: 'hostname', label: 'hostname', cell: (c) => (c.known ? link(machineHash(c.key), c.hostname || c.key) : c.hostname) },
    { key: 'asset_id', label: 'asset_id' },
    { key: 'user_id', label: 'user_id' },
    { key: 'email', label: 'email' },
    { key: 'accepted', label: 'accepted', cell: (c) => consentWord(c.accepted) },
    { key: 'method', label: 'method' },
  ];
  return [panel(t('tab.consent'), { meta: t('count', { shown: filtered.length, total: all.length }) },
    el('p', { class: 'hint' }, t('consent.hint')),
    el('div', { class: 'toolbar' },
      searchBox('q', route.q, t('consent.search'), (q) => update({ q })),
      el('div', { class: 'chips', role: 'group', 'aria-label': t('col.consent') },
        counts.map(({ value, count }) => {
          const on = route.answer === (value || BLANK);
          return el('button', { class: 'chip', type: 'button', 'aria-pressed': on ? 'true' : 'false',
            onclick: () => update({ answer: on ? undefined : value || BLANK }) }, consentWord(value), ` ${count}`);
        }))),
    filtered.length ? table(columns, sortBy(filtered, sort.key, sort.dir), sort, onSort, t('tab.consent')) : empty(t('noMatch')))];
}

// ---------------------------------------------------------------- import and export

async function post(path, payload) {
  const res = await fetch(`api/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload), cache: 'no-store', signal: AbortSignal.timeout(60000) });
  let body;
  try { body = await res.json(); } catch { throw new Error(`HTTP ${res.status}`); }
  if (!res.ok) throw new Error(body.error || `HTTP ${res.status}`);
  return body;
}

async function importFiles(fileList) {
  const files = [...fileList];
  const byPath = new Map(files.map((f) => [f.webkitRelativePath || f.name, f]));
  const { runs, ignored } = groupRuns(byPath.keys());
  ui.importing = true;
  ui.importLog = [];
  const log = (s, text) => { ui.importLog.push({ s, text }); render(); };
  let known = new Set();
  try {
    known = new Set((await api('runs')).runs);
  } catch (err) {
    log('error', err.message);
  }
  const todo = [...runs].filter(([name]) => !known.has(name));
  log('running', t('import.found', { runs: runs.size, fresh: todo.length, ignored }));
  let ok = 0;
  let failed = 0;
  for (const [i, [name, paths]] of todo.entries()) {
    try {
      const contents = {};
      for (const p of paths) contents[p.split(/[\\/]/).at(-1)] = await byPath.get(p).text();
      const answer = await post('import', { run: name, files: contents });
      ok += answer.result === 'imported' ? 1 : 0;
      $('import-progress').textContent = t('import.progress', { n: i + 1, total: todo.length });
    } catch (err) {
      failed += 1;
      log('error', `${name}: ${err.message}`);
    }
  }
  log(failed ? 'warn' : 'ok', t('import.done', { ok, failed, skipped: runs.size - todo.length }));
  ui.importing = false;
  await load();
  render();
}

function viewTransfer() {
  const input = el('input', { type: 'file', id: 'pick', multiple: true, webkitdirectory: true, hidden: true });
  input.addEventListener('change', () => { if (input.files.length) importFiles(input.files); input.value = ''; });
  const pick = el('button', { class: 'btn btn--primary', type: 'button', disabled: ui.importing,
    onclick: () => input.click() }, t('import.pick'));

  const delim = el('fieldset', { class: 'field toggle' }, el('legend', { class: 'field__label' }, t('export.delimiter')),
    ['comma', 'semicolon'].map((d) => {
      const radio = el('input', { type: 'radio', name: 'delim', value: d, checked: ui.delimiter === d });
      radio.addEventListener('change', () => { ui.delimiter = d; render(); });
      return el('label', {}, radio, el('span', {}, t(`export.${d}`)));
    }));

  return [
    panel(t('import.title'), {},
      el('p', { class: 'hint' }, t('import.hint')),
      el('ol', { class: 'steps' }, [1, 2, 3].map((n) => el('li', {}, t(`import.step${n}`)))),
      el('div', { class: 'split' },
        el('p', { class: 'line', id: 'import-progress', role: 'status' }, ui.importing ? t('import.working') : ''),
        el('div', { class: 'actions' }, pick, input)),
      ui.importLog.length ? el('ul', { class: 'log' }, ui.importLog.map((l) => el('li', {}, state(l.s, ''), ' ', l.text))) : null,
      el('p', { class: 'hint hint--small' }, t('import.manual'))),
    panel(t('export.title'), {},
      el('p', { class: 'hint' }, t('export.hint')),
      delim,
      el('ul', { class: 'exports' }, EXPORTS.map((name) => el('li', { class: 'export' },
        el('a', { class: 'btn', href: `api/export/${name}.csv?delimiter=${ui.delimiter}`, download: `${name}.csv` }, `${name}.csv`),
        el('span', { class: 'export__text' }, t(`export.${name}`)))))),
  ];
}

// ---------------------------------------------------------------- start

async function main() {
  $('lang').addEventListener('click', () => {
    ui.lang = ui.lang === 'en' ? 'pt' : 'en';
    remember(ui.lang);
    render();
  });
  window.addEventListener('hashchange', render);
  document.addEventListener('keydown', (e) => {
    if (e.key !== '/' || e.ctrlKey || e.metaKey || e.altKey) return;
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) return;
    const box = document.querySelector('.search input');
    if (box) { e.preventDefault(); box.focus(); }
  });
  render();
  await load();
  render();
}

if (typeof document !== 'undefined' && document.getElementById('view')) main();
