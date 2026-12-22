// Local development only: never part of the build (see main.ts).
// Same shape and failure modes as the real SDK (docs/frontend.md §16).
//
// In the browser console:
//   localStorage.mockMode = 'empty' | 'error' | 'slow' | ''   then reload
//   mock.reset()                     back to the seed data
import type { QueryParams, TrickSdk } from '../lib/sdk';
import type { Key, TrickCalls } from '../lib/api';

const GOOD = 'sk-ant-';

interface StoredKey extends Omit<Key, 'masked'> {
  key: string;
}

interface Db {
  next: number;
  keys: StoredKey[];
  /** messages calls, newest last. Older saved mocks lack it. */
  calls?: Call[];
  /** message_result replies by job id. */
  jobs?: Record<string, unknown>;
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
/** USD per million tokens [input, output]. The backend's PRICES has every model. */
const PRICES: Record<string, [number, number]> = {
  'claude-opus-4-6': [5, 25],
  'claude-sonnet-4-6': [3, 15],
  'claude-haiku-4-5': [1, 5],
};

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
    {
      ts: 1_765_000_200,
      trick_id: 'com.turbo.grill-me',
      model: 'claude-next',
      input: 700,
      output: 300,
      ok: true,
    },
  ].map((c) => ({ ...c, ts: Math.floor(Date.now() / 1000) - DAY + (c.ts % 1000) })),
});

const DAY = 86_400;

/** Like the backend's cost_of: null when the model's price is unknown. */
function costOf(c: Call): number | null {
  if (!c.ok) return 0;
  const price = PRICES[c.model];
  return price ? (c.input * price[0] + c.output * price[1]) / 1_000_000 : null;
}

function usageStats(db: Db, tzOffset: string) {
  const offset = Number(tzOffset || '0');
  if (!Number.isInteger(offset)) return fail('tz_offset must be a whole number.');
  if (Math.abs(offset) > 840)
    return fail('tz_offset must be minutes east of UTC, between -840 and 840.');
  const now = Math.floor(Date.now() / 1000);
  const shift = offset * 60;
  const local = new Date((now + shift) * 1000);
  const monthStart = (back: number) =>
    Date.UTC(local.getUTCFullYear(), local.getUTCMonth() - back, 1) / 1000 - shift;
  const calls = db.calls ?? [];
  const sum = (from: number, to: number) =>
    calls.reduce((a, c) => a + (c.ts >= from && c.ts < to ? (costOf(c) ?? 0) : 0), 0);
  const unpriced = calls.filter((c) => costOf(c) === null).map((c) => c.model);
  return {
    ok: true,
    cost: {
      currency: 'USD',
      month_to_date: sum(monthStart(0), Infinity),
      last_month: sum(monthStart(1), monthStart(0)),
      unpriced_models: [...new Set(unpriced)].sort(),
    },
    calls: callsByTrick(calls, now - 30 * DAY),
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
      cost: 0,
      unpriced: 0,
    };
    row.calls += 1;
    row.input += c.input;
    row.output += c.output;
    row.errors += c.ok ? 0 : 1;
    row.cost += costOf(c) ?? 0;
    row.unpriced += costOf(c) === null ? 1 : 0;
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

const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'];

/** Like the backend's message_started, but the call is over at once. */
function messageStarted(db: Db, input: Record<string, unknown>) {
  if (input.effort != null && !EFFORTS.includes(String(input.effort)))
    return fail(`effort must be one of: ${EFFORTS.join(', ')}`);
  const logged = db.calls?.length ?? 0;
  const reply = messages(db, input) as { ok: boolean; error?: string };
  // Bad input is refused before the call is logged; later failures are the job's outcome.
  if (!reply.ok && (db.calls?.length ?? 0) === logged) return reply;
  const job_id = `j${db.next++}`;
  (db.jobs ??= {})[job_id] = reply.ok
    ? { ...reply, status: 'done' }
    : { ok: true, status: 'error', error: reply.error };
  return { ok: true, job_id };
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
      calls: db.calls?.length ?? 0,
    }),
    list_keys: (db) => ({ ok: true, keys: db.keys.map(pub) }),
    usage_stats: (db, { tz_offset }) => usageStats(db, String(tz_offset ?? '0')),
    list_models: (db) => listModels(db),
    message_result: (db, { job_id }) => db.jobs?.[String(job_id)] ?? fail('Unknown job'),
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
    messages: (db, input) => messages(db, input),
    message_started: (db, input) => messageStarted(db, input),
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
    const db: Db = mode === 'empty' ? { next: 1, keys: [] } : read();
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
