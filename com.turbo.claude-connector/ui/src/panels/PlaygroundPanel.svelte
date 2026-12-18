<script lang="ts">
  import { EFFORTS, type Api, type Effort, type MessagesInput } from '../lib/api';
  import type { KeysStore } from '../lib/keys.svelte';
  import Selector from '../lib/Selector.svelte';

  let { api, store }: { api: Api; store: KeysStore } = $props();

  let keyId = $state('');
  let modelId = $state('');
  let effort = $state('');
  let system = $state('');
  let prompt = $state('');
  let maxTokens = $state('1024');

  const key = $derived(store.find(keyId) ?? store.items[0]);
  const model = $derived(key?.models.find((m) => m.id === modelId) ?? key?.models[0]);
  const modelValue = $derived(model?.id ?? '');
  const levels = $derived(model?.effort ?? []);
  const keyOptions = $derived(
    store.items.map((k) => ({ value: k.id, label: `${k.label} (${k.masked})` })),
  );
  const modelOptions = $derived(key?.models.map((m) => ({ value: m.id, label: m.name })) ?? []);
  const effortOptions = $derived([
    { value: '', label: 'Default' },
    ...EFFORTS.map((e) => ({
      value: e,
      label: e[0].toUpperCase() + e.slice(1),
      disabled: !levels.includes(e),
    })),
  ]);
  const effortValue = $derived(levels.includes(effort as Effort) ? effort : '');

  let sending = $state(false);
  let error = $state('');
  let reply = $state<{ meta: string; text: string } | null>(null);

  async function send(event: SubmitEvent) {
    event.preventDefault();
    if (sending) return;
    if (!key || !model || !prompt.trim()) {
      error = 'Pick a model and write a prompt.';
      return;
    }
    sending = true;
    error = '';
    try {
      const input: MessagesInput = {
        trick_id: 'playground',
        key_id: key.id,
        model: model.id,
        messages: [{ role: 'user', content: prompt.trim() }],
        max_tokens: parseInt(maxTokens, 10) || 1024,
      };
      if (effortValue) input.effort = effortValue as Effort;
      if (system.trim()) input.system = system.trim();
      const r = await api.messages(input);
      const u = r.response.usage;
      reply = {
        meta: [
          r.response.model,
          r.effort ? `effort ${r.effort}` : '',
          u ? `${u.input_tokens} in / ${u.output_tokens} out` : '',
        ]
          .filter(Boolean)
          .join(' · '),
        text: r.text,
      };
    } catch (e) {
      reply = null;
      error = e instanceof Error ? e.message : 'The request failed.';
    } finally {
      sending = false;
    }
  }
</script>

{#if !key}
  <div class="pana-empty-state" role="status">
    <div class="pana-empty-state__text">
      <h2 class="pana-empty-state__title">No keys yet</h2>
      <p class="pana-empty-state__description">Add a key on the Keys tab to try it here.</p>
    </div>
  </div>
{:else}
  <div class="stack">
    <form class="pana-card stack" onsubmit={send}>
      <Selector
        id="play-key"
        label="Key"
        options={keyOptions}
        value={key.id}
        onchange={(v) => (keyId = v)}
      />
      {#if modelOptions.length}
        <Selector
          id="play-model"
          label="Model"
          options={modelOptions}
          value={modelValue}
          onchange={(v) => (modelId = v)}
        />
      {:else}
        <p class="supporting">Test this key on the Keys tab to load its models.</p>
      {/if}
      <div>
        <Selector
          id="play-effort"
          label="Effort"
          options={effortOptions}
          value={effortValue}
          disabled={!levels.length}
          onchange={(v) => (effort = v)}
        />
        {#if model && !levels.length}
          <p class="mono">This model does not support effort.</p>
        {/if}
      </div>
      <div class="pana-field">
        <div class="pana-field__labels">
          <label class="pana-field__label" for="play-system">
            System prompt <span class="pana-field__marker">Optional</span>
          </label>
        </div>
        <div class="pana-text-input">
          <input class="pana-text-input__input" id="play-system" bind:value={system} />
        </div>
      </div>
      <div class="pana-field">
        <div class="pana-field__labels">
          <label class="pana-field__label" for="play-prompt">Prompt</label>
        </div>
        <div class="pana-text-area">
          <textarea
            class="pana-text-area__control"
            id="play-prompt"
            rows="4"
            data-pana-autosize
            bind:value={prompt}></textarea>
        </div>
      </div>
      <div class="pana-field">
        <div class="pana-field__labels">
          <label class="pana-field__label" for="play-max">Max tokens</label>
        </div>
        <div class="pana-field__control">
          <div class="pana-text-input pana-number-input">
            <input
              class="pana-text-input__input pana-number-input__input"
              id="play-max"
              type="text"
              inputmode="numeric"
              role="spinbutton"
              aria-valuemin="1"
              aria-valuenow={Number(maxTokens) || undefined}
              data-step="256"
              value={maxTokens}
              oninput={(e) => (maxTokens = e.currentTarget.value)}
              onchange={(e) => (maxTokens = e.currentTarget.value)}
            />
          </div>
        </div>
      </div>
      {#if error}
        <div class="pana-field__status pana-field__status--error" role="alert">{error}</div>
      {/if}
      <div>
        <button
          type="submit"
          class="pana-button pana-button--primary"
          aria-disabled={sending}
          aria-busy={sending}
        >
          {sending ? 'Sending…' : 'Send'}
        </button>
      </div>
    </form>

    {#if reply}
      <div class="pana-card" role="status" aria-label="Reply">
        <p class="mono">{reply.meta}</p>
        <p class="reply">{reply.text}</p>
      </div>
    {/if}
  </div>
{/if}
