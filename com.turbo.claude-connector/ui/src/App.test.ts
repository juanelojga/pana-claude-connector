import { cleanup, render, screen, within } from '@testing-library/svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from './App.svelte';
import { createApi, type Api, type Key, type UsageStats } from './lib/api';

// Every api method fails unless a test replaces it, so new handlers need no change here.
const sdk = { id: 'com.test', query: vi.fn(), sendEvent: vi.fn(), notify: vi.fn() };
const stats: UsageStats = {
  cost: { currency: 'USD', month_to_date: 30, last_month: 0.004, unpriced_models: [] },
  calls: [
    {
      trick_id: '<i>com.you.app</i>',
      calls: 3,
      input: 1200,
      output: 300,
      errors: 1,
      cost: 1.25,
      unpriced: 0,
    },
  ],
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

  it('shows the estimated cost and the calls per trick on the Usage tab', async () => {
    const { container } = render(App, { api: api(async () => [key]) });
    openUsage(container);
    expect(await screen.findByText('Estimated cost this month')).toBeTruthy();
    expect(screen.getByText('$30.00')).toBeTruthy();
    expect(screen.getByText('Last month < $0.01')).toBeTruthy();
    expect(screen.queryByText(/price unknown/i)).toBeNull();
    expect(screen.getByText('<i>com.you.app</i>')).toBeTruthy(); // as text, never markup
    const calls = screen.getByRole('table', { name: 'Calls by trick, last 30 days', hidden: true });
    expect(within(calls).getByText('1,500')).toBeTruthy();
    expect(within(calls).getByText('$1.25')).toBeTruthy();
    const link = screen.getByRole('link', { name: 'Claude Console', hidden: true });
    expect(link.getAttribute('href')).toBe('https://platform.claude.com/spending/billing');
  });

  it('says which models have no known price instead of counting them as free', async () => {
    const [c] = stats.calls;
    const usage: Partial<UsageStats> = {
      cost: { ...stats.cost, unpriced_models: ['claude-next'] },
      calls: [
        { ...c, trick_id: 'some', unpriced: 1 },
        { ...c, trick_id: 'all', cost: 0, unpriced: 3 },
      ],
    };
    const { container } = render(App, { api: api(async () => [key], usage) });
    openUsage(container);
    expect(await screen.findByText('Not included, price unknown: claude-next')).toBeTruthy();
    expect(screen.getByText('$1.25+')).toBeTruthy();
    expect(screen.getByText('n/a')).toBeTruthy();
  });

  it('has a tab for each section', async () => {
    render(App, { api: api(async () => [key]) });
    for (const name of ['Keys', 'Usage']) expect(screen.getByRole('tab', { name })).toBeTruthy();
  });
});
