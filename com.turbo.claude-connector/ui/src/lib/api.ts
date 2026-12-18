// The only file that knows handler names. Components and stores call this, never the SDK.
import type { Result, TrickSdk } from './sdk';

export const EFFORTS = ['low', 'medium', 'high', 'max'] as const;
export type Effort = (typeof EFFORTS)[number];

/** A model the key can call, with the effort levels it supports (empty: none). */
export interface Model {
  id: string;
  name: string;
  effort: Effort[];
}

/** A key as list_keys returns it: masked, never the secret. */
export interface Key {
  id: string;
  label: string;
  masked: string;
  models: Model[];
  last_test: { ok: boolean; at: number; error?: string } | null;
  /** Grant id (a trick id, or "<trick id>#<use>") -> allowed model ids. */
  assignments: Record<string, string[]>;
  /** Grant id -> default effort. */
  efforts: Record<string, Effort>;
  created_at: number | null;
}

/** An installed trick, or one declared use of it, that can be granted a key. */
export interface Grantee {
  id: string;
  name: string;
  system: boolean;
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

export interface MessagesReply extends Result {
  text: string;
  effort: Effort | null;
  response: {
    model: string;
    usage?: { input_tokens: number; output_tokens: number };
  };
}

export interface MessagesInput {
  trick_id: string;
  model: string;
  messages: { role: 'user' | 'assistant'; content: string }[];
  key_id?: string;
  max_tokens?: number;
  system?: string;
  effort?: Effort;
}

export type AssignmentInput =
  | { key_id: string; trick_id: string; models: string[] }
  | { key_id: string; trick_id: string; effort: Effort | 'default' }
  | { key_id: string; trick_id: string; remove: true };

export type ListKeysReply = Result & { keys: Key[] };
export type ListTricksReply = Result & { tricks: Grantee[] };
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
    assignmentSet: (input: AssignmentInput) =>
      call(trick.sendEvent<Result>('assignment_set', { ...input })),
    messages: (input: MessagesInput) =>
      call(trick.sendEvent<MessagesReply>('messages', { ...input })),
    listKeys: async (): Promise<Key[]> =>
      (await call(trick.query<ListKeysReply>('list_keys'))).keys,
    listTricks: async (): Promise<Grantee[]> =>
      (await call(trick.query<ListTricksReply>('list_tricks'))).tricks,
    usage: async (): Promise<UsageRow[]> => (await call(trick.query<UsageReply>('usage'))).rows,
    // pana:api (npm run trick:add inserts methods above this line)
  };
}

export type Api = ReturnType<typeof createApi>;
