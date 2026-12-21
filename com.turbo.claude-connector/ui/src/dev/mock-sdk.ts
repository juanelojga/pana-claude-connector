// Local development only: never part of the build (see main.ts).
// Same shape and failure modes as the real SDK (docs/frontend.md §16).
//
// In the browser console:
//   localStorage.mockMode = 'empty' | 'error' | 'slow' | ''   then reload
//   mock.reset()                     back to the seed data
import type { QueryParams, TrickSdk } from '../lib/sdk';
import type { Key, UsageRow } from '../lib/api';

const GOOD = 'sk-ant-';

interface StoredKey extends Omit<Key, 'masked'> {
  key: string;
}

interface Db {
  next: number;
  keys: StoredKey[];
  usage: (Omit<UsageRow, 'key' | 'calls' | 'errors'> & { key_id: string; ok: boolean })[];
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
  usage: [
    {
      trick_id: 'com.example.notes',
      model: 'claude-haiku-4-5',
      key_id: 'k1',
      input_tokens: 1200,
      output_tokens: 340,
      ok: true,
    },
  ],
});

const mask = (k: string) => (k.length > 12 ? `${k.slice(0, 7)}…${k.slice(-4)}` : '…');
const pub = ({ key, ...k }: StoredKey): Key => ({ ...k, masked: mask(key) });
const find = (db: Db, id: unknown) => db.keys.find((k) => k.id === id);
const fail = (error: string) => ({ ok: false, error });

type Handler = (db: Db, input: Record<string, unknown>) => unknown;

// Mirror manifest.json: one function per query and event.
const handlers: { query: Record<string, Handler>; event: Record<string, Handler> } = {
  query: {
    overview: (db) => ({ ok: true, keys: db.keys.length, calls: db.usage.length }),
    list_keys: (db) => ({ ok: true, keys: db.keys.map(pub) }),
    usage: (db) => {
      const rows = new Map<string, UsageRow>();
      for (const u of [...db.usage].reverse()) {
        const id = `${u.trick_id}|${u.model}|${u.key_id}`;
        const row = rows.get(id) ?? {
          trick_id: u.trick_id,
          model: u.model,
          key: find(db, u.key_id)?.label ?? '(deleted)',
          calls: 0,
          input_tokens: 0,
          output_tokens: 0,
          errors: 0,
        };
        row.calls++;
        row.input_tokens += u.input_tokens;
        row.output_tokens += u.output_tokens;
        row.errors += u.ok ? 0 : 1;
        rows.set(id, row);
      }
      return { ok: true, rows: [...rows.values()] };
    },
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
    const db = mode === 'empty' ? { next: 1, keys: [], usage: [] } : read();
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
