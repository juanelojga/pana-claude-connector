// Freshness rules from docs/frontend.md §4: the agent or a routine can change data at any
// moment, so refetch on `mano-trick-data-changed`, on becoming visible, and on a light poll
// while visible. Returns the cleanup function.
export function watchTrick(trickId: string, refresh: () => unknown, pollMs = 10_000): () => void {
  const onMessage = (event: MessageEvent) => {
    if (event.source !== window.parent) return; // only the Pana app
    const d = event.data;
    if (d?.type === 'mano-trick-data-changed' && d.trick_id === trickId) void refresh();
  };
  const onVisible = () => {
    if (!document.hidden) void refresh();
  };
  const timer = setInterval(onVisible, pollMs);
  window.addEventListener('message', onMessage);
  document.addEventListener('visibilitychange', onVisible);
  return () => {
    clearInterval(timer);
    window.removeEventListener('message', onMessage);
    document.removeEventListener('visibilitychange', onVisible);
  };
}
