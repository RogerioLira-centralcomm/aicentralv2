/**
 * Estimativa de resultado por campanha, a partir de benchmarks de mercado exportados do app
 * (modelo/benchmarks.js, gerado por ferramentas/exportar_benchmarks.py).
 *
 * Mesma conta de aicentralv2/estrategias/estimativa.py: faixa entre os percentis 30 e 70 de
 * custo (CPM ou CPC) e CTR por canal; a população da praça limita o alcance; capital encarece
 * e interior barateia o custo. Mídia sem benchmark fica "a cotar", sem número inventado.
 */
import { alocacao, semFim, semIni } from './estado';
import type { Campanha } from './tipos';

interface BenchCanal { modelo: 'cpm' | 'cpc'; custoMin: number; custoMax: number; ctrMin: number; ctrMax: number }
interface Benchmarks {
  geradoEm: string;
  origem: string;
  canais: Record<string, BenchCanal>;
  alias: Record<string, string>;
  conversao: Record<string, { nome: string; min: number; max: number }>;
  frequencia: [number, number];
  alcancavel: number;
  tetoCobertura: number;
  quantis: [number, number];
  freqAlerta: number;
  fatorCusto: Record<string, number>;
  populacao: { fonte: string; brasil: number; ufs: Record<string, { pop: number; capital: number }> };
}

export const BENCH: Benchmarks | null = (window as unknown as { BENCHMARKS?: Benchmarks }).BENCHMARKS ?? null;

export type Faixa = [number, number];
export interface LinhaEstimativa {
  id: string;
  valor: number;
  aCotar: boolean;
  modelo?: 'cpm' | 'cpc';
  custo?: Faixa; // CPM ou CPC efetivo, já com o fator da praça
  ctr?: Faixa; // fração
  impressoes?: Faixa;
  cliques?: Faixa;
}
export interface Estimativa {
  verba: number;
  verbaEstimada: number; // parte da verba que tem benchmark
  linhas: LinhaEstimativa[];
  impressoes: Faixa;
  cliques: Faixa;
  alcance: Faixa;
  alcancePct: Faixa;
  frequencia: Faixa;
  cpm: Faixa;
  ctr: Faixa;
  resultadoNome: string;
  resultado: Faixa;
  custoResultado: Faixa;
  pop: number;
  pracaTxt: string;
  pracaDefinida: boolean;
  fator: number;
  saturado: boolean;
  /** semanas no ar e verba por semana: a duração muda frequência e alcance */
  semanas: number;
  verbaSemana: number;
  freqSemana: Faixa;
  aCotar: string[];
}

// Clique de mídia de topo ajuda, mas converte menos (igual ao peso "Consideração" do app).
const PESO_CLIQUE = 0.5;

const q = (lo: number, hi: number, k: 0 | 1) => lo + (hi - lo) * (BENCH?.quantis[k] ?? (k ? 0.7 : 0.3));

/** Benchmark do canal, pelo id ou pelo apelido (ex.: instagram → meta-ads). */
export function benchDe(id: string): BenchCanal | null {
  if (!BENCH) return null;
  return BENCH.canais[id] ?? BENCH.canais[BENCH.alias[id] ?? ''] ?? null;
}

export interface PracaEst { pop: number; fator: number; txt: string; definida: boolean }
/** População e fator de custo da praça da campanha. Sem UF escolhida vale Brasil. */
export function pracaEst(c: Campanha): PracaEst {
  const r = praca(c);
  return { ...r, definida: c.praca === 'nacional' || (c.praca === 'local' && c.ufs.length > 0) };
}
function praca(c: Campanha): { pop: number; fator: number; txt: string } {
  const P = BENCH!.populacao;
  const fc = BENCH!.fatorCusto;
  if (c.praca !== 'local' || !c.ufs.length) return { pop: P.brasil, fator: fc.brasil ?? 1, txt: 'Brasil' };
  let pop = 0, pesado = 0;
  c.ufs.forEach((uf) => {
    const u = P.ufs[uf];
    if (!u) return;
    const cap = u.capital, int = u.pop - u.capital;
    if (c.area === 'capital') { pop += cap; pesado += cap * (fc.capital ?? 1.15); }
    else if (c.area === 'interior') { pop += int; pesado += int * (fc.interior ?? 0.92); }
    else { pop += u.pop; pesado += u.pop * (fc.estado ?? 1); }
  });
  if (!pop) return { pop: P.brasil, fator: 1, txt: 'Brasil' };
  const area = c.area === 'capital' ? ' (capitais)' : c.area === 'interior' ? ' (interior)' : '';
  return { pop, fator: pesado / pop, txt: c.ufs.join(', ') + area };
}

/** Resultado que o objetivo busca: nome e taxa de conversão do clique. */
function conversao(c: Campanha): { nome: string; min: number; max: number } {
  const t = BENCH!.conversao;
  const g = (c.goal || '').toLowerCase();
  const chave = /app/.test(g) ? 'app' : /aquisi|oportunidade|lead|venda/.test(g) ? 'landing' : 'site-visitas';
  return t[chave] ?? t.site ?? { nome: 'visitas ao site', min: 0.55, max: 0.8 };
}

const SEMANAS_REF = 4;
export function estimar(c: Campanha): Estimativa | null {
  if (!BENCH || !c.verbaDefinida || !c.channels.length) return null;
  const pr = pracaEst(c);
  const imp: Faixa = [0, 0], cli: Faixa = [0, 0], cliConv: Faixa = [0, 0];
  let verbaEst = 0;
  const aCotar: string[] = [];
  const linhas = alocacao(c).map(({ id, valor }): LinhaEstimativa => {
    const b = benchDe(id);
    if (!b) { aCotar.push(id); return { id, valor, aCotar: true }; }
    verbaEst += valor;
    const custo: Faixa = [q(b.custoMax, b.custoMin, 0) * pr.fator, q(b.custoMax, b.custoMin, 1) * pr.fator]; // [pior, melhor]
    const ctr: Faixa = [q(b.ctrMin, b.ctrMax, 0), q(b.ctrMin, b.ctrMax, 1)];
    let i: Faixa, k: Faixa;
    if (b.modelo === 'cpc') {
      k = [valor / custo[0], valor / custo[1]];
      i = [ctr[1] ? k[0] / ctr[1] : 0, ctr[0] ? k[1] / ctr[0] : 0];
    } else {
      i = [(valor / custo[0]) * 1000, (valor / custo[1]) * 1000];
      k = [i[0] * ctr[0], i[1] * ctr[1]];
    }
    for (const j of [0, 1] as const) { imp[j] += i[j]; cli[j] += k[j]; cliConv[j] += k[j] * PESO_CLIQUE; }
    return { id, valor, aCotar: false, modelo: b.modelo, custo: [custo[1], custo[0]], ctr, impressoes: i, cliques: k };
  });

  // A faixa de frequência do benchmark vale para um voo típico de 4 semanas. Voo mais longo acumula
  // frequência (com retorno decrescente: raiz das semanas); voo curto concentra menos contatos por pessoa.
  const semanas = Math.max(1, semFim(c) - semIni(c) + 1);
  const fatorDur = Math.min(2.5, Math.max(0.5, Math.sqrt(semanas / SEMANAS_REF)));
  const fMin = Math.max(1.2, BENCH.frequencia[0] * fatorDur), fMax = Math.max(1.5, BENCH.frequencia[1] * fatorDur);
  const alcancaveis = pr.pop * BENCH.alcancavel;
  const teto = alcancaveis * BENCH.tetoCobertura;
  let alc: Faixa = [imp[0] / fMax, imp[1] / fMin];
  let saturado = alc[1] > teto;
  if (saturado) alc = [Math.min(alc[0], teto * 0.8), teto];
  const freq = [alc[0] ? imp[0] / alc[0] : 0, alc[1] ? imp[1] / alc[1] : 0].sort((a, b) => a - b) as Faixa;
  saturado = saturado && freq[1] >= BENCH.freqAlerta * fatorDur; // o alerta também escala com a duração
  const cv = conversao(c);
  const res: Faixa = [cliConv[0] * q(cv.min, cv.max, 0), cliConv[1] * q(cv.min, cv.max, 1)];
  return {
    verba: c.budget.amount,
    verbaEstimada: verbaEst,
    linhas,
    impressoes: imp,
    cliques: cli,
    alcance: alc,
    alcancePct: [alcancaveis ? (100 * alc[0]) / alcancaveis : 0, alcancaveis ? (100 * alc[1]) / alcancaveis : 0],
    frequencia: freq,
    cpm: [imp[1] ? (verbaEst / imp[1]) * 1000 : 0, imp[0] ? (verbaEst / imp[0]) * 1000 : 0],
    ctr: [imp[0] ? cli[0] / imp[0] : 0, imp[1] ? cli[1] / imp[1] : 0],
    resultadoNome: cv.nome,
    resultado: res,
    custoResultado: [res[1] >= 1 ? verbaEst / res[1] : 0, res[0] >= 1 ? verbaEst / res[0] : 0],
    pop: pr.pop,
    pracaTxt: pr.txt,
    pracaDefinida: pr.definida,
    fator: pr.fator,
    saturado,
    aCotar,
    semanas,
    verbaSemana: verbaEst / semanas,
    freqSemana: [freq[0] / semanas, freq[1] / semanas],
  };
}

// ───────── formatação ─────────
/** Dois algarismos significativos: 1.234.567 → 1.200.000. */
const redondo = (n: number) => {
  n = Math.round(n);
  if (n < 100) return n;
  const casas = String(n).length - 2;
  return Math.round(n / 10 ** casas) * 10 ** casas;
};
export function numero(n: number): string {
  n = redondo(n);
  if (n >= 1_000_000) return (n / 1_000_000).toLocaleString('pt-BR', { maximumFractionDigits: 1 }) + ' mi';
  if (n >= 10_000) return Math.round(n / 1000).toLocaleString('pt-BR') + ' mil';
  return n.toLocaleString('pt-BR');
}
export const faixaNum = ([a, b]: Faixa) => (redondo(a) === redondo(b) ? numero(a) : `${numero(a)} a ${numero(b)}`);
const reais = (n: number) => n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL', maximumFractionDigits: n < 10 ? 2 : 0 });
export const faixaReais = ([a, b]: Faixa) => (a && b ? `${reais(a)} a ${reais(b)}` : '—');
export const faixaPct = ([a, b]: Faixa, casas = 2) => `${(a * 100).toLocaleString('pt-BR', { maximumFractionDigits: casas })}% a ${(b * 100).toLocaleString('pt-BR', { maximumFractionDigits: casas })}%`;
export const faixaVezes = ([a, b]: Faixa) => `${a.toLocaleString('pt-BR', { maximumFractionDigits: 1 })} a ${b.toLocaleString('pt-BR', { maximumFractionDigits: 1 })}`;
export const faixaPctAlcance = ([a, b]: Faixa) => (b < 1 ? 'menos de 1%' : `${Math.max(1, Math.round(a))}% a ${Math.round(b)}%`);
