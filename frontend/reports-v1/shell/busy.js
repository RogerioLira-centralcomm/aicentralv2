import {useEffect, useRef, useSyncExternalStore} from 'react';

/**
 * What is loading right now, counted in one place, so the screen shows one circle and never several:
 * `page` counts screens with nothing to show yet (the big circle); `parts` counts blocks and readings
 * of a screen that already has something (the small circle beside the title).
 */
const counts = {page: 0, parts: 0};
const listeners = new Set();
let snapshot = 'idle';
const publish = () => {
  const next = counts.page ? 'page' : counts.parts ? 'parts' : 'idle';
  if (next === snapshot) return;
  snapshot = next;
  listeners.forEach(listener => listener());
};
/** Counts one thing loading and returns the function that says it ended (calling it twice is harmless). */
export const busy = kind => {
  let open = true;
  counts[kind] += 1;
  publish();
  return () => {
    if (!open) return;
    open = false;
    counts[kind] -= 1;
    if (kind === 'page' && !counts.page) endedAt = performance.now();
    publish();
  };
};
export const useBusy = kind => useEffect(() => busy(kind), [kind]);
const subscribe = listener => {listeners.add(listener); return () => listeners.delete(listener);};
export const useBusyState = () => useSyncExternalStore(subscribe, () => snapshot);

// Opening a screen goes through several waits in a row (the app, the site, the code of the page, its numbers). They are one
// wait for whoever is looking: the circle that comes next goes on from where the previous one was, instead of starting again.
// The page opens with the same circle in its HTML (app_v1.html), so the first wait starts at zero.
const CONTINUES_MS = 400;
let startedAt = 0;
let endedAt = 0;
export const useWaitStart = () => {
  const start = useRef(null);
  if (start.current === null) {
    const now = performance.now();
    if (!counts.page && endedAt && now - endedAt > CONTINUES_MS) startedAt = now;
    start.current = startedAt;
  }
  return start.current;
};
