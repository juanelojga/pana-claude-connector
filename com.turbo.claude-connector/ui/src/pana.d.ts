// Globals set by the design system's classic scripts in gui/design/ (loaded before app.js).
// Add the ones your GUI calls; docs/components/<name>.md lists each component's JS API.
interface PanaToastOptions {
  message: string;
  action?: string;
  onAction?: () => void;
  duration?: number;
}

interface Window {
  PanaToast?: { show(options: PanaToastOptions): { dismiss(): void; el: HTMLElement } };
  PanaIcons?: { svg(name: string, cls?: string): string; names: string[] };
  PanaHaptics?: { press(): void };
  PanaDialog?: {
    open(dialog: HTMLDialogElement, opener?: Element): void;
    close(dialog: HTMLDialogElement): void;
  };
  PanaTooltip?: { attach(el: Element, label: string): void };
  PanaTabs?: { attach(el: Element): void };
  PanaSelector?: {
    attach(
      combobox: Element,
      options: { value: string; label: string; disabled?: boolean }[],
      value: string,
      onChange: (value: string) => void,
    ): { setValue(value: string): void; el: HTMLElement };
  };
}
