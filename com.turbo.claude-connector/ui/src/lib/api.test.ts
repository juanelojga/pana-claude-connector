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
  it('unwraps list_keys', async () => {
    const query = vi.fn(async () => ({ ok: true, keys: [{ id: 'k1' }] }));
    const api = createApi(stub({ query: query as TrickSdk['query'] }));
    await expect(api.listKeys()).resolves.toEqual([{ id: 'k1' }]);
  });

  it('asks for usage stats in the local time zone', async () => {
    vi.spyOn(Date.prototype, 'getTimezoneOffset').mockReturnValue(300); // UTC-5
    const query = vi.fn(async () => ({ ok: true, calls: [] }));
    const api = createApi(stub({ query: query as TrickSdk['query'] }));
    await expect(api.usageStats()).resolves.toMatchObject({ calls: [] });
    expect(query).toHaveBeenCalledWith('usage_stats', { tz_offset: '-300' });
    vi.restoreAllMocks();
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
