// Lê os dados globais (catálogo + cliente) e expõe consultas tipadas.
import type { Cenario, DadosCliente, PortalArea, Solucao, Trilho } from './tipos';

const bruto = window.BRAINSTORM;
export const temDados = !!(bruto && bruto.cliente);
export const D: DadosCliente = bruto ?? { cliente: { id: 'vazio', nome: 'Cliente' } };
export const C = D.cliente;
/** Cópia do que veio no dados.js, para restaurar a base editada. */
export const BASE_ORIGINAL = JSON.parse(JSON.stringify({ publicos: D.publicos ?? [], objetivosNegocio: D.objetivosNegocio ?? [] })) as { publicos: NonNullable<DadosCliente['publicos']>; objetivosNegocio: NonNullable<DadosCliente['objetivosNegocio']> };
export const ANO = C.ano ?? new Date().getFullYear() + 1;
export const ANO_ANT = C.anoAnterior ?? ANO - 1;

// Catálogo da Centralcomm + soluções específicas do cliente (estas sobrescrevem pelo id).
export const SOL: Solucao[] = (window.SOLUCOES ?? []).slice();
(D.solucoesCliente ?? []).forEach((x) => {
  const i = SOL.findIndex((s) => s.id === x.id);
  if (i >= 0) SOL[i] = { ...SOL[i], ...x };
  else SOL.push(x);
});
export const METRICAS_GRUPO: Record<string, string[]> = window.METRICAS_POR_GRUPO ?? {};

export const OBJETIVOS: string[] = D.objetivos ?? ['Adoção do app', 'Engajamento', 'Aquisição', 'Presença regional', 'Geração de oportunidades'];
/**
 * Modos de verba nos planos. A verba nunca limita mídias: todas as escolhidas entram.
 * essencial = cada mídia no seu mínimo; livre = a verba ajustada pelo time em cada campanha.
 */
export const CENARIOS: Record<string, Cenario> = {
  essencial: { label: 'Mínimo das mídias', amount: 0, max: 99 },
  livre: { label: 'Verba ajustada', amount: 0, max: 99 }
};

export const sol = (id: string) => SOL.find((s) => s.id === id);

// ───────── portais da área do cliente (Descobrir > Portais) ─────────
export const PORTAIS: PortalArea[] = window.PORTAIS?.portais ?? [];
export const PORTAIS_FONTE = window.PORTAIS ? `${window.PORTAIS.fonte} · ${window.PORTAIS.total} portais` : '';
export const idPortal = (p: number) => 'portal-' + p;
/** Põe um portal da área do cliente no catálogo do quadro (uma vez). */
export function registrarPortal(pid: number): string | null {
  const p = PORTAIS.find((x) => x.id === pid);
  if (!p) return null;
  const id = idPortal(pid);
  if (!sol(id)) SOL.push({
    id, nome: p.nome, grupo: 'Portais e conteúdo', portalId: p.id, link: 'https://' + p.dominio,
    foco: p.nacional ? p.foco : `Notícias · ${p.uf ?? 'regional'}`,
    resumo: p.resumo || `Portal ${p.nacional ? 'nacional' : 'regional' + (p.uf ? ' de ' + p.uf : '')}: ${p.foco}. ${p.dominio}`,
    bomPara: { objetivos: p.nacional ? [] : ['Presença regional'], grupos: [], praca: !p.nacional }
  });
  return id;
}
const FOCO_PORTAL: Record<string, string> = {
  portais: 'Portais especializados', infomoney: 'Investimentos e finanças', 'valor-economico': 'Economia e negócios',
  pegn: 'Pequenas empresas', 'cnn-brasil': 'Notícias gerais', 'canal-rural': 'Agronegócio', 'globo-rural': 'Agronegócio',
  'ge-globo-esporte': 'Esportes', techtudo: 'Tecnologia', 'g1-globo': 'Notícias gerais', r7: 'Notícias gerais',
  uol: 'Portais e serviços', tudogostoso: 'Receitas e culinária', sbt: 'TV e entretenimento', 'portais-regionais-sicoob': 'Notícias locais nas praças'
};
/** Foco editorial do portal, para o rótulo no quadro (a compra via DV360 já é sabida). */
export const focoPortal = (id: string): string => sol(id)?.foco ?? FOCO_PORTAL[id] ?? 'portal';
/** Mídia planejada em outra plataforma (pDOOH Max): sinalizada no plano, sem verba nem estimativa aqui. */
export const planoExterno = (id: string): string | null => sol(id)?.planoExterno ?? (id === 'pdooh' ? 'plataforma pDOOH Max' : null);
/** Anúncios em portais costumam ser comprados em programática pelo Google DV360 (deals/PMP). */
/** Redes de CTV: cada uma com público e preço próprios (não há um "CTV" único). */
export const ehRedeCtv = (id: string): boolean => sol(id)?.grupo === 'Vídeo e streaming' && !['youtube', 'twitch', 'ctv'].includes(id);
export const viaDv360 = (id: string): boolean => sol(id)?.grupo === 'Portais e conteúdo' || id === 'portais';
export const seg = (id: string) => (D.publicos ?? []).find((s) => s.id === id);
export const ant = (id: string) => (D.campanhasAnteriores ?? []).find((a) => a.id === id);
export const porQue = (id: string): string => D.porQue?.[id] ?? sol(id)?.porQue ?? '';

export function trilhosCfg(): { esq: Trilho; dir: Trilho } {
  if (D.trilhos) return D.trilhos;
  const ids = D.solucoesFixas ?? ['portais', 'ctv', 'interativos', 'pdooh'];
  const portal = (id: string) => /portal|portais/.test(id);
  return { esq: { titulo: 'Portais', ids: ids.filter(portal) }, dir: { titulo: 'Soluções', ids: ids.filter((id) => !portal(id)) } };
}
export const idsTrilhos = (): string[] => {
  const t = trilhosCfg();
  return [...t.esq.ids, ...t.dir.ids].filter((id, i, a) => a.indexOf(id) === i);
};

/**
 * Pergunta da reunião (online, ~30 min, montada junto com o cliente).
 * para: 'cliente' quando só o cliente sabe; 'agencia' quando a Centralcomm propõe e o cliente confirma.
 * r: respostas de um clique; sem r, valem as respostas padrão da etapa.
 */
export interface Pergunta { t: string; para: 'cliente' | 'agencia'; r?: string[] }
export interface Etapa { id: string; titulo: string; perguntas: Pergunta[] }
export const ETAPAS: Etapa[] = [
  { id: 'objetivo', titulo: 'Objetivo', perguntas: [
    { t: 'O que essa campanha precisa mudar no negócio?', para: 'cliente' },
    { t: 'Qual número vocês vão olhar para dizer que deu certo?', para: 'cliente', r: ['Contas abertas', 'Downloads do app', 'Leads', 'Alcance da marca', 'Ainda não definimos'] }] },
  { id: 'publico', titulo: 'Público', perguntas: [
    { t: 'Quem precisa ver essa campanha?', para: 'cliente' },
    { t: 'Vocês têm base própria para usar na mídia?', para: 'cliente', r: ['Sim, CRM', 'Sim, usuários do app', 'Sim, pixel no site', 'Não temos', 'Confirmar com o jurídico (LGPD)'] }] },
  { id: 'praca', titulo: 'Praça', perguntas: [
    { t: 'Onde a campanha precisa rodar?', para: 'cliente', r: ['Brasil todo', 'Estados prioritários', 'Capitais', 'Interior', 'Perto das unidades'] },
    { t: 'Alguma cidade ou unidade é prioridade?', para: 'cliente', r: ['Sim, vamos listar agora', 'Não, todas iguais', 'Enviamos depois'] }] },
  { id: 'solucoes', titulo: 'Mídia', perguntas: [
    { t: 'Essas mídias fazem sentido para vocês?', para: 'agencia', r: ['Faz sentido', 'Trocar alguma', 'Incluir outra', 'Vamos pensar'] },
    { t: 'Alguma mídia vocês já usam ou preferem evitar?', para: 'cliente', r: ['Já usamos e funciona', 'Queremos testar novas', 'Evitar alguma', 'Sem restrição'] }] },
  { id: 'medir', titulo: 'Métricas', perguntas: [
    { t: 'Propomos medir por estas métricas. Onde vocês acompanham hoje?', para: 'agencia', r: ['GA4 / site', 'CRM', 'App (MMP)', 'Ainda não medimos'] }] },
  { id: 'formatos', titulo: 'Formatos', perguntas: [
    { t: 'Para esses formatos, as peças já existem?', para: 'agencia', r: ['Já temos peças', 'Vamos produzir', `Adaptar peças de ${ANO_ANT}`, 'Centralcomm produz'] }] },
  { id: 'verba', titulo: 'Verba', perguntas: [
    { t: 'Existe uma faixa de investimento para essa campanha?', para: 'cliente', r: ['Até R$ 60 mil', 'R$ 60 a 150 mil', 'R$ 150 a 300 mil', 'Ainda a definir'] }] },
  { id: 'momento', titulo: 'Inspiração', perguntas: [
    { t: `O que funcionou em ${ANO_ANT} e vale repetir?`, para: 'cliente' },
    { t: 'Tem uma data ou ciclo que a campanha precisa pegar?', para: 'cliente', r: ['Começo do ano', 'Data comercial', 'Safra / plano agrícola', 'Sem data fixa'] }] },
  { id: 'mensagem', titulo: 'Mensagem', perguntas: [
    { t: 'Depois de ver o anúncio, o que a pessoa faz?', para: 'cliente', r: ['Baixa o app', 'Abre conta', 'Chama no WhatsApp', 'Vai à unidade', 'Só lembra da marca'] }] }
];

/** Fontes de dados próprios (1st party). Disponibilidade e base legal (LGPD) se confirmam com o cliente. */
export const DADOS_PROPRIOS = D.dadosProprios ?? [
  { id: 'crm', titulo: 'Base de clientes (CRM)', descricao: 'Lista própria para impactar, criar semelhantes ou excluir quem já é cliente.' },
  { id: 'app', titulo: 'Usuários do app', descricao: 'Quem instalou ou usa o app: reativar, ensinar recursos, vender produtos.' },
  { id: 'site', titulo: 'Visitantes do site (pixel)', descricao: 'Quem visitou páginas de produto e não converteu.' },
  { id: 'leads', titulo: 'Leads de campanhas', descricao: 'Quem deixou contato em campanhas anteriores.' }
];

/** Formatos padrão quando a solução não lista os seus. */
export const FORMATOS_GRUPO: Record<string, string[]> = {
  'Vídeo e streaming': ['Vídeo 15s', 'Vídeo 30s', 'Vídeo 6s (bumper)'],
  'Redes sociais': ['Vídeo vertical', 'Carrossel', 'Imagem', 'Lead ads'],
  'Áudio e podcasts': ['Áudio 30s', 'Banner companion', 'Podcast ad'],
  'Portais e conteúdo': ['Display', 'Native ad', 'Conteúdo patrocinado', 'Vídeo in-read'],
  'Programática e interativos': ['Display', 'Vídeo', 'Rich media'],
  'Telas e mobilidade': ['Vídeo 10s', 'Imagem estática', 'Sync Mobile']
};
/**
 * Investimento mínimo por mídia (Centralcomm): cada portal 5 mil (portais somados 15 mil), redes de CTV 20 mil, áudio 15 mil,
 * interativos 15 mil (pDOOH fica fora: planejado na plataforma pDOOH Max). Mídia sem mínimo informado devolve null. O cliente pode
 * sobrescrever por id em D.minimos.
 */
export function minimoDe(id: string): number | null {
  const proprio = (D as { minimos?: Record<string, number> }).minimos?.[id];
  if (proprio != null) return proprio;
  const s = sol(id);
  if (!s) return null;
  if (planoExterno(id)) return null;
  if (id === 'interativos') return 15000;
  if (id === 'ctv' || ehRedeCtv(id)) return 20000;
  if (s.grupo === 'Portais e conteúdo') return 5000;
  if (s.grupo === 'Áudio e podcasts') return 15000;
  return null;
}
/** Mínimo somado dos portais da campanha (cada portal tem o seu mínimo de 5 mil). */
export const MINIMO_PORTAIS = 15000;

/** Família da mídia, para equilibrar a verba pelo objetivo. */
export type Familia = 'portal' | 'video' | 'ctv' | 'audio' | 'telas' | 'programatica' | 'social';
export function familiaDe(id: string): Familia {
  const g = sol(id)?.grupo ?? '';
  if (g === 'Portais e conteúdo') return 'portal';
  if (id === 'ctv' || ehRedeCtv(id)) return 'ctv';
  if (g === 'Vídeo e streaming') return 'video';
  if (g === 'Áudio e podcasts') return 'audio';
  if (g === 'Telas e mobilidade') return 'telas';
  if (g === 'Redes sociais') return 'social';
  return 'programatica';
}
export const NOME_FAMILIA: Record<Familia, string> = { portal: 'Portais', video: 'Vídeo', ctv: 'CTV', audio: 'Áudio', telas: 'Telas', programatica: 'Programática', social: 'Social' };
/**
 * Peso de cada família por objetivo (1 = só o mínimo, 3 = onde a verba mais rende para o objetivo).
 * Reconhecimento puxa vídeo, CTV e telas; conversão puxa programática, social e portais com contexto.
 */
export const PESO_OBJETIVO: Record<string, Record<Familia, number>> = {
  'Engajamento': { social: 3, video: 2.5, ctv: 2, programatica: 2, portal: 1.5, audio: 1.5, telas: 1 },
  'Adoção do app': { social: 3, programatica: 2.5, video: 2, portal: 1.5, ctv: 1.2, audio: 1, telas: 1 },
  'Aquisição': { programatica: 3, social: 2.5, portal: 2, video: 1.5, ctv: 1.2, audio: 1, telas: 1 },
  'Presença regional': { telas: 3, audio: 2, portal: 2, social: 2, programatica: 1.5, video: 1.5, ctv: 1.5 },
  'Geração de oportunidades': { programatica: 3, portal: 2.5, social: 2, video: 1.2, ctv: 1, audio: 1, telas: 1 }
};
const PESO_PADRAO: Record<Familia, number> = { portal: 1.5, video: 1.5, ctv: 1.5, audio: 1.5, telas: 1.5, programatica: 1.5, social: 1.5 };
export const pesoObjetivo = (goal: string, id: string): number => (PESO_OBJETIVO[goal] ?? PESO_PADRAO)[familiaDe(id)];
/** Base da sugestão para mídia sem mínimo informado (YouTube, social, DV360): valor de referência, não preço. */
export const BASE_SEM_MINIMO = 10000;

/** Interativos rodam dentro de portais e na programática (DV360). */
export const aceitaInterativo = (id: string): boolean => sol(id)?.grupo === 'Portais e conteúdo' || id === 'google-dv360';

export function formatosDe(id: string): string[] {
  const s = sol(id);
  if (!s) return [];
  const base = s.formatos?.length ? s.formatos : FORMATOS_GRUPO[s.grupo] ?? ['Display', 'Vídeo'];
  if (id === 'pdooh') return ['Vídeo 10s (telas digitais)', 'Imagem estática', ...base.filter((f) => !/proporção/.test(f))];
  return aceitaInterativo(id) && !base.some((f) => /interativ/i.test(f)) ? [...base, 'Interativo (quiz, seletor, calculadora)'] : base;
}
/** Respostas de um clique para o balão de perguntas, por etapa. */
export function respostasRapidas(etapa: string, deSolucao: boolean, proprias?: string[]): string[] {
  if (proprias?.length) return proprias;
  if (deSolucao) return ['Sim', 'Não', 'Vamos verificar'];
  const doCliente = D.respostasRapidas?.[etapa];
  if (doCliente?.length) return doCliente;
  switch (etapa) {
    case 'objetivo': return (D.objetivosNegocio ?? []).map((o) => o.titulo).slice(0, 5);
    case 'publico': return (D.publicos ?? []).map((p) => p.title).slice(0, 5);
    case 'praca': return ['Nacional', 'Estados prioritários', 'Interior', 'Capitais', 'Perto das unidades'];
    case 'solucoes': case 'mensagem': return ['Lembrar da marca', 'Explicar o produto', 'Baixar o app / abrir conta', 'Ir à unidade ou WhatsApp'];
    case 'medir': return ['Ativações do app', 'Leads e contas abertas', 'Alcance e lembrança', 'Visitas às unidades', 'Já medimos no CRM'];
    case 'verba': return ['Até R$ 60 mil', 'R$ 60 a 150 mil', 'R$ 150 a 300 mil', 'Ainda a definir'];
    case 'momento': return [...(D.campanhasAnteriores ?? []).map((a) => 'Repetir ' + a.title).slice(0, 3), 'Data do calendário', 'Começar do zero'];
    case 'formatos': return ['Já temos peças', 'Vamos produzir', 'Adaptar peças de ' + ANO_ANT];
    default: return ['Sim', 'Não', 'A confirmar'];
  }
}

export function fonteLink(id?: string): string {
  const f = id ? D.fontes?.[id] : undefined;
  if (!f) return '';
  const e = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c] as string));
  return `<a href="${e(f[1])}" target="_blank" rel="noopener">${e(f[0])}</a>`;
}

// Pasta modelo/ (para a logo da Centralcomm), calculada a partir do próprio bundle: modelo/dist/quadro.js
export const BASE = new URL(/* @vite-ignore */ "../", import.meta.url).href;
