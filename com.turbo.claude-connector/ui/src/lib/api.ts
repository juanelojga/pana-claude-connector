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

export interface UsageStats {
  /** Estimated from the logged calls, in USD, by local month. */
  cost: {
    currency: string;
    month_to_date: number;
    last_month: number;
    /** Models that were called but have no known price, so the cost leaves them out. */
    unpriced_models: string[];
  };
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
  /** Estimated, in USD, without the unpriced calls. */
  cost: number;
  /** Calls to a model with no known price. */
  unpriced: number;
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
export type UsageStatsReply = Result & UsageStats;

export type ListModelsReply = Result & { models: ListedModel[]; fetched_at: number | null };
export type MessagesReply = Result & {
  text: string;
  model: string;
  stop_reason: string | null;
  usage: { input: number; output: number };
};

/** A type, not an interface: sendEvent takes a Record. Long text may go on in messages_2, ... */
export type MessageStartedInput = MessagesInput & {
  effort?: 'low' | 'medium' | 'high' | 'xhigh' | 'max';
};
export type MessageStartedReply = Result & { job_id: string };
/** A failed call is an outcome, not a failed query: ok stays true. */
export type MessageResultReply =
  | (Result & { status: 'running' })
  | (Result & { status: 'error'; error: string })
  | (MessagesReply & { status: 'done' });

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
    /** Stats for the browser's local month: tz_offset is minutes east of UTC. */
    usageStats: async (): Promise<UsageStats> => {
      const tz_offset = String(-new Date().getTimezoneOffset());
      return call(trick.query<UsageStatsReply>('usage_stats', { tz_offset }));
    },
    messages: (input: MessagesInput) => call(trick.sendEvent<MessagesReply>('messages', input)),
    listModels: () => call(trick.query<ListModelsReply>('list_models')),
    messageStarted: (input: MessageStartedInput) =>
      call(trick.sendEvent<MessageStartedReply>('message_started', input)),
    messageResult: (input: { job_id: string }) =>
      call(trick.query<MessageResultReply>('message_result', input)),
    // pana:api (npm run trick:add inserts methods above this line)
  };
}

export type Api = ReturnType<typeof createApi>;
