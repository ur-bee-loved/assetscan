import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import STRINGS from '../js/strings.js';
import {
  buildHash, compare, consentState, facet, fold, groupRuns, isRunName, matches, osFamily, parseHash, showTime, sortBy,
} from '../js/model.js';

const placeholders = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

test('both languages have the same keys and placeholders', () => {
  assert.deepEqual(Object.keys(STRINGS.pt).sort(), Object.keys(STRINGS.en).sort());
  for (const key of Object.keys(STRINGS.en)) {
    assert.deepEqual(placeholders(STRINGS.pt[key]), placeholders(STRINGS.en[key]), key);
  }
});

test('every key the page looks up exists', () => {
  const page = readFileSync(new URL('../js/viewer.js', import.meta.url), 'utf8');
  const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
  const keys = new Set([...page.matchAll(/\bt\('([\w.]+)'/g)].map((m) => m[1]));
  for (const m of html.matchAll(/data-i18n="([\w.]+)"/g)) keys.add(m[1]);
  for (const prefix of ['consent.yes', 'consent.no', 'consent.skipped', 'consent.none']) keys.add(prefix);
  for (const p of ['type', 'os', 'mfr', 'dept', 'consent']) keys.add(`filter.${p}`);
  for (const n of [1, 2, 3]) keys.add(`import.step${n}`);
  for (const e of ['comma', 'semicolon', 'hardware', 'software', 'software_detail', 'consent', 'extra_hw_info',
    'other_information', 'hardware_history']) keys.add(`export.${e}`);
  for (const key of keys) assert.ok(key in STRINGS.en, key);
});

test('groupRuns keeps run folders with a meta.json and ignores the rest', () => {
  const { runs, ignored } = groupRuns([
    'assetscan-data/runs/20261201T120000Z_PC_SN-1/meta.json',
    'assetscan-data/runs/20261201T120000Z_PC_SN-1/software_detail.csv',
    'assetscan-data/runs/20261201T120000Z_PC_SN-1/notes.txt',
    'assetscan-data/runs/20261202T120000Z_PC.partial/meta.json',
    'assetscan-data/runs/20261203T120000Z_PC_SN-2/run.log',
    'assetscan-data/hardware.csv',
    'assetscan-data/collections.log',
  ]);
  assert.deepEqual([...runs.keys()], ['20261201T120000Z_PC_SN-1']);
  assert.equal(runs.get('20261201T120000Z_PC_SN-1').length, 2);
  assert.equal(ignored, 5);
});

test('groupRuns accepts the runs folder or one run folder picked directly', () => {
  assert.deepEqual([...groupRuns(['runs/A_B_SN-1/meta.json']).runs.keys()], ['A_B_SN-1']);
  assert.deepEqual([...groupRuns(['A_B_SN-1/meta.json']).runs.keys()], ['A_B_SN-1']);
  assert.equal(groupRuns(['stick/other/A_B_SN-1/meta.json']).runs.size, 0);
});

test('run names', () => {
  assert.ok(isRunName('20261215T133000Z_SW-ENG-01_SN-PF3ABC12'));
  assert.ok(isRunName('20261215T133000Z-1a2b3c_PC_HN-PC'));
  for (const bad of ['../x', '.x', 'a b', 'x.partial', '', 'a'.repeat(161)]) assert.ok(!isRunName(bad), bad);
});

test('consent states', () => {
  assert.equal(consentState('yes'), 'ok');
  assert.equal(consentState('no'), 'error');
  assert.equal(consentState('skipped'), 'empty');
  assert.equal(consentState(''), 'idle');
});

test('search ignores case and accents and needs every word', () => {
  const m = { hostname: 'SW-ENG-01', department: 'Administração', user_id: 'ana.souza' };
  assert.ok(matches(m, 'administracao ana', ['hostname', 'department', 'user_id']));
  assert.ok(!matches(m, 'administracao carlos', ['hostname', 'department', 'user_id']));
  assert.ok(matches(m, '   ', ['hostname']));
  assert.equal(fold('ÁÉÎÕÇ'), 'aeioc');
});

test('facet counts values, most frequent first', () => {
  assert.deepEqual(facet([{ t: 'A' }, { t: 'B' }, { t: 'A' }, {}], 't'),
    [{ value: 'A', count: 2 }, { value: '', count: 1 }, { value: 'B', count: 1 }]);
});

test('osFamily groups editions and builds', () => {
  assert.equal(osFamily('Windows 11 Pro 24H2 (26100)'), 'Windows 11');
  assert.equal(osFamily('Microsoft Windows 10 Pro'), 'Windows 10');
  assert.equal(osFamily('Windows Server 2022 Standard'), 'Windows Server 2022');
  assert.equal(osFamily(''), '');
});

test('sorting puts blanks last and numbers in order', () => {
  const rows = [{ h: 'PC10' }, { h: '' }, { h: 'PC9' }];
  assert.deepEqual(sortBy(rows, 'h').map((r) => r.h), ['PC9', 'PC10', '']);
  assert.deepEqual(sortBy(rows, 'h', -1).map((r) => r.h), ['PC10', 'PC9', '']);
  assert.ok(compare({ n: 2 }, { n: 10 }, 'n') < 0);
});

test('hash round trip', () => {
  assert.deepEqual(parseHash(buildHash({ view: 'software', q: 'chrome' })), { view: 'software', q: 'chrome' });
  assert.equal(parseHash('#machine=SN-1').view, 'machine');
  assert.equal(parseHash('#view=nope').view, 'machines');
  assert.equal(buildHash({ view: 'machines', q: '', os: undefined }), '#view=machines');
});

test('times in the page language order', () => {
  const utc = '2026-12-15T13:30:00Z';
  const d = new Date(utc);
  const hm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  assert.ok(showTime(utc, 'pt-BR').endsWith(hm) && /^\d\d\/\d\d\/2026 /.test(showTime(utc, 'pt-BR')));
  assert.ok(/^2026-\d\d-\d\d /.test(showTime(utc, 'en')));
  assert.equal(showTime('', 'en'), '');
  assert.equal(showTime('bad', 'en'), 'bad');
});
