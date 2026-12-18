<script lang="ts">
  import { EFFORTS, type Api, type AssignmentInput, type Effort, type Grantee } from '../lib/api';
  import type { KeysStore } from '../lib/keys.svelte';
  import { toast } from '../lib/design';
  import Icon from '../lib/Icon.svelte';
  import Selector from '../lib/Selector.svelte';

  let { api, store, active }: { api: Api; store: KeysStore; active: boolean } = $props();

  let keyId = $state('');
  const key = $derived(store.find(keyId) ?? store.items[0]);
  const keyOptions = $derived(
    store.items.map((k) => ({ value: k.id, label: `${k.label} (${k.masked})` })),
  );
  const effortOptions = [
    { value: '', label: 'Default' },
    ...EFFORTS.map((e) => ({ value: e, label: e[0].toUpperCase() + e.slice(1) })),
  ];

  // The installed tricks, loaded the first time the tab opens.
  let tricks = $state<Grantee[]>([]);
  let tricksStatus = $state<'idle' | 'loading' | 'ready' | 'error'>('idle');

  async function loadTricks() {
    tricksStatus = 'loading';
    try {
      tricks = await api.listTricks();
      tricksStatus = 'ready';
    } catch (error) {
      console.error('list_tricks failed', error);
      tricksStatus = 'error';
    }
  }

  $effect(() => {
    if (active && tricksStatus === 'idle') void loadTricks();
  });

  let busy = $state<Record<string, boolean>>({});

  async function set(input: AssignmentInput) {
    if (busy[input.trick_id]) return;
    busy[input.trick_id] = true;
    try {
      await api.assignmentSet(input);
    } catch (error) {
      console.error('assignment_set failed', error);
      toast(error instanceof Error ? error.message : "Couldn't save that change. Try again");
    } finally {
      // Stay busy until the refreshed grants are on screen: the next toggle builds on them.
      try {
        await store.refresh();
      } finally {
        busy[input.trick_id] = false;
      }
    }
  }

  function toggleTrick(t: Grantee, on: boolean) {
    if (!key) return;
    void set(
      on
        ? { key_id: key.id, trick_id: t.id, models: [] }
        : { key_id: key.id, trick_id: t.id, remove: true },
    );
  }

  function toggleModel(t: Grantee, model: string, on: boolean) {
    if (!key) return;
    const current = key.assignments[t.id] ?? [];
    const models = on ? [...current, model] : current.filter((m) => m !== model);
    void set({ key_id: key.id, trick_id: t.id, models });
  }

  function setEffort(t: Grantee, effort: string) {
    if (!key) return;
    void set({ key_id: key.id, trick_id: t.id, effort: (effort || 'default') as Effort });
  }

  // aria-disabled keeps the control focusable, so block the change ourselves.
  const blockWhileBusy = (t: Grantee) => (event: MouseEvent) => {
    if (busy[t.id]) event.preventDefault();
  };

  const slug = (id: string) => id.replace(/[^a-z0-9]+/gi, '-');
</script>

<div class="stack">
  <p class="supporting">
    Choose which tricks may use a key, and which models each one may call. Test the key first to
    load its models.
  </p>

  {#if !key}
    <div class="pana-empty-state" role="status">
      <div class="pana-empty-state__text">
        <h2 class="pana-empty-state__title">No keys yet</h2>
        <p class="pana-empty-state__description">Add a key on the Keys tab first.</p>
      </div>
    </div>
  {:else}
    <Selector
      id="access-key"
      label="Key"
      options={keyOptions}
      value={key.id}
      onchange={(v) => (keyId = v)}
    />

    {#if !key.models.length}
      <div class="pana-empty-state" role="status">
        <div class="pana-empty-state__text">
          <h2 class="pana-empty-state__title">No models loaded</h2>
          <p class="pana-empty-state__description">
            Test this key on the Keys tab to load its models.
          </p>
        </div>
      </div>
    {:else if tricksStatus === 'loading' || tricksStatus === 'idle'}
      <div class="loading" aria-busy="true" aria-label="Loading your tricks">
        {#each [0, 1, 2] as i (i)}
          <div
            class="pana-skeleton"
            aria-hidden="true"
            style="--pana-skeleton-height: 48px; --pana-skeleton-index: {i}"
          ></div>
        {/each}
      </div>
    {:else if tricksStatus === 'error'}
      <div class="pana-banner-frame" role="alert">
        <div class="pana-banner pana-banner--error">
          <div class="pana-banner__content">
            <div class="pana-banner__description">Couldn't load your tricks.</div>
          </div>
          <div class="pana-banner__end">
            <button
              type="button"
              class="pana-button pana-button--secondary pana-button--sm"
              onclick={loadTricks}
            >
              Try again
            </button>
          </div>
        </div>
      </div>
    {:else if tricks.length === 0}
      <div class="pana-empty-state" role="status">
        <div class="pana-empty-state__icon" aria-hidden="true">
          <Icon name="inbox" class="pana-icon pana-icon--lg pana-icon--secondary" />
        </div>
        <div class="pana-empty-state__text">
          <h2 class="pana-empty-state__title">No other tricks installed</h2>
          <p class="pana-empty-state__description">
            Tricks that call Claude through this connector show up here.
          </p>
        </div>
      </div>
    {:else}
      <div class="pana-card">
        {#each tricks as t (t.id)}
          {@const granted = key.assignments[t.id]}
          <div class="grant" aria-busy={busy[t.id]}>
            <label class="pana-switch-field pana-switch-field--label-start">
              <input
                type="checkbox"
                role="switch"
                class="pana-switch"
                checked={!!granted}
                aria-disabled={busy[t.id]}
                onclick={blockWhileBusy(t)}
                onchange={(e) => toggleTrick(t, e.currentTarget.checked)}
              />
              <span class="pana-switch-field__labels">
                <span class="pana-switch-field__label">{t.name}</span>
                <span class="pana-switch-field__description mono">{t.id}</span>
              </span>
            </label>

            {#if granted}
              <Selector
                id="effort-{slug(t.id)}"
                label="Default effort"
                options={effortOptions}
                value={key.efforts[t.id] ?? ''}
                onchange={(v) => setEffort(t, v)}
              />
              <fieldset class="models">
                <legend class="pana-field__label">Models</legend>
                {#each key.models as m (m.id)}
                  <div class="pana-checkbox-input">
                    <label class="pana-checkbox-input__row">
                      <input
                        type="checkbox"
                        class="pana-checkbox"
                        checked={granted.includes(m.id)}
                        aria-disabled={busy[t.id]}
                        onclick={blockWhileBusy(t)}
                        onchange={(e) => toggleModel(t, m.id, e.currentTarget.checked)}
                      />
                      <span class="pana-checkbox-input__labels">
                        <span class="pana-checkbox-input__label">{m.name}</span>
                      </span>
                    </label>
                  </div>
                {/each}
              </fieldset>
            {/if}
          </div>
        {/each}
      </div>
    {/if}
  {/if}
</div>
