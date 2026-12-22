import React, {useEffect, useLayoutEffect, useRef, useState} from 'react';
import {busy, useBusy, useBusyState, useWaitStart} from './busy.js';

const TURN_MS = 800;     // one turn of .rs-spinner
const APPEAR_MS = 200;   // a wait shorter than this shows nothing
const STEPS_AFTER_MS = 2500;
const STEP_MS = 1600;
const HINT_AFTER_MS = 8000;
/** The hint of the screens that read a whole period. */
export const FIRST_READ = 'O primeiro acesso do dia lê o período inteiro; os próximos abrem na hora.';

/**
 * The one loading of a whole screen: a circle in the middle, always the same, while there is nothing to show.
 * A long wait says, below it, what is being read (`steps`) and why it takes long (`hint`).
 */
export function PageLoading({steps, hint = 'Está demorando mais que o normal. Já vai aparecer.'}) {
  const start = useWaitStart();
  const [elapsed, setElapsed] = useState(() => performance.now() - start);
  // Before the browser paints, so the small circle never shows for one frame between two waits.
  useLayoutEffect(() => busy('page'), []);
  useEffect(() => {
    const timer = window.setInterval(() => setElapsed(performance.now() - start), 500);
    return () => window.clearInterval(timer);
  }, [start]);
  // Only the first render: an animation delay that changes would move the circle.
  const at = useRef(elapsed).current;
  const step = steps && elapsed >= STEPS_AFTER_MS ? steps[Math.min(steps.length - 1, Math.floor((elapsed - STEPS_AFTER_MS) / STEP_MS))] : '';
  return <div className="rs-page-loading" role="status" style={{animationDelay: `${Math.round(APPEAR_MS - at)}ms`}}>
    <i className="rs-spinner is-large" aria-hidden="true" style={{animationDelay: `${-Math.round(at % TURN_MS)}ms`}}/>
    <span>{step ? `${step}…` : 'Carregando…'}</span>
    {hint && elapsed >= HINT_AFTER_MS && <small>{hint}</small>}
  </div>;
}

/**
 * A block still waiting inside a screen that already shows something: it only keeps its place (about `rows` lines), with no
 * circle nor text; the circle beside the title says the screen is loading. `circle` is for dialogs and panels, which cover it.
 */
export function LoadingState({rows = 3, circle = false, label = 'Carregando…'}) {
  useBusy('parts');
  if (circle) return <p className="rs-loading rs-muted" role="status"><i className="rs-spinner" aria-hidden="true"/>{label}</p>;
  return <div className="rs-placeholder" style={{minHeight: rows * 44}} aria-hidden="true"/>;
}

/** The small circle beside the title: some part of the screen is loading or being updated. */
export function BusyMark() {
  const state = useBusyState();
  return <span className="rs-busy" role="status">{state === 'parts' && <><i className="rs-spinner" aria-hidden="true"/><span className="reports-sr-only">Carregando</span></>}</span>;
}

/**
 * A block below the fold: its code runs and its data is asked for only when the person is about to reach it.
 * `rows` keeps its place meanwhile, so the scroll bar does not jump; `id` is for a link that jumps to the block.
 */
export function Later({rows = 6, id, children}) {
  const place = useRef(null);
  const [near, setNear] = useState(typeof IntersectionObserver !== 'function');
  useEffect(() => {
    if (near) return undefined;
    const show = () => setNear(true);
    const observer = new IntersectionObserver(entries => {if (entries.some(entry => entry.isIntersecting)) show();}, {rootMargin: '500px 0px'});
    observer.observe(place.current);
    addEventListener('beforeprint', show);
    return () => {observer.disconnect(); removeEventListener('beforeprint', show);};
  }, [near]);
  return near ? children : <div ref={place} id={id} className="rs-later" style={{minHeight: rows * 44}}/>;
}

// A tab left open across a deploy asks for a file that no longer exists: opening the screen reloads the app, once.
const RELOAD_KEY = 'cadu-reports-reloaded-at';
const reloadOnce = failure => {
  // Offline, reloading would trade the whole app for the browser's own error page.
  if (navigator.onLine === false) throw failure;
  let last = 0;
  try {
    last = Number(sessionStorage.getItem(RELOAD_KEY)) || 0;
    if (Date.now() - last > 30000) {
      sessionStorage.setItem(RELOAD_KEY, String(Date.now()));
      location.reload();
      return new Promise(() => {});
    }
  } catch { /* Without sessionStorage it could reload forever: the screen shows the error instead. */ }
  throw failure;
};

// React keeps the failure of a lazy component for good. The ones that failed are made again only when the person tries again:
// doing it as soon as they fail would download in a loop.
const failed = new Set();
export const retryScreens = () => {failed.forEach(renew => renew()); failed.clear();};

/** A screen whose code is downloaded when it is opened. `load()` starts the download before that. */
export const lazyPage = (read, name) => {
  let wait = null;
  const load = () => {
    // A download that failed is not kept: opening the screen again tries again.
    wait ||= read().then(module => ({default: module[name]})).catch(failure => {wait = null; throw failure;});
    return wait;
  };
  let Screen;
  const renew = () => {Screen = React.lazy(() => load().catch(reloadOnce).catch(failure => {failed.add(renew); throw failure;}));};
  renew();
  const Page = props => <Screen {...props}/>;
  Page.load = () => load().catch(() => {});
  return Page;
};
