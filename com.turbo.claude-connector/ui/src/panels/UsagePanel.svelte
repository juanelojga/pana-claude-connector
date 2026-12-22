<script lang="ts">
  import type { Api, TrickCalls } from '../lib/api';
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

  const count = (value: number) => value.toLocaleString();
  /** Dollars, without showing a small cost as $0.00. */
  const usd = (value: number) =>
    value > 0 && value < 0.01
      ? '< $0.01'
      : value.toLocaleString(undefined, { style: 'currency', currency: 'USD' });
  /** Short, to fit a phone: "+" and "n/a" mean calls whose price is unknown (named above). */
  function trickCost(c: TrickCalls) {
    if (!c.unpriced) return usd(c.cost);
    return c.cost > 0 ? `${usd(c.cost)}+` : 'n/a';
  }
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
              <th scope="col" data-align="end">Cost</th>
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
                <td data-align="end">{trickCost(c)}</td>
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
    <div class="pana-card">
      <h3 class="pana-card__title">Estimated cost this month</h3>
      <p class="figure">{usd(stats.cost.month_to_date)}</p>
      <p class="supporting">Last month {usd(stats.cost.last_month)}</p>
      {#if stats.cost.unpriced_models.length}
        <p class="supporting">
          Not included, price unknown: {stats.cost.unpriced_models.join(', ')}
        </p>
      {/if}
    </div>
    <p class="supporting">
      Counts only calls made through this connector, at Anthropic's list prices. See your real bill
      in the
      <a href="https://platform.claude.com/spending/billing" target="_blank" rel="noreferrer">
        Claude Console
      </a>.
    </p>

    {@render trickCalls(stats.calls)}
  </div>
{/if}
