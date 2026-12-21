import { describe, expect, it, vi } from 'vitest';
import { call, createApi } from './api';
import type { TrickSdk } from './sdk';

const stub = (over: Partial<TrickSdk> = {}): TrickSdk => ({
  id: 'com.test',
  query: vi.fn(),
  sendEvent: vi.fn(),
  notify: vi.fn(),
  ...over,
});

describe('call', () => {
  it('returns ok results', async () => {
    await expect(call(Promise.resolve({ ok: true, n: 1 }))).resolves.toEqual({ ok: true, n: 1 });
  });
  it('turns { ok: false } into an error', async () => {
    await expect(call(Promise.resolve({ ok: false, error: 'nope' }))).rejects.toThrow('nope');
  });
  it('lets SDK errors through', async () => {
    await expect(call(Promise.reject(new Error('Request failed: 504')))).rejects.toThrow('504');
  });
});

describe('createApi', () => {
  it('unwraps list_keys and usage', async () => {
    const query = vi.fn(async (name: string) => {
      if (name === 'list_keys') return { ok: true, keys: [{ id: 'k1' }] };
      return { ok: true, rows: [{ trick_id: 'com.x' }] };
    });
    const api = createApi(stub({ query: query as TrickSdk['query'] }));
    await expect(api.listKeys()).resolves.toEqual([{ id: 'k1' }]);
    await expect(api.usage()).resolves.toEqual([{ trick_id: 'com.x' }]);
  });

  it('sends events with their payloads', async () => {
    const sendEvent = vi.fn().mockResolvedValue({ ok: true });
    const api = createApi(stub({ sendEvent }));
    await api.keyDeleted({ key_id: 'k1' });
    expect(sendEvent).toHaveBeenCalledWith('key_deleted', { key_id: 'k1' });
  });

  it('surfaces a refused call as an error', async () => {
    const sendEvent = vi.fn().mockResolvedValue({ ok: false, error: 'Unknown key' });
    const api = createApi(stub({ sendEvent }));
    await expect(api.keyTested({ key_id: 'nope' })).rejects.toThrow('Unknown key');
  });
});
