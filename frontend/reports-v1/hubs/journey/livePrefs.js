// What each person chooses for the Ao vivo of this device (sound, notices, how the screen opens). It is not of the site:
// nobody else sees it, and it works in the public link too.
import {useCallback, useEffect, useState} from 'react';
import {speaker} from './liveSound.js';

const KEY = 'cadu-live-prefs';
export const DEFAULT_PREFS = {sound: false, volume: 60, moments: 'all', notices: true, stage: '3d', window: '60', light: false};
const OPTIONS = {moments: ['all', 'conversions'], stage: ['3d', 'screens'], window: ['15', '30', '60', '1d', 'yesterday', '7d', '30d']};

export function normalizePrefs(value) {
  const prefs = {...DEFAULT_PREFS};
  Object.keys(prefs).forEach(key => {
    const chosen = value?.[key];
    if (typeof chosen !== typeof prefs[key] || (OPTIONS[key] && !OPTIONS[key].includes(chosen))) return;
    prefs[key] = key === 'volume' ? Math.min(100, Math.max(0, chosen || 0)) : chosen;
  });
  return prefs;
}
const read = () => { try { return normalizePrefs(JSON.parse(localStorage.getItem(KEY))); } catch { return {...DEFAULT_PREFS}; } };

/** [prefs, change(patch)]: kept on this device at once. */
export function useLivePrefs() {
  const [prefs, setPrefs] = useState(read);
  const change = useCallback(patch => setPrefs(current => {
    const next = normalizePrefs({...current, ...patch});
    try { localStorage.setItem(KEY, JSON.stringify(next)); } catch { /* private window: lasts while the page is open */ }
    return next;
  }), []);
  return [prefs, change];
}

/** The sound of the page: ['off' | 'waiting' | 'on', toggle]. The browser holds the sound until a first click ('waiting'). */
export function useLiveSound(prefs, change, voice) {
  const [ready, setReady] = useState(speaker.ready);
  useEffect(() => { speaker.set({on: prefs.sound, volume: prefs.volume / 100, moments: prefs.moments, voice}); }, [prefs.sound, prefs.volume, prefs.moments, voice]);
  useEffect(() => { speaker.onState = setReady; setReady(speaker.ready); return () => { speaker.onState = null; }; }, []);
  const mode = !prefs.sound ? 'off' : ready ? 'on' : 'waiting';
  const unlock = useCallback(() => speaker.unlock().then(setReady), []);
  useEffect(() => {
    if (mode !== 'waiting') return undefined;
    const release = event => { if (!event.target.closest?.('[data-sound]')) unlock(); };   // the sound button does it by itself
    document.addEventListener('pointerup', release);
    document.addEventListener('keydown', release);
    return () => { document.removeEventListener('pointerup', release); document.removeEventListener('keydown', release); };
  }, [mode, unlock]);
  const toggle = useCallback(() => {
    const on = mode !== 'on';
    change({sound: on});
    if (on) unlock().then(() => speaker.hello());
  }, [mode, change, unlock]);
  return [mode, toggle];
}
