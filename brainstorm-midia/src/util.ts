export const MES = ['Jan', 'Fev', 'Mar', 'Abr', 'Mai', 'Jun', 'Jul', 'Ago', 'Set', 'Out', 'Nov', 'Dez'];
export const MES_F = ['Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho', 'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro'];

export const brl = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL', maximumFractionDigits: 0 });
export const brlCurto = (v: number): string => (v >= 1e6 ? 'R$ ' + (v / 1e6).toLocaleString('pt-BR', { maximumFractionDigits: 1 }) + ' mi' : v >= 1e3 ? 'R$ ' + Math.round(v / 1e3) + ' mil' : brl.format(v));

const ESC: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (v: unknown): string => String(v ?? '').replace(/[&<>"']/g, (c) => ESC[c]);

export const $ = <T extends Element = HTMLElement>(q: string, el: ParentNode = document): T | null => el.querySelector<T>(q);
export const $$ = <T extends Element = HTMLElement>(q: string, el: ParentNode = document): T[] => [...el.querySelectorAll<T>(q)];

export const clamp = (n: number, a: number, b: number): number => Math.max(a, Math.min(b, n));
export const novoId = (): string => 'c' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
export const toggle = <T>(lista: T[], v: T): void => {
  const i = lista.indexOf(v);
  if (i >= 0) lista.splice(i, 1);
  else lista.push(v);
};
export const reduzMovimento = (): boolean => matchMedia('(prefers-reduced-motion: reduce)').matches;

/** url() dentro de variável CSS resolve pelo arquivo .css; por isso a imagem vai como endereço absoluto. */
export const urlAbs = (src?: string): string => (src ? new URL(src, document.baseURI).href : '');

// ───────── semanas: o ano em 52 semanas, cada mês com 4 ou 5 (o trimestre tem 13) ─────────
export const SEM_ANO = 52;
export const semDoMes = (m: number): number => Math.floor((m * SEM_ANO) / 12);
export const mesDaSem = (w: number): number => { for (let m = 11; m > 0; m--) if (w >= semDoMes(m)) return m; return 0; };
/** Dias que a semana cobre no mês (a última semana do mês vai até o fim dele). */
export function diasDaSem(w: number, ano: number): { m: number; ini: number; fim: number } {
  const m = mesDaSem(w), i = w - semDoMes(m), ini = 1 + 7 * i;
  const fim = w === semDoMes(m + 1) - 1 ? new Date(ano, m + 1, 0).getDate() : ini + 6;
  return { m, ini, fim };
}
