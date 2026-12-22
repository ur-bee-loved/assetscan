// Functions without DOM access, shared by the page and web/tests (node --test).

// The files a run folder may hold; the server refuses anything else.
export const RUN_FILES = new Set([
  'meta.json', 'details.json', 'run.log', 'consent.csv', 'hardware.csv', 'extra_hw_info.csv',
  'other_information.csv', 'software_detail.csv', 'software.csv',
]);
const RUN_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,159}$/;

export const isRunName = (name) => RUN_NAME.test(name) && !name.endsWith('.partial');

// Files picked from a folder (their webkitRelativePath), grouped by run folder.
// A file belongs to a run when it sits directly in a folder named like a run,
// and that folder is inside "runs" or is the folder that was picked.
export function groupRuns(paths) {
  const runs = new Map();
  let ignored = 0;
  for (const path of paths) {
    const parts = String(path).split(/[\\/]/).filter(Boolean);
    const file = parts.at(-1);
    const run = parts.at(-2);
    const inRuns = parts.length === 2 || parts.at(-3) === 'runs';
    if (parts.length >= 2 && inRuns && isRunName(run) && RUN_FILES.has(file)) {
      if (!runs.has(run)) runs.set(run, []);
      runs.get(run).push(path);
    } else {
      ignored += 1;
    }
  }
  for (const [name, files] of runs) {
    if (!files.some((p) => p.split(/[\\/]/).at(-1) === 'meta.json')) {
      runs.delete(name);
      ignored += files.length;
    }
  }
  return { runs, ignored };
}

// Consent answers: the state word's CSS state.
export function consentState(accepted) {
  switch (accepted) {
    case 'yes': return 'ok';
    case 'no': return 'error';
    case 'skipped': return 'empty';
    default: return 'idle';
  }
}

// Every word of the query must appear in one of the fields (case and accents ignored).
export const fold = (s) => String(s ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

export function matches(record, query, fields) {
  const words = fold(query).split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const hay = fields.map((f) => fold(record[f])).join('\n');
  return words.every((w) => hay.includes(w));
}

// Count of records per value of one field, most frequent first; blanks are counted as ''.
export function facet(records, field) {
  const counts = new Map();
  for (const r of records) {
    const v = String(r[field] ?? '').trim();
    counts.set(v, (counts.get(v) ?? 0) + 1);
  }
  return [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([value, count]) => ({ value, count }));
}

// "Windows 11 Pro 24H2 (26100)" -> "Windows 11", so the breakdown groups editions and builds.
export function osFamily(os) {
  const m = /^(?:Microsoft\s+)?(Windows\s+(?:Server\s+)?\d+(?:\.\d+)?)/i.exec(String(os ?? '').trim());
  return m ? m[1].replace(/\s+/g, ' ') : String(os ?? '').trim();
}

export function compare(a, b, key, dir = 1) {
  const x = a[key];
  const y = b[key];
  if (typeof x === 'number' && typeof y === 'number') return (x - y) * dir;
  const sx = String(x ?? '');
  const sy = String(y ?? '');
  if (!sx !== !sy) return sx ? -1 : 1;
  return sx.localeCompare(sy, undefined, { numeric: true, sensitivity: 'base' }) * dir;
}

export function sortBy(records, key, dir = 1) {
  return [...records].sort((a, b) => compare(a, b, key, dir));
}

// The hash holds the view and its state: #view=software&q=chrome, #machine=SN-123.
export function parseHash(hash) {
  const p = new URLSearchParams(String(hash ?? '').replace(/^#/, ''));
  const out = Object.fromEntries(p);
  if (out.machine) out.view = 'machine';
  if (!['machines', 'machine', 'software', 'consent', 'transfer'].includes(out.view)) out.view = 'machines';
  return out;
}

export function buildHash(state) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(state)) if (v != null && v !== '') p.set(k, v);
  return `#${p}`;
}

// ISO 8601 UTC ("2026-12-15T13:30:00Z") in the browser's zone, in the page language's order.
export function showTime(utc, tag = 'en') {
  const d = new Date(utc);
  if (!utc || Number.isNaN(d.getTime())) return String(utc ?? '');
  const p = (n) => String(n).padStart(2, '0');
  const date = tag.startsWith('pt') ? `${p(d.getDate())}/${p(d.getMonth() + 1)}/${d.getFullYear()}`
    : `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
  return `${date} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
