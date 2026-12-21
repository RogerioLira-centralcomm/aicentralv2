// Estado salvo no navegador e regras de negócio das campanhas e planos.
import { ANO, ANO_ANT, BASE_ORIGINAL, BASE_SEM_MINIMO, C, CENARIOS, D, DADOS_PROPRIOS, ETAPAS, METRICAS_GRUPO, MINIMO_PORTAIS, SOL, ant, familiaDe, idsTrilhos, minimoDe, pesoObjetivo, planoExterno, registrarPortal, seg, sol, type Familia } from './dados';
import type { BaseEditavel, Campanha, Estado, Plano, Solucao } from './tipos';
import { MES, MES_F, SEM_ANO, clamp, diasDaSem, mesDaSem, novoId, semDoMes } from './util';

const KEY = 'centralcomm-brainstorm-' + C.id + '-' + ANO;

function vazio(): Estado {
  return {
    v: 1, campanhas: [], planos: [], material: {}, fixas: idsTrilhos(), fixasBase: idsTrilhos().join(','),
    vista: 't1', notas: { publico: '', objetivos: '', proximos: '' }, extras: { publicos: [], objetivos: [] }
  };
}
function carregar(): Estado {
  try {
    const s = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Estado | null;
    if (s && s.v === 1) {
      const st: Estado = { ...vazio(), ...s, notas: { ...vazio().notas, ...s.notas } };
      // portais da área do cliente acrescentados na reunião voltam ao catálogo antes de tudo
      const usados = [...st.fixas, ...(s.campanhas ?? []).flatMap((c) => (c.channels ?? []).map((x) => x[0]))]
        .map((id) => /^portal-(\d+)$/.exec(id)?.[1]).filter(Boolean).map(Number);
      st.portaisExtras = [...new Set([...(st.portaisExtras ?? []), ...usados])];
      st.portaisExtras.forEach(registrarPortal);
      st.campanhas = st.campanhas.map((c) => ({ ...novaCampanha(), ...c, id: c.id, metricas: c.metricas ?? [], ufs: c.ufs ?? [], area: c.area ?? 'ambos', formatos: c.formatos ?? {}, respostas: c.respostas ?? [], sinais: c.sinais ?? [] }));
      // verba recalculada pelos mínimos das mídias (o Essencial depende das mídias escolhidas)
      // cenários antigos (essencial/ampliado/integrado com valor fixo) viram verba por mídia a partir dos mínimos
      st.campanhas.forEach((c) => { c.verbaMidia ??= {}; if (!CENARIOS[c.budget.preset]) c.budget.preset = 'livre'; sincronizarVerba(c); });
      st.planos.forEach((p) => { if (!CENARIOS[p.cenario]) p.cenario = 'livre'; });
      // planejamento por trimestre: semestres antigos abrem no trimestre que começa neles
      if (st.vista === 's1') st.vista = 't1'; else if (st.vista === 's2') st.vista = 't3';
      const base = idsTrilhos().join(',');
      if (st.fixasBase !== base) {
        // o que saiu da lista do cliente sai da lateral (continua aparecendo se uma campanha usar)
        const antes = (st.fixasBase ?? '').split(',');
        st.fixas = st.fixas.filter((id) => !antes.includes(id) || idsTrilhos().includes(id));
        idsTrilhos().forEach((id) => { if (!st.fixas.includes(id)) st.fixas.push(id); });
        st.fixasBase = base;
      }
      return st;
    }
  } catch { /* estado inválido: recomeça */ }
  return vazio();
}

export let S: Estado = carregar();
// ───────── base editável (JSON local): públicos e objetivos de negócio ─────────
const clonar = <T>(x: T): T => JSON.parse(JSON.stringify(x)) as T;
/** Usa a base editada na reunião; sem ela, a do dados.js. Itens criados antes (extras) entram na base. */
export function aplicarBase(): void {
  S.extras ??= { publicos: [], objetivos: [] };
  if (!S.base && (S.extras.publicos.length || S.extras.objetivos.length)) {
    S.base = clonar(BASE_ORIGINAL);
    S.base.publicos.push(...S.extras.publicos);
    S.base.objetivosNegocio.push(...S.extras.objetivos);
    S.extras = { publicos: [], objetivos: [] };
  }
  const b = S.base ?? clonar(BASE_ORIGINAL);
  D.publicos = b.publicos;
  D.objetivosNegocio = b.objetivosNegocio;
}
function base(): BaseEditavel {
  S.base ??= clonar(BASE_ORIGINAL);
  return S.base;
}
const novoIdBase = (prefixo: string) => prefixo + Date.now().toString(36) + Math.random().toString(36).slice(2, 5);
export function addPublico(p: { title: string; group: string; signal: string }): void {
  base().publicos.push({ id: novoIdBase('p'), title: p.title, group: p.group, product: '', signal: p.signal || 'Criado na reunião.', source: '' });
  aplicarBase(); salvar();
}
export function removerPublico(id: string): void {
  base().publicos = base().publicos.filter((p) => p.id !== id);
  S.campanhas.forEach((c) => { c.target = c.target.filter((x) => x !== id); nomear(c); });
  aplicarBase(); salvar();
}
export function addObjetivo(o: { titulo: string; objetivo: string; nota: string }): void {
  base().objetivosNegocio.push({ id: novoIdBase('o'), ...o });
  aplicarBase(); salvar();
}
/** Traz portais da área do cliente para o quadro (catálogo + lateral). Devolve quantos entraram. */
export function addPortais(pids: number[]): number {
  let n = 0;
  pids.forEach((pid) => {
    const id = registrarPortal(pid);
    if (!id) return;
    S.portaisExtras = [...new Set([...(S.portaisExtras ?? []), pid])];
    if (!S.fixas.includes(id)) { S.fixas.push(id); n++; }
  });
  salvar();
  return n;
}
export function removerObjetivo(id: string): void {
  base().objetivosNegocio = base().objetivosNegocio.filter((o) => o.id !== id);
  aplicarBase(); salvar();
}
export const baseEditada = (): boolean => !!S.base;
export function restaurarBase(): void { S.base = undefined; aplicarBase(); salvar(); }
export const baseJson = () => ({ tipo: 'base-brainstorm', cliente: C.id, ano: ANO, exportadoEm: new Date().toISOString(), ...clonar(S.base ?? BASE_ORIGINAL) });
export function importarBaseJson(j: { tipo?: string; publicos?: unknown; objetivosNegocio?: unknown }): void {
  if (j.tipo !== 'base-brainstorm' || !Array.isArray(j.publicos) || !Array.isArray(j.objetivosNegocio)) throw new Error('não é uma base do brainstorm');
  S.base = { publicos: j.publicos as BaseEditavel['publicos'], objetivosNegocio: j.objetivosNegocio as BaseEditavel['objetivosNegocio'] };
  aplicarBase(); salvar();
}
aplicarBase();
export function salvar(): boolean {
  try { localStorage.setItem(KEY, JSON.stringify(S)); return true; } catch { return false; }
}
export function substituir(novo: Partial<Estado>): void { S = { ...vazio(), ...novo } as Estado; aplicarBase(); salvar(); }
export function recomecar(): void { const b = S.base; S = vazio(); S.base = b; aplicarBase(); salvar(); }
export const exportavel = () => ({ cliente: C.id, ano: ANO, exportadoEm: new Date().toISOString(), ...S });

// ───────── campanhas ─────────
export const camp = (id: string | null | undefined) => (id ? S.campanhas.find((c) => c.id === id) : undefined);
type Periodo = { start: number; end: number; sIni?: number; sFim?: number };
export const semIni = (c: Periodo): number => c.sIni ?? semDoMes(c.start);
export const semFim = (c: Periodo): number => c.sFim ?? semDoMes(c.end + 1) - 1;
/** Período por semana (o mês acompanha). Se cobrir meses inteiros, volta a ser por mês. */
export function definirSemanas(c: Periodo, ini: number, fim: number): void {
  ini = clamp(ini, 0, SEM_ANO - 1); fim = clamp(Math.max(ini, fim), 0, SEM_ANO - 1);
  c.start = mesDaSem(ini); c.end = mesDaSem(fim);
  if (ini === semDoMes(c.start) && fim === semDoMes(c.end + 1) - 1) { delete c.sIni; delete c.sFim; }
  else { c.sIni = ini; c.sFim = fim; }
}
export function definirMeses(c: Periodo, ini: number, fim: number): void {
  c.start = clamp(Math.min(ini, fim), 0, 11); c.end = clamp(Math.max(ini, fim), 0, 11);
  delete c.sIni; delete c.sFim;
}
export const periodo = (c: Periodo): string => {
  if (c.sIni != null || c.sFim != null) {
    const a = diasDaSem(semIni(c), ANO), b = diasDaSem(semFim(c), ANO);
    return a.m === b.m ? `${a.ini} a ${b.fim} ${MES[a.m]}` : `${a.ini} ${MES[a.m]} a ${b.fim} ${MES[b.m]}`;
  }
  return c.start === c.end ? MES_F[c.start] : MES[c.start] + ' a ' + MES[c.end];
};
export const ordenadas = () => S.campanhas.slice().sort((a, b) => a.start - b.start);

export function novaCampanha(base: Partial<Campanha> = {}): Campanha {
  const cen = { amount: 0 };
  return {
    id: novoId(), title: 'Nova campanha', nomeAuto: true, start: 0, end: 0, type: '', product: '', goal: '', kpi: '', audience: '',
    theme: '', opportunity: '', history: [], target: [], channels: [], metricas: [], answers: {}, local: false, praca: '', ufs: [], area: 'ambos', formatos: {}, respostas: [], sinais: [],
    verbaDefinida: false, budget: { preset: 'livre', amount: cen.amount }, verbaMidia: {}, origem: 'nova', ...base
  };
}
export function criarEm(mes: number, base: Partial<Campanha> = {}): Campanha {
  const dur = base.end != null && base.start != null ? base.end - base.start : 0;
  const c = novaCampanha({ ...base, id: novoId(), start: mes, end: clamp(mes + dur, mes, 11) });
  S.campanhas.push(c);
  salvar();
  return c;
}
export function repetirAnterior(antId: string, mes?: number): Campanha | null {
  const a = ant(antId);
  if (!a) return null;
  const tags = (a.tags ?? []).map((t) => t.toLowerCase());
  const canais = SOL.filter((s) => tags.some((t) => t.includes(s.nome.toLowerCase()))).map((s) => [s.id, 'Manter de ' + ANO_ANT + '.'] as [string, string]);
  return criarEm(mes ?? a.start, {
    title: a.title + ' ' + ANO, nomeAuto: false, start: a.start, end: a.end, history: [a.id], channels: canais,
    theme: a.takeaway, origem: 'repetida', answers: { momento: `Nova edição de “${a.title}” (${a.date}).` }
  });
}
export function daSugestao(id: string): Campanha | null {
  const s = (D.sugestoes ?? []).find((x) => x.id === id);
  if (!s) return null;
  const base = JSON.parse(JSON.stringify(s)) as Partial<Campanha>;
  delete base.id;
  return criarEm(s.start, { ...base, nomeAuto: false, origem: 'sugestão', answers: {}, praca: '', verbaDefinida: false });
}
export function duplicar(c: Campanha): Campanha {
  return criarEm(c.start, JSON.parse(JSON.stringify({ ...c, title: c.title + ' (cópia)', nomeAuto: false })));
}
export function excluir(id: string): void {
  S.campanhas = S.campanhas.filter((x) => x.id !== id);
  S.planos.forEach((p) => { p.camps = p.camps.filter((x) => x !== id); });
  salvar();
}

/** Nome automático: "Objetivo · Público" enquanto o grupo não renomear. */
export function nomear(c: Campanha): void {
  if (c.nomeAuto === false) return;
  const p = c.target[0] ? seg(c.target[0]) : undefined;
  const curto = p ? p.title.replace(/ e .*/, '').replace(/ de empresas$/, '') : '';
  c.title = c.goal ? c.goal + (curto ? ' · ' + curto : '') : curto || 'Nova campanha';
}

// ───────── peças ─────────
export type TipoPeca = 'obj' | 'pub' | 'praca' | 'uf' | 'area' | 'fmt' | '1p' | 'rmk' | 'ant' | 'sol' | 'met' | 'cen' | 'camp';
export const partes = (tok: string): [TipoPeca, string] => {
  const i = tok.indexOf(':');
  return [tok.slice(0, i) as TipoPeca, tok.slice(i + 1)];
};
export function addCanal(c: Campanha, id: string): boolean {
  if (!sol(id) || c.channels.some((x) => x[0] === id)) return false;
  c.channels.push([id, '']);
  return true;
}
export function temPeca(c: Campanha, tok: string): boolean {
  const [t, v] = partes(tok);
  switch (t) {
    case 'obj': return c.goal === v;
    case 'pub': return c.target.includes(v);
    case 'praca': return c.praca === v;
    case 'uf': return c.ufs.includes(v);
    case '1p': case 'rmk': return c.sinais.includes(tok);
    case 'fmt': { const [s, f] = v.split('|'); return !!c.formatos[s]?.includes(f); }
    case 'area': return c.praca === 'local' && c.area === v;
    case 'ant': return c.history.includes(v);
    case 'sol': return c.channels.some((x) => x[0] === v);
    case 'met': return c.metricas.includes(v);
    case 'cen': return c.verbaDefinida && c.budget.preset === v;
    default: return false;
  }
}
/** Aplica a peça e devolve o tipo, ou null se nada mudou. */
export function aplicarPeca(c: Campanha, tok: string): TipoPeca | null {
  const [t, v] = partes(tok);
  if (temPeca(c, tok)) return null;
  if (t === 'obj') c.goal = v;
  else if (t === 'pub') c.target.push(v);
  else if (t === 'praca') { c.praca = v as Campanha['praca']; c.local = v === 'local'; if (v === 'nacional') { c.ufs = []; c.area = 'ambos'; } }
  else if (t === '1p' || t === 'rmk') c.sinais.push(tok);
  else if (t === 'fmt') { const [s, f] = v.split('|'); (c.formatos[s] ??= []).push(f); }
  else if (t === 'uf') { c.ufs.push(v); c.praca = 'local'; c.local = true; }
  else if (t === 'area') { c.area = v as Campanha['area']; c.praca = 'local'; c.local = true; }
  else if (t === 'ant') c.history.push(v);
  else if (t === 'sol') { if (!addCanal(c, v)) return null; }
  else if (t === 'met') { c.metricas.push(v); if (!c.kpi) c.kpi = v; }
  else if (t === 'cen' && v === 'essencial') { c.verbaMidia = {}; c.verbaDefinida = true; sincronizarVerba(c); }
  else return null;
  if (t === 'sol' || t === 'obj') sincronizarVerba(c);
  nomear(c);
  salvar();
  return t;
}
export function removerPeca(c: Campanha, tok: string): void {
  const [t, v] = partes(tok);
  if (t === 'obj') { c.goal = ''; sincronizarVerba(c); }
  if (t === 'pub') c.target = c.target.filter((x) => x !== v);
  if (t === 'praca') { c.praca = ''; c.local = false; c.ufs = []; c.area = 'ambos'; }
  if (t === 'uf') { c.ufs = c.ufs.filter((x) => x !== v); if (!c.ufs.length && c.area === 'ambos') { c.praca = ''; c.local = false; } }
  if (t === 'area') c.area = 'ambos';
  if (t === '1p' || t === 'rmk') c.sinais = c.sinais.filter((x) => x !== tok);
  if (t === 'fmt') { const [s, f] = v.split('|'); c.formatos[s] = (c.formatos[s] ?? []).filter((x) => x !== f); }
  if (t === 'sol') delete c.formatos[v];
  if (t === 'ant') c.history = c.history.filter((x) => x !== v);
  if (t === 'sol') c.channels = c.channels.filter((x) => x[0] !== v);
  if (t === 'met') { c.metricas = c.metricas.filter((x) => x !== v); if (c.kpi === v) c.kpi = c.metricas[0] ?? ''; }
  if (t === 'cen') c.verbaDefinida = false;
  if (t === 'sol') { if (c.verbaMidia) delete c.verbaMidia[v]; sincronizarVerba(c); }
  nomear(c);
  salvar();
}

// ───────── sugestões, métricas, verba ─────────
export function grupos(c: Campanha): Set<string> {
  const g = new Set<string>();
  c.target.forEach((id) => { const p = seg(id); if (p) g.add(p.group); });
  c.type.split(' e ').filter(Boolean).forEach((t) => g.add(t));
  return g;
}
export interface Sugerida { s: Solucao; pontos: number; por: string[] }
export function sugerir(c: Campanha, limite = 6): Sugerida[] {
  const g = grupos(c);
  const escolhidas = new Set(c.channels.map((x) => x[0]));
  return SOL.filter((s) => !escolhidas.has(s.id)).map((s) => {
    const bp = s.bomPara ?? { objetivos: [], grupos: [], praca: false };
    let pontos = 0;
    const por: string[] = [];
    if (c.goal && bp.objetivos.includes(c.goal)) { pontos += 3; por.push(c.goal); }
    const gg = [...g].filter((x) => bp.grupos.includes(x));
    if (gg.length) { pontos += gg.length; por.push(gg.join(', ')); }
    if (c.local && bp.praca) { pontos += 2; por.push('recorte por praça'); }
    if (s.destaque) pontos += 1;
    if (S.fixas.includes(s.id)) pontos += 0.5;
    return { s, pontos, por };
  }).filter((x) => x.pontos >= 2).sort((a, b) => b.pontos - a.pontos).slice(0, limite);
}
export function metricasSugeridas(c: Campanha): string[] {
  const lista: string[] = [];
  c.channels.forEach(([id]) => {
    const s = sol(id);
    (s?.metricas ?? (s ? METRICAS_GRUPO[s.grupo] : undefined) ?? []).forEach((m) => { if (!lista.includes(m)) lista.push(m); });
  });
  return lista;
}
export interface Fatia { id: string; share: number; valor: number }
/** Mídias que entram na verba (as planejadas em outra plataforma, como pDOOH Max, só são sinalizadas). */
export function canaisVerba(c: Campanha): [string, string][] { return c.channels.filter(([id]) => !planoExterno(id)); }
export function canaisExternos(c: Campanha): string[] { return c.channels.map(([id]) => id).filter((id) => planoExterno(id)); }
/** Soma dos mínimos das mídias escolhidas (mídia sem mínimo informado conta zero). */
export function somaMinimos(c: Campanha): number {
  const soma = canaisVerba(c).reduce((s, [id]) => s + (minimoDe(id) ?? 0), 0);
  const portais = canaisVerba(c).filter(([id]) => familiaDe(id) === 'portal').reduce((s, [id]) => s + (minimoDe(id) ?? 0), 0);
  return soma + (portais && portais < MINIMO_PORTAIS ? MINIMO_PORTAIS - portais : 0);
}
/** Verba da mídia na campanha: o ajuste do time, nunca abaixo do mínimo; sem ajuste, o mínimo. */
/**
 * Sugestão de verba por mídia: parte do mínimo (ou da base de referência) e multiplica pelo peso da
 * família no objetivo; a primeira mídia (prioridade) ganha 20%. Arredonda em R$ 5 mil e garante
 * os mínimos, inclusive o mínimo somado dos portais.
 */
export function sugestaoVerba(c: Campanha): Record<string, number> {
  const out: Record<string, number> = {};
  canaisVerba(c).forEach(([id], i) => {
    const min = minimoDe(id) ?? 0;
    const base = Math.max(min, min ? min : BASE_SEM_MINIMO);
    const bruto = base * pesoObjetivo(c.goal, id) * (i === 0 ? 1.2 : 1);
    out[id] = Math.max(min, Math.round(bruto / 5000) * 5000);
  });
  const portais = canaisVerba(c).map(([id]) => id).filter((id) => familiaDe(id) === 'portal');
  const somaPortais = portais.reduce((s, id) => s + out[id], 0);
  if (portais.length && somaPortais < MINIMO_PORTAIS) {
    const falta = MINIMO_PORTAIS - somaPortais;
    portais.forEach((id, i) => { out[id] += Math.ceil(falta / portais.length / 1000) * 1000 * (i === 0 ? 1 : 1); });
  }
  return out;
}
/** Verba da mídia: o ajuste do time (nunca abaixo do mínimo); sem ajuste, a sugestão pelo objetivo. */
export function verbaDaMidia(c: Campanha, id: string): number {
  if (planoExterno(id)) return 0;
  const min = minimoDe(id) ?? 0;
  const v = c.verbaMidia?.[id];
  return Math.max(min, v || (sugestaoVerba(c)[id] ?? min));
}
/** Divisão por família (Portais, Vídeo, CTV...) para mostrar o equilíbrio da verba. */
export function verbaPorFamilia(c: Campanha): { familia: Familia; valor: number }[] {
  const m = new Map<Familia, number>();
  canaisVerba(c).forEach(([id]) => m.set(familiaDe(id), (m.get(familiaDe(id)) ?? 0) + verbaDaMidia(c, id)));
  return [...m.entries()].map(([familia, valor]) => ({ familia, valor })).sort((x, y) => y.valor - x.valor);
}
/** Portais somados abaixo do mínimo do conjunto (15 mil). */
export function portaisAbaixo(c: Campanha): number {
  const ids = canaisVerba(c).map(([id]) => id).filter((id) => familiaDe(id) === 'portal');
  const soma = ids.reduce((s, id) => s + verbaDaMidia(c, id), 0);
  return ids.length && soma < MINIMO_PORTAIS ? MINIMO_PORTAIS - soma : 0;
}
/** Ajuste do time numa mídia. Devolve o valor aplicado (sobe ao mínimo se pedirem menos). */
export function ajustarMidia(c: Campanha, id: string, valor: number): number {
  const v = Math.max(minimoDe(id) ?? 0, Math.round(valor / 100) * 100);
  (c.verbaMidia ??= {})[id] = v;
  c.verbaDefinida = true;
  sincronizarVerba(c);
  salvar();
  return v;
}
/** Total da campanha = soma das mídias. */
export function sincronizarVerba(c: Campanha): void {
  c.budget = { preset: 'livre', amount: canaisVerba(c).reduce((s, [id]) => s + verbaDaMidia(c, id), 0) };
}
/** Verba no modo pedido (planos): só mínimos, ou a verba ajustada pelo time. */
export function valorCenario(c: Campanha, preset: string): number {
  return preset === 'essencial' ? somaMinimos(c) : canaisVerba(c).reduce((s, [id]) => s + verbaDaMidia(c, id), 0);
}
/** Verba por mídia. Todas as mídias escolhidas entram: a verba nunca tira canal do plano. */
export function alocacao(c: Campanha, cfg = c.budget): Fatia[] {
  const so = cfg.preset === 'essencial';
  const canais = canaisVerba(c);
  const valores = canais.map(([id]) => (so ? minimoDe(id) ?? 0 : verbaDaMidia(c, id)));
  const total = valores.reduce((s, v) => s + v, 0);
  return canais.map(([id], i) => ({ id, share: total ? valores[i] / total : 0, valor: valores[i] }));
}

// ───────── progresso (plumbob e barras de necessidades) ─────────
export function etapaFeita(c: Campanha, id: string): boolean {
  const r = ((c.answers[id] ?? '') + c.respostas.filter((x) => x.etapa === id).map((x) => x.resposta).join('')).trim();
  switch (id) {
    case 'objetivo': return !!(c.goal || r);
    case 'publico': return !!(c.target.length || c.sinais.length || r);
    case 'praca': return !!(c.praca || c.ufs.length || r);
    case 'momento': return !!(c.history.length || c.opportunity || r);
    case 'mensagem': return !!(c.theme || r);
    case 'solucoes': return c.channels.length > 0;
    case 'formatos': return c.channels.length > 0 && c.channels.every(([s]) => planoExterno(s) || (c.formatos[s] ?? []).length > 0);
    case 'medir': return !!(c.metricas.length || c.kpi || r);
    case 'verba': return !!(c.verbaDefinida || r);
    default: return !!r;
  }
}
/** Item que falta para a campanha entrar num plano. `aba` diz onde resolver. */
export interface Pendencia { id: string; rotulo: string; aba: string; detalhe?: string }
const ITENS: { id: string; rotulo: string; aba: string }[] = [
  { id: 'objetivo', rotulo: 'Objetivo', aba: 'obj' }, { id: 'publico', rotulo: 'Público', aba: 'pub' }, { id: 'praca', rotulo: 'Praça', aba: 'praca' },
  { id: 'solucoes', rotulo: 'Mídias', aba: 'sol' }, { id: 'formatos', rotulo: 'Formatos', aba: 'fmt' }, { id: 'medir', rotulo: 'Métricas', aba: 'met' },
  { id: 'verba', rotulo: 'Verba', aba: 'cen' }
];
/** Etapas cujas perguntas precisam de ao menos uma resposta do grupo. */
export const ETAPAS_PERGUNTA = ['objetivo', 'publico', 'praca', 'solucoes', 'formatos', 'medir', 'verba'];
export const respondida = (c: Campanha, etapa: string): boolean => c.respostas.some((r) => r.etapa === etapa && r.resposta.trim()) || !!(c.answers[etapa] ?? '').trim();
export function pendencias(c: Campanha): Pendencia[] {
  const out: Pendencia[] = [];
  ITENS.forEach((it) => {
    if (it.id === 'objetivo' ? !c.goal : it.id === 'publico' ? !(c.target.length || c.sinais.length) : it.id === 'praca' ? !(c.praca || c.ufs.length) :
      it.id === 'solucoes' ? !c.channels.length : it.id === 'medir' ? !c.metricas.length : it.id === 'verba' ? !c.verbaDefinida :
      !etapaFeita(c, 'formatos')) {
      let detalhe: string | undefined;
      if (it.id === 'formatos' && c.channels.length) detalhe = c.channels.filter(([s]) => !planoExterno(s) && !(c.formatos[s] ?? []).length).map(([s]) => SOL.find((x) => x.id === s)?.nome ?? s).join(', ');
      out.push({ ...it, detalhe });
    }
  });
  const sem = ETAPAS_PERGUNTA.filter((e) => !respondida(c, e));
  if (sem.length) out.push({ id: 'perguntas', rotulo: 'Respostas do cliente', aba: ({ objetivo: 'obj', publico: 'pub', praca: 'praca', solucoes: 'sol', formatos: 'fmt', medir: 'met', verba: 'cen' } as Record<string, string>)[sem[0]], detalhe: sem.map((e) => ETAPAS.find((x) => x.id === e)?.titulo ?? e).join(', ') });
  return out;
}
const TOTAL_ITENS = ITENS.length + 1;
export const prontidao = (c: Campanha): number => {
  const p = pendencias(c);
  const semResp = ETAPAS_PERGUNTA.filter((e) => !respondida(c, e)).length;
  // cada item vale 1; as respostas valem proporcionalmente ao que já foi respondido
  const faltam = p.filter((x) => x.id !== 'perguntas').length + semResp / ETAPAS_PERGUNTA.length;
  return Math.max(0, (TOTAL_ITENS - faltam) / TOTAL_ITENS);
};
export const etapasFeitas = (c: Campanha) => ETAPAS.map((e) => etapaFeita(c, e.id));

const PESO_ALCANCE: Record<string, number> = { 'Vídeo e streaming': 35, 'Telas e mobilidade': 30, 'Redes sociais': 30, 'Áudio e podcasts': 22, 'Programática e interativos': 22, 'Portais e conteúdo': 18 };
export interface Barra { id: string; rotulo: string; valor: number; icone: string; dica: string }
export function necessidades(c: Campanha): Barra[] {
  const sols = c.channels.map((x) => sol(x[0])).filter((s): s is Solucao => !!s);
  const alcance = Math.min(100, sols.reduce((t, s) => t + (PESO_ALCANCE[s.grupo] ?? 20), 0));
  const precisao = Math.min(100, c.target.length * 30 + c.sinais.length * 25 + (c.goal ? 30 : 0));
  const locais = sols.filter((s) => s.bomPara?.praca).length;
  const local = c.praca === 'nacional' ? 100 : c.praca === 'local' ? Math.min(100, 20 + (c.ufs.length ? 20 : 0) + (c.area !== 'ambos' ? 10 : 0) + locais * 25) : 0;
  return [
    { id: 'alcance', rotulo: 'Alcance', valor: alcance, icone: 'olho', dica: 'Sobe com vídeo, telas e redes.' },
    { id: 'precisao', rotulo: 'Precisão', valor: precisao, icone: 'alvo', dica: 'Objetivo claro e públicos definidos.' },
    { id: 'local', rotulo: c.praca === 'nacional' ? 'Nacional' : 'Presença local', valor: local, icone: c.praca === 'nacional' ? 'globo' : 'pin', dica: 'Praça escolhida e mídias com recorte local.' },
    { id: 'medicao', rotulo: 'Medição', valor: Math.min(100, c.metricas.length * 40), icone: 'grafico', dica: 'Métricas escolhidas; a primeira é o KPI.' },
    { id: 'verba', rotulo: 'Verba', valor: c.verbaDefinida ? 100 : 0, icone: 'moedas', dica: 'Cenário de investimento.' }
  ];
}

// ───────── dados próprios e remarketing ─────────
/** Nome legível de um sinal: "Base de cooperados (CRM)" ou "Remarketing · Goleada de Ofertas". */
export function sinalNome(tok: string): string {
  const [t, v] = partes(tok);
  if (t === '1p') return DADOS_PROPRIOS.find((d) => d.id === v)?.titulo ?? v;
  const [orig, id] = v.split(':');
  const nome = orig === 'ant' ? ant(id)?.title : camp(id)?.title;
  return 'Remarketing · ' + (nome ?? id);
}
/** Campanhas que podem alimentar remarketing desta: as de ANO_ANT e as do ano que começam antes. */
export function fontesRemarketing(c: Campanha): { tok: string; titulo: string; sub: string }[] {
  return [
    ...(D.campanhasAnteriores ?? []).map((a) => ({ tok: 'rmk:ant:' + a.id, titulo: a.title, sub: a.date })),
    ...S.campanhas.filter((x) => x.id !== c.id && x.start < c.start).sort((a, b) => a.start - b.start).map((x) => ({ tok: 'rmk:camp:' + x.id, titulo: x.title, sub: periodo(x) + ' · ' + ANO }))
  ];
}

// ───────── praças: estados e capital/interior ─────────
export const UFS: Record<string, [string, string]> = {
  AC: ['Acre', 'Norte'], AP: ['Amapá', 'Norte'], AM: ['Amazonas', 'Norte'], PA: ['Pará', 'Norte'], RO: ['Rondônia', 'Norte'], RR: ['Roraima', 'Norte'], TO: ['Tocantins', 'Norte'],
  AL: ['Alagoas', 'Nordeste'], BA: ['Bahia', 'Nordeste'], CE: ['Ceará', 'Nordeste'], MA: ['Maranhão', 'Nordeste'], PB: ['Paraíba', 'Nordeste'], PE: ['Pernambuco', 'Nordeste'], PI: ['Piauí', 'Nordeste'], RN: ['Rio Grande do Norte', 'Nordeste'], SE: ['Sergipe', 'Nordeste'],
  DF: ['Distrito Federal', 'Centro-Oeste'], GO: ['Goiás', 'Centro-Oeste'], MT: ['Mato Grosso', 'Centro-Oeste'], MS: ['Mato Grosso do Sul', 'Centro-Oeste'],
  ES: ['Espírito Santo', 'Sudeste'], MG: ['Minas Gerais', 'Sudeste'], RJ: ['Rio de Janeiro', 'Sudeste'], SP: ['São Paulo', 'Sudeste'],
  PR: ['Paraná', 'Sul'], RS: ['Rio Grande do Sul', 'Sul'], SC: ['Santa Catarina', 'Sul']
};
export const REGIOES = ['Sul', 'Sudeste', 'Centro-Oeste', 'Nordeste', 'Norte'];
export const AREAS: Record<Campanha['area'], string> = { ambos: 'Capital e interior', capital: 'Capitais e regiões metropolitanas', interior: 'Interior' };
/** Texto curto da praça: "Nacional", "SC · PR · interior", "Por praça". */
export function pracaTexto(c: Campanha): string {
  if (c.praca === 'nacional') return 'Nacional';
  if (c.praca !== 'local') return '';
  const ufs = c.ufs.length > 4 ? c.ufs.slice(0, 4).join(' · ') + ` +${c.ufs.length - 4}` : c.ufs.join(' · ');
  const area = c.area === 'interior' ? 'interior' : c.area === 'capital' ? 'capitais' : '';
  return [ufs || 'Por praça', area].filter(Boolean).join(' · ');
}
export function pracaLonga(c: Campanha): string {
  if (c.praca === 'nacional') return 'Nacional';
  if (c.praca !== 'local') return '';
  const ufs = c.ufs.map((u) => UFS[u]?.[0] ?? u).join(', ');
  return (ufs || 'Recorte por praça') + ' · ' + AREAS[c.area];
}

// ───────── planos ─────────
export const plano = (id: string | null | undefined) => (id ? S.planos.find((p) => p.id === id) : undefined);
export function novoPlano(nome?: string, cenario = 'ampliado', camps: string[] = []): Plano {
  const p: Plano = { id: novoId(), nome: nome ?? 'Plano ' + (S.planos.length + 1), cenario, camps };
  S.planos.push(p);
  salvar();
  return p;
}
export function itensPlano(p: Plano) {
  return p.camps.map((id) => camp(id)).filter((c): c is Campanha => !!c).sort((a, b) => a.start - b.start).map((c) => {
    const amount = valorCenario(c, p.cenario);
    const aloc = alocacao(c, { preset: p.cenario, amount });
    return { c, aloc, total: aloc.length ? amount : 0 };
  });
}
export function resumoPlano(p: Plano) {
  const itens = itensPlano(p);
  const objs = new Set<string>(), pubs = new Set<string>(), sols = new Set<string>(), meses = new Set<number>();
  itens.forEach(({ c, aloc }) => {
    if (c.goal) objs.add(c.goal);
    c.target.forEach((t) => pubs.add(t));
    aloc.forEach((a) => sols.add(a.id));
    for (let m = c.start; m <= c.end; m++) meses.add(m);
  });
  return { itens, total: itens.reduce((s, x) => s + x.total, 0), objs, pubs, sols, meses };
}
