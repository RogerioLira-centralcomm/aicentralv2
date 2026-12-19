import React, {useEffect, useRef, useState} from 'react';

/** A number that eases to each new value; with introMs it first counts up from 0 when it appears. */
export function FlowLiveValue({value, decimals = false, introMs = 0}) {
  const available = value !== null && value !== undefined && Number.isFinite(Number(value));
  const target = Number.isFinite(Number(value)) ? Number(value) : 0;
  const previous = useRef(introMs ? 0 : target);
  const intro = useRef(introMs);
  const [display, setDisplay] = useState(introMs ? 0 : target);
  const [changed, setChanged] = useState(false);
  useEffect(() => {
    const from = previous.current;
    previous.current = target;
    if (from === target) return;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      setDisplay(target);
      return;
    }
    const duration = intro.current || 650;
    const first = Boolean(intro.current);
    intro.current = 0;
    if (!first) setChanged(true);
    let frame;
    const started = performance.now();
    const tick = now => {
      const progress = Math.min(1, (now - started) / duration);
      setDisplay(from + (target - from) * (1 - (1 - progress) ** 3));
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    const timer = window.setTimeout(() => setChanged(false), 1100);
    return () => {cancelAnimationFrame(frame);window.clearTimeout(timer);};
  }, [target]);
  const format = number => new Intl.NumberFormat('pt-BR', {maximumFractionDigits: decimals ? 1 : 0}).format(number);
  if (!available) return <span aria-label="Indisponível">—</span>;
  return <span className={`reports-live-value${changed ? ' is-updated' : ''}`} aria-label={format(target)}><span aria-hidden="true">{format(display)}</span></span>;
}
