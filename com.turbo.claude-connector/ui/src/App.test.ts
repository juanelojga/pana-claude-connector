import { cleanup, render, screen } from '@testing-library/svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from './App.svelte';
import { createApi, type Api, type Key } from './lib/api';

// Every api method fails unless a test replaces it, so new handlers need no change here.
const sdk = { id: 'com.test', query: vi.fn(), sendEvent: vi.fn(), notify: vi.fn() };
const api = (listKeys: Api['listKeys']): Api => ({
  ...createApi(sdk),
  listKeys,
  listTricks: vi.fn(async () => []),
  usage: vi.fn(async () => []),
});

const key: Key = {
  id: 'k1',
  label: '<b>Personal</b>',
  masked: 'sk-ant-…1234',
  models: [{ id: 'claude-opus-4-6', name: 'Claude Opus 4.6', effort: ['low'] }],
  last_test: { ok: false, at: 1, error: 'Anthropic rejected this key (invalid x-api-key).' },
  assignments: { 'com.x': [] },
  efforts: {},
  created_at: 1,
};

describe('App', () => {
  afterEach(cleanup);

  it('shows each key as text, masked, with its last test', async () => {
    render(App, { api: api(async () => [key]) });
    expect(await screen.findByText('<b>Personal</b>')).toBeTruthy();
    expect(screen.getByText(/sk-ant-…1234 · 1/)).toBeTruthy();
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

  it('has a tab for each section', async () => {
    render(App, { api: api(async () => [key]) });
    for (const name of ['Keys', 'Access', 'Playground', 'Usage'])
      expect(screen.getByRole('tab', { name })).toBeTruthy();
  });
});
