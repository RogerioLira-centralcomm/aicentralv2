// Estado da interface (o que está aberto) e componentes simples: aviso e confirmação.
import { $, esc } from './util';

export type Aba = 'obj' | 'pub' | 'praca' | 'sol' | 'fmt' | 'met' | 'cen' | 'ant';
export interface Gaveta { tipo: string; id?: string; q?: string }

export const ui = {
  capa: true,
  palco: null as string | null,
  aba: 'obj' as Aba,
  filtroMidia: 'sug' as 'sug' | 'esq' | 'dir' | 'todas',
  pergunta: 0,
  anotar: false,
  gaveta: null as Gaveta | null,
  hover: null as string | null,
  planos: false,
  planoFoco: null as string | null,
  prontoAntes: 0
};

let avisoT = 0;
export function avisar(txt: string): void {
  let el = $('.aviso');
  if (!el) {
    el = document.createElement('div');
    el.className = 'aviso';
    el.setAttribute('role', 'status');
    document.body.appendChild(el);
  }
  el.textContent = txt;
  el.classList.remove('sai');
  window.clearTimeout(avisoT);
  avisoT = window.setTimeout(() => { el?.classList.add('sai'); window.setTimeout(() => el?.remove(), 300); }, 2400);
}

export function confirmar(titulo: string, texto: string, rotulo: string, acao: () => void): void {
  const camada = $('#camada-modal');
  if (!camada) return;
  camada.innerHTML = `<div class="modal-veu"><div class="modal" role="alertdialog" aria-label="${esc(titulo)}"><h2>${esc(titulo)}</h2><p>${esc(texto)}</p>` +
    `<div class="linha"><button class="btn" data-modal="nao">Cancelar</button><button class="btn primario" data-modal="sim">${esc(rotulo)}</button></div></div></div>`;
  $<HTMLButtonElement>('[data-modal="nao"]', camada)?.focus();
  camada.onclick = (ev) => {
    const alvo = ev.target as HTMLElement;
    const b = alvo.closest<HTMLElement>('[data-modal]');
    if (!b && !alvo.classList.contains('modal-veu')) return;
    camada.innerHTML = '';
    if (b?.dataset.modal === 'sim') acao();
  };
}
export const modalAberto = (): boolean => !!$('#camada-modal')?.innerHTML;
export const fecharModal = (): void => { const m = $('#camada-modal'); if (m) m.innerHTML = ''; };
