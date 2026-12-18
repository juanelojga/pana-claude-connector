<script lang="ts">
  import type { Api, UsageRow } from '../lib/api';
  import Icon from '../lib/Icon.svelte';

  let { api, active }: { api: Api; active: boolean } = $props();

  let rows = $state<UsageRow[]>([]);
  let status = $state<'loading' | 'ready' | 'error'>('loading');

  async function load() {
    try {
      rows = await api.usage();
      status = 'ready';
    } catch (error) {
      console.error('usage failed', error);
      if (status !== 'ready') status = 'error';
    }
  }

  // Reload each time the tab opens: calls from other tricks never reach this page.
  $effect(() => {
    if (active) void load();
  });

  const n = (value: number) => value.toLocaleString();
</script>

{#if status === 'loading'}
  <div class="loading" aria-busy="true" aria-label="Loading usage">
    {#each [0, 1, 2] as i (i)}
      <div
        class="pana-skeleton"
        aria-hidden="true"
        style="--pana-skeleton-height: 20px; --pana-skeleton-index: {i}"
      ></div>
    {/each}
  </div>
{:else if status === 'error'}
  <div class="pana-empty-state" role="alert">
    <div class="pana-empty-state__text">
      <h2 class="pana-empty-state__title">Couldn't load usage</h2>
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
{:else if rows.length === 0}
  <div class="pana-empty-state" role="status">
    <div class="pana-empty-state__icon" aria-hidden="true">
      <Icon name="inbox" class="pana-icon pana-icon--lg pana-icon--secondary" />
    </div>
    <div class="pana-empty-state__text">
      <h2 class="pana-empty-state__title">No calls yet</h2>
      <p class="pana-empty-state__description">
        Calls from your tricks and the Playground show up here.
      </p>
    </div>
  </div>
{:else}
  <div class="pana-table-scroll">
    <table class="pana-table" aria-label="Token usage by trick and model">
      <thead>
        <tr>
          <th scope="col">Trick</th>
          <th scope="col">Model</th>
          <th scope="col" data-align="end">Calls</th>
          <th scope="col" data-align="end">In</th>
          <th scope="col" data-align="end">Out</th>
        </tr>
      </thead>
      <tbody>
        {#each rows as r, i (i)}
          <tr>
            <td>
              {r.trick_id}
              <div class="mono">{r.key}{r.errors ? ` · ${r.errors} failed` : ''}</div>
            </td>
            <td class="mono">{r.model}</td>
            <td data-align="end">{n(r.calls)}</td>
            <td data-align="end">{n(r.input_tokens)}</td>
            <td data-align="end">{n(r.output_tokens)}</td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
{/if}
