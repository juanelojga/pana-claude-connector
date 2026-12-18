<script lang="ts">
  // The design system's Selector (docs/components/selector.md), driven by Svelte state.
  // PanaSelector.attach() takes its options once, so the button is rebuilt when they change.
  import Icon from './Icon.svelte';

  type Option = { value: string; label: string; disabled?: boolean };

  let {
    id,
    label,
    options,
    value,
    disabled = false,
    onchange,
  }: {
    id: string;
    label: string;
    options: Option[];
    value: string;
    disabled?: boolean;
    onchange: (value: string) => void;
  } = $props();

  const current = $derived(options.find((o) => o.value === value)?.label ?? '');

  function selector(node: HTMLButtonElement, initial: string) {
    const api = window.PanaSelector?.attach(node, options, initial, (v) => onchange(v));
    if (!api) console.warn('[pana] PanaSelector is not loaded: add selector to vite.config.ts');
    return {
      update: (v: string) => api?.setValue(v),
      destroy: () => api?.el.remove(),
    };
  }
</script>

<div class="pana-field">
  <div class="pana-field__labels">
    <label class="pana-field__label" for={id}>{label}</label>
  </div>
  {#key JSON.stringify(options)}
    <div class="pana-selector">
      <button
        {id}
        class="pana-selector__value"
        type="button"
        role="combobox"
        aria-expanded="false"
        aria-controls="{id}-list"
        aria-disabled={disabled || options.length === 0}
        use:selector={value}
      >
        <span>{current}</span>
      </button>
      <Icon name="arrow-down-01" class="pana-icon pana-icon--sm pana-icon--secondary" />
    </div>
  {/key}
</div>
