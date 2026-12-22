// Screen state for the Usage tab, with Svelte 5 runes. Same freshness rules as the keys
// (lib/watch.ts): one load at a time, unchanged data skipped, a failed refresh marks it stale.
import type { Api, UsageStats } from './api';
import type { Status } from './keys.svelte';
import { watchTrick } from './watch';

export class UsageStore {
  /** loading: first load. error: nothing could be loaded. ready: stats are shown. */
  status = $state<Status>('loading');
  stats = $state<UsageStats | null>(null);
  /** A refresh failed while stats were already on screen. */
  stale = $state(false);

  #api: Api;
  #last = '';
  #inflight: Promise<void> | null = null;
  #again = false;

  constructor(api: Api) {
    this.#api = api;
  }

  /** One load at a time; a request during a load runs once more after it. */
  refresh = (): Promise<void> => {
    if (this.#inflight) {
      this.#again = true;
      return this.#inflight;
    }
    this.#inflight = this.#load().finally(() => {
      this.#inflight = null;
      if (this.#again) {
        this.#again = false;
        void this.refresh();
      }
    });
    return this.#inflight;
  };

  retry = (): Promise<void> => {
    if (this.status === 'error') this.status = 'loading';
    return this.refresh();
  };

  async #load() {
    try {
      const stats = await this.#api.usageStats();
      const key = JSON.stringify(stats);
      if (key !== this.#last) {
        this.#last = key;
        this.stats = stats;
      }
      this.stale = false;
      this.status = 'ready';
    } catch (error) {
      console.error('usage_stats failed', error);
      if (this.status === 'ready') this.stale = true;
      else this.status = 'error';
    }
  }

  /** Listen for changes while the tab is open. Returns the cleanup function. */
  watch(pollMs = 10_000): () => void {
    return watchTrick(this.#api.trickId, this.refresh, pollMs);
  }
}
