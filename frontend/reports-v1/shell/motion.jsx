import React, {createContext, useContext, useEffect, useLayoutEffect, useMemo, useRef} from 'react';

/**
 * The entrance of a screen: numbers count up and charts rise to the real values in the same 5 seconds and on the same curve.
 * Outside a <MotionScreen> everything is drawn still, so the shared cards and charts do not move on the other screens.
 */
export const ENTER_MS = 5000;
const UPDATE_MS = 1200;   // a number that changes while it is on screen
const MotionContext = createContext({on: false, enter: false, take: ''});
export const useMotion = () => useContext(MotionContext);
export const calm = () => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;

// The entrance plays once for each client and period: coming back to the screen shows the numbers at once.
const played = new Set();

/** `take` names what is being shown (client and period); `ready` says its numbers have arrived. */
export function MotionScreen({take, ready, className = '', children}) {
  const enter = useMemo(() => !calm() && !played.has(take), [take]);
  useEffect(() => {
    if (!ready || !enter) return undefined;
    const timer = setTimeout(() => played.add(take), ENTER_MS);
    return () => clearTimeout(timer);
  }, [take, ready, enter]);
  const value = useMemo(() => ({on: true, enter, take}), [enter, take]);
  return <MotionContext.Provider value={value}><div className={`${className}${enter ? ' is-entering' : ''}`}>{children}</div></MotionContext.Provider>;
}

const NUMBER = /\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?/g;
const read = text => Number(text.replaceAll('.', '').replace(',', '.'));
const shape = text => text.replace(NUMBER, '#');

/** The text with its numbers part of the way (0 to 1) from `from` to the ones it says, written the same way. */
export function between(text, from, part) {
  let index = 0;
  // "1 mil" counts as 0,3 mil, 0,8 mil…, not as 0 mil until the end.
  const least = /\s(mil|mi|bi)\b/.test(text) ? 1 : 0;
  return text.replace(NUMBER, found => {
    const start = from[index++] || 0;
    const decimals = Math.max(least, found.split(',')[1]?.length || 0);
    return (start + (read(found) - start) * part).toLocaleString('pt-BR', {minimumFractionDigits: decimals, maximumFractionDigits: decimals});
  });
}
export const numbersIn = text => (text.match(NUMBER) || []).map(read);
const ease = part => 1 - (1 - part) ** 3;   // the same curve as --rs-rise in shell.css

const running = new Set();
let frame = 0;
const tick = now => {
  running.forEach(step => step(now));
  frame = running.size ? requestAnimationFrame(tick) : 0;
};
// A printed page has the real numbers, whatever the moment.
if (typeof addEventListener === 'function') addEventListener('beforeprint', () => running.forEach(step => step(Infinity)));

/** An already formatted value ("R$ 1.234,50", "12,3%", "8 de 20") whose numbers count up to it, and roll to the next one when it changes. */
export function Count({text}) {
  const {on, enter, take} = useMotion();
  const node = useRef(null), last = useRef({take: null, text: null, until: 0});
  const value = String(text);
  useLayoutEffect(() => {
    const now = performance.now(), before = last.current;
    const entering = enter && before.take !== take;
    const shown = node.current.textContent;
    // Another way of writing it ("9.900" to "10 mil") has nothing in common to roll from.
    const same = before.text != null && shape(before.text) === shape(value);
    const until = entering ? now + ENTER_MS : Math.max(before.until, now + UPDATE_MS);
    last.current = {take, text: value, until};
    if (!on || calm() || !numbersIn(value).length || (!entering && !same && before.until < now)) {node.current.textContent = value; return undefined;}
    const from = same ? numbersIn(shown) : [];
    const step = time => {
      const part = Math.min(1, Math.max(0, (time - now) / (until - now)));
      node.current.textContent = part < 1 ? between(value, from, ease(part)) : value;
      if (part === 1) running.delete(step);
    };
    step(now);
    running.add(step);
    if (!frame) frame = requestAnimationFrame(tick);
    return () => running.delete(step);
  }, [value, take, on, enter]);
  // Not a <span>: the cards style their own spans.
  return <data ref={node} className="rs-count"/>;
}
