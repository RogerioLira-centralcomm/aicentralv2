// Animações com Motion: entrada em cascata, mola de encaixe, voo da peça, confete e números rolando.
import { animate, stagger } from 'motion';
import { reduzMovimento } from './util';

type Alvo = Element | Element[] | NodeListOf<Element> | null;
const lista = (a: Alvo): Element[] => (!a ? [] : a instanceof Element ? [a] : [...a]);

export function entrar(alvo: Alvo, atraso = 0.035): void {
  const els = lista(alvo);
  if (!els.length || reduzMovimento()) return;
  animate(els, { opacity: [0, 1], y: [14, 0] }, { delay: stagger(atraso), duration: 0.38, ease: [0.2, 0.8, 0.2, 1] });
}

export function mola(alvo: Alvo, de = 0.4): void {
  const els = lista(alvo);
  if (!els.length || reduzMovimento()) return;
  animate(els, { scale: [de, 1], opacity: [0, 1] }, { type: 'spring', stiffness: 520, damping: 16 });
}

export function sacudir(el: Element | null): void {
  if (!el || reduzMovimento()) return;
  animate(el, { x: [0, -7, 7, -4, 4, 0] }, { duration: 0.4 });
}

export function pulsar(el: Element | null): void {
  if (!el || reduzMovimento()) return;
  animate(el, { scale: [1, 1.12, 1] }, { duration: 0.45, ease: 'easeOut' });
}

/** Faz uma cópia de `origem` voar até o centro de `destino`. */
export async function voar(origem: Element, destino: Element): Promise<void> {
  if (reduzMovimento()) return;
  const a = origem.getBoundingClientRect();
  const b = destino.getBoundingClientRect();
  const clone = origem.cloneNode(true) as HTMLElement;
  clone.classList.add('voando');
  Object.assign(clone.style, { position: 'fixed', left: a.left + 'px', top: a.top + 'px', width: a.width + 'px', height: a.height + 'px', margin: '0', zIndex: '90', pointerEvents: 'none' });
  document.body.appendChild(clone);
  const dx = b.left + b.width / 2 - (a.left + a.width / 2);
  const dy = b.top + b.height / 2 - (a.top + a.height / 2);
  // com a aba em segundo plano a animação pode não terminar: nunca espera mais que 650 ms
  const anim = animate(clone, { x: [0, dx * 0.55, dx], y: [0, dy - 90, dy], scale: [1, 1.08, 0.5], opacity: [1, 1, 0.2] }, { duration: 0.5, ease: [0.3, 0.7, 0.3, 1] });
  await Promise.race([anim, new Promise((ok) => window.setTimeout(ok, 650))]);
  clone.remove();
}

const CORES = ['#fdb515', '#26cd7c', '#2f6fd6', '#b3261e', '#8d6fe0', '#00AE9D'];
export function confete(perto: Element | null, quantos = 34): void {
  if (!perto || reduzMovimento()) return;
  const r = perto.getBoundingClientRect();
  const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
  for (let i = 0; i < quantos; i++) {
    const p = document.createElement('i');
    p.className = 'confete';
    p.style.left = cx + 'px';
    p.style.top = cy + 'px';
    p.style.background = CORES[i % CORES.length];
    document.body.appendChild(p);
    const ang = Math.random() * Math.PI * 2;
    const dist = 90 + Math.random() * 170;
    animate(p, {
      x: [0, Math.cos(ang) * dist], y: [0, Math.sin(ang) * dist - 60, Math.sin(ang) * dist + 80],
      rotate: [0, Math.random() * 540 - 270], opacity: [1, 1, 0]
    }, { duration: 1.1 + Math.random() * 0.5, ease: 'easeOut' }).then(() => p.remove());
  }
}

/** Rola um número de `de` até `ate` formatando com `fmt`. */
export function contar(el: Element | null, de: number, ate: number, fmt: (v: number) => string): void {
  if (!el) return;
  if (reduzMovimento() || de === ate) { el.textContent = fmt(ate); return; }
  animate(de, ate, { duration: 0.6, ease: 'easeOut', onUpdate: (v) => { el.textContent = fmt(Math.round(v)); } });
}

/** Barras: anima a largura de 0 (ou do valor anterior) até o novo valor. */
export function encher(el: HTMLElement, de: number, ate: number): void {
  if (reduzMovimento()) { el.style.width = ate + '%'; return; }
  animate(el, { width: [de + '%', ate + '%'] }, { type: 'spring', stiffness: 160, damping: 20 });
}
