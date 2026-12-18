import { describe, expect, it, vi } from 'vitest';
import { KeysStore } from './keys.svelte';
import { createApi, type Api, type Key } from './api';

// Every api method fails unless a test replaces it, so new handlers need no change here.
const sdk = { id: 'com.test', query: vi.fn(), sendEvent: vi.fn(), notify: vi.fn() };
const fakeApi = (listKeys: Api['listKeys']): Api => ({
  ...createApi(sdk),
  listKeys,
  keyDeleted: vi.fn().mockResolvedValue({ ok: true }),
});
const k = (id: string, label = id): Key => ({
  id,
  label,
  masked: 'sk-ant-…0000',
  models: [],
  last_test: null,
  assignments: {},
  efforts: {},
  created_at: null,
});

describe('KeysStore', () => {
  it('loads, then shows items', async () => {
    const store = new KeysStore(fakeApi(async () => [k('1', 'a')]));
    expect(store.status).toBe('loading');
    await store.refresh();
    expect(store.status).toBe('ready');
    expect(store.items).toEqual([k('1', 'a')]);
  });

  it('shows an error when nothing could be loaded', async () => {
    const store = new KeysStore(
      fakeApi(async () => {
        throw new Error('x');
      }),
    );
    vi.spyOn(console, 'error').mockImplementation(() => {});
    await store.refresh();
    expect(store.status).toBe('error');
  });

  it('keeps the data and marks it stale when a refresh fails', async () => {
    let fail = false;
    const store = new KeysStore(
      fakeApi(async () => {
        if (fail) throw new Error('x');
        return [k('1', 'a')];
      }),
    );
    vi.spyOn(console, 'error').mockImplementation(() => {});
    await store.refresh();
    fail = true;
    await store.refresh();
    expect(store.status).toBe('ready');
    expect(store.stale).toBe(true);
    expect(store.items).toHaveLength(1);
  });

  it('runs one load at a time and one more after it', async () => {
    const listKeys = vi.fn(async () => []);
    const store = new KeysStore(fakeApi(listKeys));
    const first = store.refresh();
    store.refresh();
    store.refresh();
    await first;
    await store.refresh();
    expect(listKeys.mock.calls.length).toBeLessThanOrEqual(3);
  });

  it('refetches after a failed remove, so a key already gone disappears', async () => {
    let items = [k('1', 'a')];
    const api = fakeApi(async () => items);
    api.keyDeleted = vi.fn().mockRejectedValue(new Error('Unknown key'));
    const store = new KeysStore(api);
    await store.refresh();
    items = [];
    await expect(store.remove('1')).rejects.toThrow();
    await vi.waitFor(() => expect(store.items).toEqual([]));
  });

  it('ignores a load that started before a remove', async () => {
    const both = [k('1', 'a'), k('2', 'b')];
    let release!: () => void;
    let calls = 0;
    const store = new KeysStore(
      fakeApi(async () => {
        calls++;
        if (calls === 1) return both;
        if (calls === 2) {
          await new Promise<void>((r) => (release = r));
          return both; // sent before the remove: still lists key 1
        }
        return [k('2', 'b')];
      }),
    );
    await store.refresh();
    const slow = store.refresh();
    await store.remove('1');
    release();
    await slow;
    expect(store.items).toEqual([k('2', 'b')]);
    await vi.waitFor(() => expect(calls).toBeGreaterThanOrEqual(3));
    expect(store.items).toEqual([k('2', 'b')]);
  });

  it('refreshes on mano-trick-data-changed for this trick only', async () => {
    const listKeys = vi.fn(async () => []);
    const store = new KeysStore(fakeApi(listKeys));
    const stop = store.watch();
    const send = (trick_id: string) =>
      window.dispatchEvent(
        new MessageEvent('message', {
          data: { type: 'mano-trick-data-changed', trick_id },
          source: window,
        }),
      );
    send('com.other');
    send('com.test');
    await vi.waitFor(() => expect(listKeys).toHaveBeenCalledTimes(1));
    stop();
  });
});
