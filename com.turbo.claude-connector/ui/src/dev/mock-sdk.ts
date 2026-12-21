// Local development only: never part of the build (see main.ts).
// Same shape and failure modes as the real SDK (docs/frontend.md §16).
//
// In the browser console:
//   localStorage.mockMode = 'empty' | 'error' | 'slow' | ''   then reload
//   mock.reset()                     back to the seed data
import type { QueryParams, TrickSdk } from '../lib/sdk';
import type { Day, Key, Sync, Tokens, TrickCalls } from '../lib/api';

const GOOD = 'sk-ant-';
const ADMIN = 'sk-ant-admin';

interface StoredKey extends Omit<Key, 'masked'> {
  key: string;
}

interface Db {
  next: number;
  keys: StoredKey[];
  admin: { key: string; last_sync: Sync | null } | null;
  /** Whether usage_synced has run: until then there is no usage to show. */
  synced: boolean;
  /** messages calls, newest last. Older saved mocks lack it. */
  calls?: Call[];
}

interface Call {
  ts: number;
  trick_id: string;
  model: string;
  input: number;
  output: number;
  ok: boolean;
}

const MODELS = [
  { id: 'claude-opus-4-6', name: 'Claude Opus 4.6' },
  { id: 'claude-sonnet-4-6', name: 'Claude Sonnet 4.6' },
  { id: 'claude-haiku-4-5', name: 'Claude Haiku 4.5' },
];

const KEY = 'mock-com.turbo.claude-connector';
const seed = (): Db => ({
  next: 2,
  keys: [
    {
      id: 'k1',
      label: 'Personal',
      key: 'sk-ant-api03-mock-1234',
      models: MODELS,
      last_test: { ok: true, at: 1_765_000_000 },
      created_at: 1_765_000_000,
    },
  ],
  admin: { key: 'sk-ant-admin01-mock-5678', last_sync: null },
  synced: true,
  calls: [
    ...Array.from({ length: 14 }, (_, i) => ({
      ts: 1_765_000_000 + i,
      trick_id: 'com.turbo.tugestion',
      model: 'claude-sonnet-4-6',
      input: 1_840,
      output: 620,
      ok: i !== 3,
    })),
    ...Array.from({ length: 5 }, (_, i) => ({
      ts: 1_765_000_100 + i,
      trick_id: 'com.turbo.grill-me',
      model: 'claude-haiku-4-5',
      input: 900,
      output: 410,
      ok: true,
    })),
  ].map((c) => ({ ...c, ts: Math.floor(Date.now() / 1000) - DAY + (c.ts % 1000) })),
});

const DAY = 86_400;
const iso = (unix: number) => new Date(unix * 1000).toISOString().slice(0, 10);

/** A believable day of usage that differs from day to day but is stable for a date. */
function dayOf(date: string, part = 1): Day {
  const seed = [...date].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 9973, 7);
  const t = (base: number) => Math.round(base * (0.6 + (seed % 80) / 100) * part);
  const tokens = {
    input: t(42_000),
    output: t(18_500),
    cache_read: t(160_000),
    cache_write: t(9_000),
  };
  return { date, ...tokens, total: Object.values(tokens).reduce((a, b) => a + b, 0) };
}

const zero = (date: string): Day => ({
  date,
  input: 0,
  output: 0,
  cache_read: 0,
  cache_write: 0,
  total: 0,
});

function sum(days: Day[]): Tokens {
  const total = (k: keyof Tokens) => days.reduce((a, d) => a + d[k], 0);
  return {
    input: total('input'),
    output: total('output'),
    cache_read: total('cache_read'),
    cache_write: total('cache_write'),
    total: total('total'),
  };
}

function usageStats(db: Db, tzOffset: string) {
  const offset = Number(tzOffset || '0');
  if (!Number.isInteger(offset)) return fail('tz_offset must be a whole number.');
  if (Math.abs(offset) > 840)
    return fail('tz_offset must be minutes east of UTC, between -840 and 840.');
  const now = Math.floor(Date.now() / 1000);
  const shift = offset * 60;
  const today = Math.floor((now + shift) / DAY) * DAY - shift;
  const hasData = Boolean(db.admin && db.synced);
  const days: Day[] = [];
  for (let day = today - 29 * DAY; day <= today; day += DAY) {
    const date = iso(day + shift);
    const part = day === today ? ((now - today) / DAY) * 0.8 : 1; // today so far, ~30 min late
    days.push(hasData ? dayOf(date, part) : zero(date));
  }
  const dayOfMonth = Number(iso(now).slice(8, 10));
  return {
    ok: true,
    admin_key: db.admin ? { masked: mask(db.admin.key) } : null,
    last_sync: db.admin?.last_sync ?? null,
    usage_through: hasData ? Math.floor(now / 3600) * 3600 - 3600 : null,
    today: days[29],
    yesterday: days[28],
    last_7_days: sum(days.slice(-7)),
    last_30_days: sum(days),
    days,
    cost: {
      currency: 'USD',
      month_to_date: hasData ? Math.round((dayOfMonth - 1) * 412.37) / 100 : 0,
      last_month: hasData ? 131.94 : 0,
      through: hasData ? iso(now - DAY) : null,
    },
    calls: callsByTrick(db.calls ?? [], now - 30 * DAY),
  };
}

function callsByTrick(calls: Call[], since: number): TrickCalls[] {
  const by = new Map<string, TrickCalls>();
  for (const c of calls) {
    if (c.ts < since) continue;
    const row = by.get(c.trick_id) ?? {
      trick_id: c.trick_id,
      calls: 0,
      input: 0,
      output: 0,
      errors: 0,
    };
    row.calls += 1;
    row.input += c.input;
    row.output += c.output;
    row.errors += c.ok ? 0 : 1;
    by.set(c.trick_id, row);
  }
  return [...by.values()].sort((a, b) => b.calls - a.calls || a.trick_id.localeCompare(b.trick_id));
}

function listModels(db: Db) {
  const models = new Map<string, { id: string; name: string; key_ids: string[] }>();
  const fetched: number[] = [];
  for (const k of db.keys) {
    if (!k.models.length || !k.last_test) continue;
    fetched.push(k.last_test.at);
    for (const m of k.models) {
      const row = models.get(m.id) ?? { ...m, key_ids: [] };
      row.key_ids.push(k.id);
      models.set(m.id, row);
    }
  }
  return {
    ok: true,
    models: [...models.values()],
    fetched_at: fetched.length ? Math.min(...fetched) : null,
  };
}

/** Like the backend's messages: same checks and errors, and an echo for a reply. */
function messages(db: Db, input: Record<string, unknown>) {
  const trickId = String(input.trick_id ?? '').trim();
  const model = String(input.model ?? '').trim();
  if (!trickId) return fail('trick_id is required');
  if (!model) return fail('model is required');
  if (!db.keys.length) return fail('Add an Anthropic key in Claude Connector first.');
  let k = db.keys.find((c) => c.models.some((m) => m.id === model)) ?? db.keys[0];
  if (input.key_id) {
    const chosen = find(db, input.key_id);
    if (!chosen) return fail('Unknown key');
    k = chosen;
  }
  const raw = input.messages;
  if (raw == null || raw === '' || (Array.isArray(raw) && !raw.length))
    return fail('messages is required');
  if (typeof raw !== 'string' && !Array.isArray(raw))
    return fail('messages must be a list of messages or a string');
  const maxTokens = input.max_tokens ?? 1024;
  if (!Number.isInteger(maxTokens) || (maxTokens as number) < 1)
    return fail('max_tokens must be a positive integer');
  const ok = k.key.startsWith(GOOD) && MODELS.some((m) => m.id === model);
  const call = {
    ts: Math.floor(Date.now() / 1000),
    trick_id: trickId,
    model,
    input: 0,
    output: 0,
    ok,
  };
  (db.calls ??= []).push(call);
  if (!k.key.startsWith(GOOD)) return fail('Anthropic rejected this key (invalid x-api-key).');
  if (!ok) return fail(`model: ${model} (HTTP 404)`);
  call.input = 12;
  call.output = 7;
  const last = typeof raw === 'string' ? raw : JSON.stringify(raw[raw.length - 1]);
  return {
    ok: true,
    text: `Echo: ${last}`,
    model,
    stop_reason: 'end_turn',
    usage: { input: 12, output: 7 },
  };
}

const mask = (k: string) => (k.length > 12 ? `${k.slice(0, 7)}…${k.slice(-4)}` : '…');
const pub = ({ key, ...k }: StoredKey): Key => ({ ...k, masked: mask(key) });
const find = (db: Db, id: unknown) => db.keys.find((k) => k.id === id);
const fail = (error: string) => ({ ok: false, error });

type Handler = (db: Db, input: Record<string, unknown>) => unknown;

// Mirror manifest.json: one function per query and event.
const handlers: { query: Record<string, Handler>; event: Record<string, Handler> } = {
  query: {
    overview: (db) => ({
      ok: true,
      keys: db.keys.length,
      admin_key: Boolean(db.admin),
      usage_hours: db.synced ? 744 : 0,
    }),
    list_keys: (db) => ({ ok: true, keys: db.keys.map(pub) }),
    usage_stats: (db, { tz_offset }) => usageStats(db, String(tz_offset ?? '0')),
    list_models: (db) => listModels(db),
    // pana:mock-query (npm run trick:add inserts query handlers above this line)
  },
  event: {
    key_added: (db, { label, key }) => {
      const secret = String(key ?? '').trim();
      if (!secret) return fail('Key is required');
      const k: StoredKey = {
        id: `k${db.next++}`,
        label: String(label ?? '').trim() || `Key ${db.keys.length + 1}`,
        key: secret,
        models: [],
        last_test: null,
        created_at: Math.floor(Date.now() / 1000),
      };
      db.keys.push(k);
      return { ok: true, key: pub(k) };
    },
    key_deleted: (db, { key_id }) => {
      db.keys = db.keys.filter((k) => k.id !== key_id);
      return { ok: true };
    },
    // Keys that start with sk-ant- pass; anything else is rejected, like a bad key.
    key_tested: (db, { key_id }) => {
      const k = find(db, key_id);
      if (!k) return fail('Unknown key');
      const at = Math.floor(Date.now() / 1000);
      if (!k.key.startsWith(GOOD)) {
        const error = 'Anthropic rejected this key (invalid x-api-key).';
        k.last_test = { ok: false, at, error };
        return fail(error);
      }
      k.models = MODELS;
      k.last_test = { ok: true, at };
      return { ok: true, models: MODELS };
    },
    // Keys that start with sk-ant-admin read usage; anything else is rejected, like a bad key.
    admin_key_saved: (db, { key }) => {
      const secret = String(key ?? '').trim();
      if (!secret) return fail('Admin key is required');
      if (!secret.startsWith(ADMIN)) return fail('Anthropic rejected this admin key.');
      db.admin = { key: secret, last_sync: null };
      db.synced = false;
      return { ok: true, admin_key: { masked: mask(secret) } };
    },
    admin_key_deleted: (db) => {
      db.admin = null;
      db.synced = false;
      return { ok: true };
    },
    usage_synced: (db) => {
      if (!db.admin) return fail('Add an Admin API key on the Usage tab first.');
      db.admin.last_sync = { ok: true, at: Math.floor(Date.now() / 1000) };
      const hours = db.synced ? 49 : 744;
      db.synced = true;
      return { ok: true, hours, days: 50, complete: true };
    },
    messages: (db, input) => messages(db, input),
    // pana:mock-event (npm run trick:add inserts event handlers above this line)
  },
};

const read = (): Db => JSON.parse(localStorage.getItem(KEY) || 'null') || seed();
const write = (db: Db) => localStorage.setItem(KEY, JSON.stringify(db));
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

export function Trick({ id }: { id: string }): TrickSdk {
  async function run(kind: 'query' | 'event', name: string, input: Record<string, unknown>) {
    const mode = localStorage.getItem('mockMode') || '';
    await wait(mode === 'slow' ? 3000 : 150);
    if (mode === 'error') throw new Error('Request failed: 500');
    const fn = handlers[kind][name];
    if (!fn) throw new Error('Request failed: 404');
    const db: Db = mode === 'empty' ? { next: 1, keys: [], admin: null, synced: false } : read();
    const out = fn(db, input);
    if (kind === 'event' && mode !== 'empty') write(db);
    return structuredClone(out);
  }

  const sdk: TrickSdk = {
    id,
    query: (name: string, params: QueryParams = {}) =>
      run(
        'query',
        name,
        Object.fromEntries(Object.entries(params).map(([k, v]) => [k, String(v)])),
      ) as never,
    sendEvent: (name: string, payload: Record<string, unknown> = {}) =>
      run('event', name, payload) as never,
    notify: async (message: string) => console.info('[mock notify]', message),
  };

  Object.assign(window, {
    mock: {
      reset: () => {
        localStorage.removeItem(KEY);
        window.postMessage({ type: 'mano-trick-data-changed', trick_id: id }, '*');
      },
    },
  });
  return sdk;
}
