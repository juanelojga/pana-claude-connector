<script lang="ts">
  import { onMount } from 'svelte';
  import type { Api } from './lib/api';
  import { KeysStore } from './lib/keys.svelte';
  import { pana } from './lib/design';
  import Icon from './lib/Icon.svelte';
  import KeysPanel from './panels/KeysPanel.svelte';
  import AccessPanel from './panels/AccessPanel.svelte';
  import PlaygroundPanel from './panels/PlaygroundPanel.svelte';
  import UsagePanel from './panels/UsagePanel.svelte';

  let { api }: { api: Api } = $props();

  // The api never changes for the life of the page, so read it once.
  // svelte-ignore state_referenced_locally
  const store = new KeysStore(api);
  onMount(() => {
    void store.refresh();
    return store.watch();
  });

  const TABS = [
    { value: 'keys', label: 'Keys' },
    { value: 'access', label: 'Access' },
    { value: 'play', label: 'Playground' },
    { value: 'usage', label: 'Usage' },
  ] as const;
  type Tab = (typeof TABS)[number]['value'];
  let tab = $state<Tab>('keys');
  // Plain values for child props: the build forbids the `{{` an inline expression compiles to.
  const accessActive = $derived(tab === 'access');
  const usageActive = $derived(tab === 'usage');

  // PanaTabs owns selection, arrow keys and panel visibility; Svelte follows its pana-change.
  function tabs(node: HTMLElement) {
    pana(node, ['PanaTabs']);
    const onChange = (event: Event) => {
      tab = (event as CustomEvent<{ value: Tab }>).detail.value;
    };
    node.addEventListener('pana-change', onChange);
    return { destroy: () => node.removeEventListener('pana-change', onChange) };
  }
</script>

<div class="page">
  <div class="pana-tabs" use:tabs>
    <div class="pana-tabs__strip" role="tablist" aria-label="Claude Connector">
      {#each TABS as t (t.value)}
        <button
          id="tb-{t.value}"
          type="button"
          role="tab"
          class="pana-tab"
          data-value={t.value}
          aria-selected={t.value === 'keys'}
          aria-controls="pn-{t.value}"
        >
          <span class="pana-tab__label" data-label={t.label}>{t.label}</span>
        </button>
      {/each}
    </div>
  </div>

  {#if store.status === 'loading'}
    <div class="loading" aria-busy="true" aria-label="Loading your keys">
      {#each [0, 1, 2] as i (i)}
        <div
          class="pana-skeleton"
          aria-hidden="true"
          style="--pana-skeleton-height: 96px; --pana-skeleton-index: {i}"
        ></div>
      {/each}
    </div>
  {:else if store.status === 'error'}
    <div class="pana-empty-state" role="alert">
      <div class="pana-empty-state__icon" aria-hidden="true">
        <Icon name="alert-02" class="pana-icon pana-icon--lg pana-icon--secondary" />
      </div>
      <div class="pana-empty-state__text">
        <h2 class="pana-empty-state__title">Couldn't load your keys</h2>
        <p class="pana-empty-state__description">Check your connection, then try again.</p>
      </div>
      <div class="pana-empty-state__actions">
        <button type="button" class="pana-button pana-button--primary" onclick={store.retry}>
          Try again
        </button>
      </div>
    </div>
  {:else if store.stale}
    <div class="pana-banner-frame" role="status">
      <div class="pana-banner pana-banner--warning">
        <div class="pana-banner__content">
          <div class="pana-banner__description">
            Couldn't refresh your keys. These may be out of date.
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

  <!-- Panels stay mounted (PanaTabs toggles `hidden`); each loads its data when shown. -->
  <div id="pn-keys" role="tabpanel" aria-labelledby="tb-keys" class="panel">
    {#if store.status === 'ready'}<KeysPanel {api} {store} />{/if}
  </div>
  <div id="pn-access" role="tabpanel" aria-labelledby="tb-access" class="panel" hidden>
    {#if store.status === 'ready'}<AccessPanel {api} {store} active={accessActive} />{/if}
  </div>
  <div id="pn-play" role="tabpanel" aria-labelledby="tb-play" class="panel" hidden>
    {#if store.status === 'ready'}<PlaygroundPanel {api} {store} />{/if}
  </div>
  <div id="pn-usage" role="tabpanel" aria-labelledby="tb-usage" class="panel" hidden>
    <UsagePanel {api} active={usageActive} />
  </div>
</div>
