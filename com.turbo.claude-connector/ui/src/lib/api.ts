// The only file that knows handler names. Components and stores call this, never the SDK.
import type { Result, TrickSdk } from './sdk';

/** A model the key can call. */
export interface Model {
  id: string;
  name: string;
}

/** A key as list_keys returns it: masked, never the secret. */
export interface Key {
  id: string;
  label: string;
  masked: string;
  models: Model[];
  last_test: { ok: boolean; at: number; error?: string } | null;
  created_at: number | null;
}

export interface UsageRow {
  trick_id: string;
  model: string;
  key: string;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  errors: number;
}

export interface KeyAddedReply extends Result {
  key: Key;
}

export interface KeyTestedReply extends Result {
  models: { id: string; name: string }[];
}

export type ListKeysReply = Result & { keys: Key[] };
export type UsageReply = Result & { rows: UsageRow[] };

// pana:types (npm run trick:add inserts reply types above this line)

/** A handler can fail two ways: the SDK throws (non-2xx), or it returns { ok: false }. */
export async function call<T extends Result>(request: Promise<T>): Promise<T> {
  const r = await request;
  if (r && r.ok === false) throw new Error(r.error || 'Something went wrong');
  return r;
}

export function createApi(trick: TrickSdk) {
  return {
    trickId: trick.id,
    keyAdded: (input: { label: string; key: string }) =>
      call(trick.sendEvent<KeyAddedReply>('key_added', input)),
    keyDeleted: (input: { key_id: string }) => call(trick.sendEvent<Result>('key_deleted', input)),
    keyTested: (input: { key_id: string }) =>
      call(trick.sendEvent<KeyTestedReply>('key_tested', input)),
    listKeys: async (): Promise<Key[]> =>
      (await call(trick.query<ListKeysReply>('list_keys'))).keys,
    usage: async (): Promise<UsageRow[]> => (await call(trick.query<UsageReply>('usage'))).rows,
    // pana:api (npm run trick:add inserts methods above this line)
  };
}

export type Api = ReturnType<typeof createApi>;
