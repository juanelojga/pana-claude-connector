<script lang="ts">
  import type { Api, Tokens, TrickCalls } from '../lib/api';
  import { toast } from '../lib/design';
  import Icon from '../lib/Icon.svelte';
  import { UsageStore } from '../lib/usage.svelte';

  let { api, active }: { api: Api; active: boolean } = $props();

  // The api never changes for the life of the page, so read it once.
  // svelte-ignore state_referenced_locally
  const store = new UsageStore(api);

  // Load when the tab opens, and keep it fresh while it stays open.
  $effect(() => {
    if (!active) return;
    void store.refresh();
    return store.watch();
  });

  async function sync() {
    try {
      await store.sync();
    } catch (error) {
      toast(error instanceof Error ? error.message : "Couldn't sync usage. Try again");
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
      await store.saveKey(secret.trim());
      secret = '';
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
      await store.removeKey();
      toast('Removed the admin key');
    } catch (error) {
      console.error('admin_key_deleted failed', error);
      toast("Couldn't remove the key. Try again");
    }
  }

  const count = (value: number) => value.toLocaleString();
  const usd = (value: number) =>
    value.toLocaleString(undefined, { style: 'currency', currency: 'USD' });
  const dayAndTime = (unix: number) =>
    new Date(unix * 1000).toLocaleString(undefined, {
      weekday: 'short',
      hour: 'numeric',
      minute: '2-digit',
    });
  /** A YYYY-MM-DD date in the reader's words, e.g. "Sun, Dec 20" (or "Sun 20" when short). */
  const formatDay = (date: string, short = false) =>
    new Date(`${date}T12:00:00`).toLocaleDateString(undefined, {
      weekday: 'short',
      day: 'numeric',
      ...(short ? {} : { month: 'short' }),
    });

  // "In" counts every input token: uncached, read from the cache and written to it.
  const input = (t: Tokens) => t.input + t.cache_read + t.cache_write;
  const inAndOut = (t: Tokens) => `${count(input(t))} in · ${count(t.output)} out`;
  const week = $derived(store.stats ? [...store.stats.days.slice(-7)].reverse() : []);
</script>

{#snippet trickCalls(calls: TrickCalls[])}
  <section class="stack" aria-labelledby="calls-title">
    <h3 class="pana-section__title pana-section__title--flush" id="calls-title">
      Calls by trick, last 30 days
    </h3>
    {#if calls.length}
      <div class="pana-table-scroll">
        <table class="pana-table pana-table--compact" aria-labelledby="calls-title">
          <thead>
            <tr>
              <th scope="col">Trick</th>
              <th scope="col" data-align="end">Calls</th>
              <th scope="col" data-align="end">Tokens</th>
              <th scope="col" data-align="end">Errors</th>
            </tr>
          </thead>
          <tbody>
            {#each calls as c (c.trick_id)}
              <tr>
                <!-- <wbr> after each dot, so a long id breaks there before mid-word. -->
                <td class="mono">
                  {#each c.trick_id.split('.') as part, i (i)}{#if i}.<wbr />{/if}{part}{/each}
                </td>
                <td data-align="end">{count(c.calls)}</td>
                <td data-align="end">{count(c.input + c.output)}</td>
                <td data-align="end">{count(c.errors)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
      <p class="supporting">Each trick names itself when it calls, so these are its own words.</p>
    {:else}
      <p class="supporting">No trick has called Claude through this connector yet.</p>
    {/if}
  </section>
{/snippet}

{#if store.status === 'loading'}
  <div class="loading" aria-busy="true" aria-label="Loading usage">
    {#each [0, 1, 2] as i (i)}
      <div
        class="pana-skeleton"
        aria-hidden="true"
        style="--pana-skeleton-height: 88px; --pana-skeleton-index: {i}"
      ></div>
    {/each}
  </div>
{:else if store.status === 'error' || !store.stats}
  <div class="pana-empty-state" role="alert">
    <div class="pana-empty-state__text">
      <h2 class="pana-empty-state__title">Couldn't load usage</h2>
      <p class="pana-empty-state__description">Check your connection, then try again.</p>
    </div>
    <div class="pana-empty-state__actions">
      <button type="button" class="pana-button pana-button--primary" onclick={store.retry}>
        Try again
      </button>
    </div>
  </div>
{:else if !store.stats.admin_key}
  <div class="stack">
    <div class="pana-empty-state" role="status">
      <div class="pana-empty-state__icon" aria-hidden="true">
        <Icon name="square-lock-02" class="pana-icon pana-icon--lg pana-icon--secondary" />
      </div>
      <div class="pana-empty-state__text">
        <h2 class="pana-empty-state__title">Connect your usage</h2>
        <p class="pana-empty-state__description">
          Usage and cost come from Anthropic, read with an Admin API key.
        </p>
      </div>
    </div>
    <form class="stack" onsubmit={saveKey}>
      <div class="pana-field">
        <div class="pana-field__labels">
          <label class="pana-field__label" for="admin-secret">Admin API key</label>
          <span class="pana-field__description" id="admin-secret-d">
            Create one in the Claude Console under Settings, Admin keys.
          </span>
        </div>
        <div class="pana-text-input" class:pana-text-input--error={keyError}>
          <input
            class="pana-text-input__input"
            id="admin-secret"
            type="password"
            autocomplete="off"
            placeholder="sk-ant-admin…"
            aria-invalid={keyError ? 'true' : undefined}
            aria-describedby={keyError ? 'admin-secret-d admin-secret-s' : 'admin-secret-d'}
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
          Save and sync
        </button>
      </div>
    </form>
    {@render trickCalls(store.stats.calls)}
  </div>
{:else}
  {@const stats = store.stats}
  <div class="stack">
    {#if store.stale}
      <div class="pana-banner-frame" role="status">
        <div class="pana-banner pana-banner--warning">
          <div class="pana-banner__content">
            <div class="pana-banner__description">
              Couldn't refresh usage. These numbers may be out of date.
            </div>
          </div>
          <div class="pana-banner__end">
            <button
              type="button"
              class="pana-button pana-button--secondary pana-button--sm"
              onclick={store.retry}
            >
              Try again
            </button>
          </div>
        </div>
      </div>
    {/if}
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
          Usage through {dayAndTime(stats.usage_through)}. Anthropic reports it about 30 minutes
          late.
        {:else if stats.last_sync}
          No usage reported yet.
        {:else}
          Not synced yet.
        {/if}
      </p>
      <button
        type="button"
        class="pana-button pana-button--secondary pana-button--sm"
        aria-disabled={store.syncing}
        aria-busy={store.syncing}
        onclick={sync}
      >
        Sync now
      </button>
    </div>

    <div class="stats">
      <div class="pana-card">
        <h3 class="pana-card__title">Today</h3>
        <p class="figure">{count(stats.today.total)}</p>
        <p class="supporting">{inAndOut(stats.today)}</p>
        <p class="supporting">Yesterday {count(stats.yesterday.total)}</p>
      </div>
      <div class="pana-card">
        <h3 class="pana-card__title">Last 7 days</h3>
        <p class="figure">{count(stats.last_7_days.total)}</p>
        <p class="supporting">{inAndOut(stats.last_7_days)}</p>
      </div>
      <div class="pana-card">
        <h3 class="pana-card__title">Last 30 days</h3>
        <p class="figure">{count(stats.last_30_days.total)}</p>
        <p class="supporting">{inAndOut(stats.last_30_days)}</p>
      </div>
      <div class="pana-card">
        <h3 class="pana-card__title">Cost this month</h3>
        <p class="figure">{usd(stats.cost.month_to_date)}</p>
        <p class="supporting">Last month {usd(stats.cost.last_month)}</p>
        {#if stats.cost.through}
          <p class="supporting">Through {formatDay(stats.cost.through)} (UTC)</p>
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
              <td>{formatDay(d.date, true)}</td>
              <td data-align="end">{count(input(d))}</td>
              <td data-align="end">{count(d.output)}</td>
              <td data-align="end">{count(d.total)}</td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>

    <p class="supporting">To keep this current, ask Pana: "Every hour, sync my Claude usage."</p>

    {@render trickCalls(stats.calls)}

    <div class="key-row">
      <p class="mono">Admin key {stats.admin_key?.masked}</p>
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
