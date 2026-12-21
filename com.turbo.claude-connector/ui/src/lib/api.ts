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

/** Tokens as Anthropic counts them. input is uncached input; cache_write is cache creation. */
export interface Tokens {
  input: number;
  output: number;
  cache_read: number;
  cache_write: number;
  total: number;
}

/** One local day (YYYY-MM-DD). */
export interface Day extends Tokens {
  date: string;
}

export interface Sync {
  ok: boolean;
  at: number;
  error?: string;
}

export interface UsageStats {
  admin_key: { masked: string } | null;
  last_sync: Sync | null;
  /** Usage is complete up to this unix time (the end of the newest synced hour). */
  usage_through: number | null;
  today: Day;
  yesterday: Day;
  last_7_days: Tokens;
  last_30_days: Tokens;
  /** The last 30 local days, oldest first. */
  days: Day[];
  /** In USD. Cost is reported per UTC day, so today's arrives tomorrow. */
  cost: { currency: string; month_to_date: number; last_month: number; through: string | null };
  /** messages calls per caller trick over the last 30 days, busiest first. */
  calls: TrickCalls[];
}

/** One caller trick's messages calls. trick_id is what the caller said it is. */
export interface TrickCalls {
  trick_id: string;
  calls: number;
  input: number;
  output: number;
  errors: number;
}

/** A model some tested key can call, with the keys that list it. */
export interface ListedModel extends Model {
  key_ids: string[];
}

/** A type, not an interface: sendEvent takes a Record. */
export type MessagesInput = {
  trick_id: string;
  model: string;
  messages: string | { role: 'user' | 'assistant'; content: unknown }[];
  max_tokens?: number;
  system?: string;
  key_id?: string;
};

export interface KeyAddedReply extends Result {
  key: Key;
}

export interface KeyTestedReply extends Result {
  models: { id: string; name: string }[];
}

export type ListKeysReply = Result & { keys: Key[] };
export type AdminKeySavedReply = Result & { admin_key: { masked: string } };
export type UsageSyncedReply = Result & { hours: number; days: number; complete: boolean };
export type UsageStatsReply = Result & UsageStats;

export type ListModelsReply = Result & { models: ListedModel[]; fetched_at: number | null };
export type MessagesReply = Result & {
  text: string;
  model: string;
  stop_reason: string | null;
  usage: { input: number; output: number };
};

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
    adminKeySaved: (input: { key: string }) =>
      call(trick.sendEvent<AdminKeySavedReply>('admin_key_saved', input)),
    adminKeyDeleted: () => call(trick.sendEvent<Result>('admin_key_deleted')),
    usageSynced: () => call(trick.sendEvent<UsageSyncedReply>('usage_synced')),
    /** Stats for the browser's local day: tz_offset is minutes east of UTC. */
    usageStats: async (): Promise<UsageStats> => {
      const tz_offset = String(-new Date().getTimezoneOffset());
      return call(trick.query<UsageStatsReply>('usage_stats', { tz_offset }));
    },
    messages: (input: MessagesInput) => call(trick.sendEvent<MessagesReply>('messages', input)),
    listModels: () => call(trick.query<ListModelsReply>('list_models')),
    // pana:api (npm run trick:add inserts methods above this line)
  };
}

export type Api = ReturnType<typeof createApi>;
