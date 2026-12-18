<script lang="ts">
  import type { Api, Key } from '../lib/api';
  import type { KeysStore } from '../lib/keys.svelte';
  import { toast } from '../lib/design';
  import Icon from '../lib/Icon.svelte';

  let { api, store }: { api: Api; store: KeysStore } = $props();

  // The result of the last test in this session, by key id; else the stored last_test.
  let tests = $state<Record<string, { ok: boolean; text: string }>>({});
  let testing = $state<Record<string, boolean>>({});

  function status(k: Key): { ok: boolean; text: string } | null {
    if (tests[k.id]) return tests[k.id];
    if (!k.last_test) return null;
    return k.last_test.ok
      ? { ok: true, text: `Valid · ${k.models.length} models` }
      : { ok: false, text: k.last_test.error ?? 'Test failed' };
  }

  async function test(id: string) {
    if (testing[id]) return;
    testing[id] = true;
    delete tests[id];
    try {
      const r = await api.keyTested({ key_id: id });
      tests[id] = { ok: true, text: `Valid · ${r.models.length} models available` };
    } catch (error) {
      tests[id] = { ok: false, text: error instanceof Error ? error.message : 'Test failed' };
    } finally {
      testing[id] = false;
      await store.refresh();
    }
  }

  // Add: a form dialog. The key goes in a password field and is never shown again.
  let addDialog: HTMLDialogElement;
  let label = $state('');
  let secret = $state('');
  let addError = $state('');
  let saving = $state(false);

  function openAdd() {
    label = '';
    secret = '';
    addError = '';
    if (window.PanaDialog) window.PanaDialog.open(addDialog);
    else addDialog.showModal();
  }

  function closeAdd() {
    if (window.PanaDialog) window.PanaDialog.close(addDialog);
    else addDialog.close();
  }

  async function save(event: SubmitEvent) {
    event.preventDefault();
    if (saving) return;
    if (!secret.trim()) {
      addError = 'Paste your API key.';
      return;
    }
    saving = true;
    try {
      const r = await api.keyAdded({ label: label.trim(), key: secret.trim() });
      secret = '';
      closeAdd();
      await store.refresh();
      void test(r.key.id);
    } catch (error) {
      addError = error instanceof Error ? error.message : "Couldn't save the key.";
    } finally {
      saving = false;
    }
  }

  // Delete: destructive, so confirm that exact key first (docs/frontend.md §4).
  let deleteDialog: HTMLDialogElement;
  let pending = $state<Key | null>(null);

  function askDelete(k: Key) {
    pending = k;
    // returnValue outlives a close: Escape would otherwise reuse the last 'confirm'.
    deleteDialog.returnValue = '';
    deleteDialog.showModal();
  }

  async function onDeleteClose() {
    const k = pending;
    pending = null;
    if (deleteDialog.returnValue !== 'confirm' || !k) return;
    try {
      await store.remove(k.id);
      toast(`Deleted "${k.label}"`);
    } catch (error) {
      console.error('key_deleted failed', error);
      toast("Couldn't delete that key. Try again");
    }
  }
</script>

<div class="stack">
  <p class="supporting">
    Your own Anthropic API keys. They're stored privately on this instance and never shown in full
    again after saving.
  </p>

  {#if store.items.length === 0}
    <div class="pana-empty-state" role="status">
      <div class="pana-empty-state__icon" aria-hidden="true">
        <Icon name="lock-01" class="pana-icon pana-icon--lg pana-icon--secondary" />
      </div>
      <div class="pana-empty-state__text">
        <h2 class="pana-empty-state__title">No keys yet</h2>
        <p class="pana-empty-state__description">Add one to get started.</p>
      </div>
    </div>
  {:else}
    {#each store.items as k (k.id)}
      {@const s = status(k)}
      <div class="pana-card">
        <h3 class="pana-card__title">{k.label}</h3>
        <p class="mono">
          {k.masked} · {Object.keys(k.assignments).length}
          {Object.keys(k.assignments).length === 1 ? 'trick' : 'tricks'}
        </p>
        {#if k.models.length}
          <div class="chips" aria-label="Models">
            {#each k.models as m (m.id)}
              <span class="pana-token pana-token--sm">
                <span class="pana-token__label">{m.id}</span>
              </span>
            {/each}
          </div>
        {/if}
        {#if s}
          <div
            class="pana-field__status pana-field__status--{s.ok ? 'success' : 'error'}"
            role="status"
          >
            {s.text}
          </div>
        {/if}
        <div class="actions">
          <button
            type="button"
            class="pana-button pana-button--secondary pana-button--sm"
            aria-disabled={testing[k.id]}
            aria-busy={testing[k.id]}
            onclick={() => test(k.id)}
          >
            {testing[k.id] ? 'Testing…' : 'Test key'}
          </button>
          <button
            type="button"
            class="pana-button pana-button--ghost pana-button--sm"
            onclick={() => askDelete(k)}
          >
            Delete
          </button>
        </div>
      </div>
    {/each}
  {/if}

  <div>
    <button type="button" class="pana-button pana-button--primary" onclick={openAdd}>
      Add API key
    </button>
  </div>
</div>

<dialog
  bind:this={addDialog}
  class="pana-dialog"
  id="add-key"
  aria-labelledby="add-key-title"
  data-purpose="form"
  style="--pana-dialog-width: 440px"
>
  <form onsubmit={save}>
    <div class="pana-dialog__header">
      <div class="pana-dialog__titles">
        <h2 class="pana-dialog__title" id="add-key-title" tabindex="-1">Add API key</h2>
      </div>
    </div>
    <div class="pana-dialog__content stack">
      <div class="pana-field">
        <div class="pana-field__labels">
          <label class="pana-field__label" for="add-label">
            Label <span class="pana-field__marker">Optional</span>
          </label>
        </div>
        <div class="pana-text-input">
          <input
            class="pana-text-input__input"
            id="add-label"
            placeholder="Personal"
            bind:value={label}
          />
        </div>
      </div>
      <div class="pana-field">
        <div class="pana-field__labels">
          <label class="pana-field__label" for="add-secret">API key</label>
        </div>
        <div class="pana-text-input" class:pana-text-input--error={addError}>
          <input
            class="pana-text-input__input"
            id="add-secret"
            type="password"
            autocomplete="off"
            placeholder="sk-ant-…"
            aria-invalid={addError ? 'true' : undefined}
            aria-describedby={addError ? 'add-secret-s' : undefined}
            bind:value={secret}
          />
        </div>
        {#if addError}
          <div class="pana-field__status pana-field__status--error" id="add-secret-s" role="alert">
            {addError}
          </div>
        {/if}
      </div>
    </div>
    <div class="pana-dialog__footer">
      <button type="button" class="pana-button pana-button--secondary" onclick={closeAdd}>
        Cancel
      </button>
      <button
        type="submit"
        class="pana-button pana-button--primary"
        aria-disabled={saving}
        aria-busy={saving}
      >
        Save and test
      </button>
    </div>
  </form>
</dialog>

<dialog
  bind:this={deleteDialog}
  onclose={onDeleteClose}
  class="pana-dialog pana-dialog--alert"
  id="confirm-delete"
  role="alertdialog"
  aria-labelledby="confirm-delete-title"
  aria-describedby="confirm-delete-text"
  style="--pana-dialog-width: 400px"
>
  <form method="dialog" class="pana-dialog__form">
    <div class="pana-dialog__header">
      <div class="pana-dialog__titles">
        <h2 class="pana-dialog__title" id="confirm-delete-title">
          Delete "{pending?.label ?? ''}"?
        </h2>
      </div>
    </div>
    <div class="pana-dialog__content">
      <span id="confirm-delete-text">Tricks assigned to it will lose access.</span>
    </div>
    <div class="pana-dialog__footer">
      <!-- AlertDialog puts autofocus on the least destructive button. -->
      <!-- svelte-ignore a11y_autofocus -->
      <button class="pana-button pana-button--secondary" value="cancel" autofocus>Cancel</button>
      <button class="pana-button pana-button--destructive" value="confirm" data-pana-haptic="press">
        Delete key
      </button>
    </div>
  </form>
</dialog>
