<script lang="ts">
  import type { Api, Tokens, UsageStats } from '../lib/api';
  import { toast } from '../lib/design';
  import Icon from '../lib/Icon.svelte';

  let { api, active }: { api: Api; active: boolean } = $props();

  let stats = $state<UsageStats | null>(null);
  let status = $state<'loading' | 'ready' | 'error'>('loading');

  async function load() {
    try {
      stats = await api.usageStats();
      status = 'ready';
    } catch (error) {
      console.error('usage_stats failed', error);
      if (status !== 'ready') status = 'error';
    }
  }

  // Load each time the tab opens, and when a routine or the chat syncs (docs/frontend.md §4).
  $effect(() => {
    if (!active) return;
    void load();
    const onMessage = (event: MessageEvent) => {
      if (event.source !== window.parent) return;
      const d = event.data;
      if (d?.type === 'mano-trick-data-changed' && d.trick_id === api.trickId) void load();
    };
    const onVisible = () => {
      if (!document.hidden) void load();
    };
    window.addEventListener('message', onMessage);
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      window.removeEventListener('message', onMessage);
      document.removeEventListener('visibilitychange', onVisible);
    };
  });

  // Sync now: the same event the hourly routine runs.
  let syncing = $state(false);
  async function sync() {
    if (syncing) return;
    syncing = true;
    try {
      await api.usageSynced();
    } catch (error) {
      toast(error instanceof Error ? error.message : "Couldn't sync usage. Try again");
    } finally {
      syncing = false;
      await load();
    }
  }

  // The admin key: pasted once, checked against Anthropic, then synced.
  let secret = $state('');
  let keyError = $state('');
  let saving = $state(false);
  async function saveKey(event: SubmitEvent) {
    event.preventDefault();
    if (saving) return;
    if (!secret.trim()) {
      keyError = 'Paste your Admin API key.';
      return;
    }
    saving = true;
    keyError = '';
    try {
      await api.adminKeySaved({ key: secret.trim() });
      secret = '';
      await load();
      void sync();
    } catch (error) {
      keyError = error instanceof Error ? error.message : "Couldn't save the key.";
    } finally {
      saving = false;
    }
  }

  let removeDialog: HTMLDialogElement;
  function askRemove() {
    removeDialog.returnValue = '';
    removeDialog.showModal();
  }
  async function onRemoveClose() {
    if (removeDialog.returnValue !== 'confirm') return;
    try {
      await api.adminKeyDeleted();
      toast('Removed the admin key');
    } catch (error) {
      console.error('admin_key_deleted failed', error);
      toast("Couldn't remove the key. Try again");
    }
    await load();
  }

  const n = (value: number) => value.toLocaleString();
  const usd = (value: number) =>
    value.toLocaleString(undefined, { style: 'currency', currency: 'USD' });
  const time = (unix: number) =>
    new Date(unix * 1000).toLocaleString(undefined, {
      weekday: 'short',
      hour: 'numeric',
      minute: '2-digit',
    });
  const weekday = (date: string) =>
    new Date(`${date}T12:00:00`).toLocaleDateString(undefined, {
      weekday: 'short',
      day: 'numeric',
      month: 'short',
    });

  // "In" counts every input token: uncached, read from the cache and written to it.
  const input = (t: Tokens) => t.input + t.cache_read + t.cache_write;
  const split = (t: Tokens) => `${n(input(t))} in · ${n(t.output)} out`;
  const shortDay = (date: string) =>
    new Date(`${date}T12:00:00`).toLocaleDateString(undefined, {
      weekday: 'short',
      day: 'numeric',
    });
  const week = $derived(stats ? [...stats.days.slice(-7)].reverse() : []);
</script>

{#if status === 'loading'}
  <div class="loading" aria-busy="true" aria-label="Loading usage">
    {#each [0, 1, 2] as i (i)}
      <div
        class="pana-skeleton"
        aria-hidden="true"
        style="--pana-skeleton-height: 88px; --pana-skeleton-index: {i}"
      ></div>
    {/each}
  </div>
{:else if status === 'error' || !stats}
  <div class="pana-empty-state" role="alert">
    <div class="pana-empty-state__text">
      <h2 class="pana-empty-state__title">Couldn't load usage</h2>
      <p class="pana-empty-state__description">Check your connection, then try again.</p>
    </div>
    <div class="pana-empty-state__actions">
      <button
        type="button"
        class="pana-button pana-button--primary"
        onclick={() => {
          status = 'loading';
          void load();
        }}
      >
        Try again
      </button>
    </div>
  </div>
{:else if !stats.admin_key}
  <div class="stack">
    <div class="pana-empty-state" role="status">
      <div class="pana-empty-state__icon" aria-hidden="true">
        <Icon name="square-lock-02" class="pana-icon pana-icon--lg pana-icon--secondary" />
      </div>
      <div class="pana-empty-state__text">
        <h2 class="pana-empty-state__title">Connect your usage</h2>
        <p class="pana-empty-state__description">
          Usage and cost come from Anthropic's Admin API. Create an Admin API key in the Claude
          Console under Settings, Admin keys, and paste it here.
        </p>
      </div>
    </div>
    <form class="stack" onsubmit={saveKey}>
      <div class="pana-field">
        <div class="pana-field__labels">
          <label class="pana-field__label" for="admin-secret">Admin API key</label>
        </div>
        <div class="pana-text-input" class:pana-text-input--error={keyError}>
          <input
            class="pana-text-input__input"
            id="admin-secret"
            type="password"
            autocomplete="off"
            placeholder="sk-ant-admin…"
            aria-invalid={keyError ? 'true' : undefined}
            aria-describedby={keyError ? 'admin-secret-s' : undefined}
            bind:value={secret}
          />
        </div>
        {#if keyError}
          <div
            class="pana-field__status pana-field__status--error"
            id="admin-secret-s"
            role="alert"
          >
            {keyError}
          </div>
        {/if}
      </div>
      <div>
        <button
          type="submit"
          class="pana-button pana-button--primary"
          aria-disabled={saving}
          aria-busy={saving}
        >
          {saving ? 'Checking…' : 'Save and sync'}
        </button>
      </div>
    </form>
  </div>
{:else}
  <div class="stack">
    {#if stats.last_sync && !stats.last_sync.ok}
      <div class="pana-banner-frame" role="status">
        <div class="pana-banner pana-banner--warning">
          <div class="pana-banner__content">
            <div class="pana-banner__description">
              The last sync failed: {stats.last_sync.error}
            </div>
          </div>
        </div>
      </div>
    {/if}

    <div class="sync">
      <p class="supporting">
        {#if stats.usage_through}
          Usage through {time(stats.usage_through)}. Anthropic reports it about 30 minutes late.
        {:else if stats.last_sync}
          No usage reported yet.
        {:else}
          Not synced yet.
        {/if}
      </p>
      <button
        type="button"
        class="pana-button pana-button--secondary pana-button--sm"
        aria-disabled={syncing}
        aria-busy={syncing}
        onclick={sync}
      >
        {syncing ? 'Syncing…' : 'Sync now'}
      </button>
    </div>

    <div class="stats">
      <div class="pana-card">
        <h3 class="pana-card__title">Today</h3>
        <p class="figure">{n(stats.today.total)}</p>
        <p class="supporting">{split(stats.today)}</p>
        <p class="supporting">Yesterday {n(stats.yesterday.total)}</p>
      </div>
      <div class="pana-card">
        <h3 class="pana-card__title">Last 7 days</h3>
        <p class="figure">{n(stats.last_7_days.total)}</p>
        <p class="supporting">{split(stats.last_7_days)}</p>
      </div>
      <div class="pana-card">
        <h3 class="pana-card__title">Last 30 days</h3>
        <p class="figure">{n(stats.last_30_days.total)}</p>
        <p class="supporting">{split(stats.last_30_days)}</p>
      </div>
      <div class="pana-card">
        <h3 class="pana-card__title">Cost this month</h3>
        <p class="figure">{usd(stats.cost.month_to_date)}</p>
        <p class="supporting">Last month {usd(stats.cost.last_month)}</p>
        {#if stats.cost.through}
          <p class="supporting">Through {weekday(stats.cost.through)} (UTC)</p>
        {/if}
      </div>
    </div>

    <div class="pana-table-scroll">
      <table class="pana-table pana-table--compact" aria-label="Tokens per day, last 7 days">
        <thead>
          <tr>
            <th scope="col">Day</th>
            <th scope="col" data-align="end">In</th>
            <th scope="col" data-align="end">Out</th>
            <th scope="col" data-align="end">Total</th>
          </tr>
        </thead>
        <tbody>
          {#each week as d (d.date)}
            <tr>
              <td>{shortDay(d.date)}</td>
              <td data-align="end">{n(input(d))}</td>
              <td data-align="end">{n(d.output)}</td>
              <td data-align="end">{n(d.total)}</td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>

    <p class="supporting">To keep this current, ask Pana: "Every hour, sync my Claude usage."</p>

    <div class="key-row">
      <p class="mono">Admin key {stats.admin_key.masked}</p>
      <button
        type="button"
        class="pana-button pana-button--ghost pana-button--sm"
        onclick={askRemove}
      >
        Remove
      </button>
    </div>
  </div>
{/if}

<dialog
  bind:this={removeDialog}
  onclose={onRemoveClose}
  class="pana-dialog pana-dialog--alert"
  id="confirm-remove-admin"
  role="alertdialog"
  aria-labelledby="confirm-remove-admin-title"
  aria-describedby="confirm-remove-admin-text"
  style="--pana-dialog-width: 400px"
>
  <form method="dialog" class="pana-dialog__form">
    <div class="pana-dialog__header">
      <div class="pana-dialog__titles">
        <h2 class="pana-dialog__title" id="confirm-remove-admin-title">Remove the admin key?</h2>
      </div>
    </div>
    <div class="pana-dialog__content">
      <span id="confirm-remove-admin-text">
        The synced usage goes too. Your API keys stay. This can't be undone.
      </span>
    </div>
    <div class="pana-dialog__footer">
      <!-- svelte-ignore a11y_autofocus -->
      <button class="pana-button pana-button--secondary" value="cancel" autofocus>Cancel</button>
      <button class="pana-button pana-button--destructive" value="confirm" data-pana-haptic="press">
        Remove key
      </button>
    </div>
  </form>
</dialog>
