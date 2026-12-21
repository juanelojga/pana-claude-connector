import { cleanup, render, screen, within } from '@testing-library/svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from './App.svelte';
import { createApi, type Api, type Day, type Key, type UsageStats } from './lib/api';

// Every api method fails unless a test replaces it, so new handlers need no change here.
const sdk = { id: 'com.test', query: vi.fn(), sendEvent: vi.fn(), notify: vi.fn() };
const day = (date: string, total: number): Day => ({
  date,
  input: total / 2,
  output: total / 4,
  cache_read: total / 4,
  cache_write: 0,
  total,
});
const days = Array.from({ length: 30 }, (_, i) =>
  day(`2026-12-${String(i - 8).padStart(2, '0')}`, 1000),
);
days[29] = day('2026-12-21', 1500);
const stats: UsageStats = {
  admin_key: { masked: 'sk-ant-…5678' },
  last_sync: { ok: true, at: 1_797_867_000 },
  usage_through: 1_797_865_200,
  today: days[29],
  yesterday: days[28],
  last_7_days: { input: 3500, output: 1750, cache_read: 1750, cache_write: 0, total: 7000 },
  last_30_days: { input: 15000, output: 7500, cache_read: 7500, cache_write: 0, total: 30500 },
  days,
  cost: { currency: 'USD', month_to_date: 30, last_month: 45.5, through: '2026-12-20' },
  calls: [{ trick_id: '<i>com.you.app</i>', calls: 3, input: 1200, output: 300, errors: 1 }],
};

// PanaTabs (not loaded in tests) reports a tab change as pana-change on the tabs element.
const openUsage = (container: Element) =>
  container
    .querySelector('.pana-tabs')!
    .dispatchEvent(new CustomEvent('pana-change', { detail: { value: 'usage' } }));

const api = (listKeys: Api['listKeys'], usage: Partial<UsageStats> = {}): Api => ({
  ...createApi(sdk),
  listKeys,
  usageStats: vi.fn(async () => ({ ...stats, ...usage })),
});

const key: Key = {
  id: 'k1',
  label: '<b>Personal</b>',
  masked: 'sk-ant-…1234',
  models: [{ id: 'claude-opus-4-6', name: 'Claude Opus 4.6' }],
  last_test: { ok: false, at: 1, error: 'Anthropic rejected this key (invalid x-api-key).' },
  created_at: 1,
};

describe('App', () => {
  afterEach(cleanup);

  it('shows each key as text, masked, with its last test', async () => {
    render(App, { api: api(async () => [key]) });
    expect(await screen.findByText('<b>Personal</b>')).toBeTruthy();
    expect(screen.getByText('sk-ant-…1234')).toBeTruthy();
    expect(screen.getByText('Anthropic rejected this key (invalid x-api-key).')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Test key' })).toBeTruthy();
  });

  it('invites adding a key when there are none', async () => {
    render(App, { api: api(async () => []) });
    expect(await screen.findAllByText('No keys yet')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Add API key' })).toBeTruthy();
  });

  it('offers Try again when loading fails', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    render(App, {
      api: api(async () => {
        throw new Error('Request failed: 500');
      }),
    });
    expect(await screen.findByText("Couldn't load your keys")).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
  });

  it('shows usage stats on the Usage tab', async () => {
    const { container } = render(App, { api: api(async () => [key]) });
    openUsage(container);
    expect(await screen.findByText('Today')).toBeTruthy();
    expect(screen.getByText('Yesterday 1,000')).toBeTruthy();
    expect(screen.getByText('$30.00')).toBeTruthy();
    expect(screen.getByText('Last month $45.50')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Sync now', hidden: true })).toBeTruthy();
    expect(
      screen.getByRole('table', { name: 'Tokens per day, last 7 days', hidden: true }),
    ).toBeTruthy();
    expect(
      screen.getByRole('table', { name: 'Calls by trick, last 30 days', hidden: true }),
    ).toBeTruthy();
    expect(screen.getByText('<i>com.you.app</i>')).toBeTruthy(); // as text, never markup
    const calls = screen.getByRole('table', { name: 'Calls by trick, last 30 days', hidden: true });
    expect(within(calls).getByText('1,500')).toBeTruthy();
  });

  it('asks for an admin key before showing usage', async () => {
    const { container } = render(App, { api: api(async () => [key], { admin_key: null }) });
    openUsage(container);
    expect(await screen.findByText('Connect your usage')).toBeTruthy();
    expect(screen.getByLabelText('Admin API key')).toBeTruthy();
    expect(screen.getByText('<i>com.you.app</i>')).toBeTruthy(); // calls show without one too
  });

  it('has a tab for each section', async () => {
    render(App, { api: api(async () => [key]) });
    for (const name of ['Keys', 'Usage']) expect(screen.getByRole('tab', { name })).toBeTruthy();
  });
});
