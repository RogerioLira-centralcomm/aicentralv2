// Formatos dos dados (window.SOLUCOES e window.BRAINSTORM) e do estado salvo no navegador.

export interface BomPara {
  objetivos: string[];
  grupos: string[];
  praca: boolean;
}

export interface Solucao {
  id: string;
  nome: string;
  grupo: string;
  resumo: string;
  destaque?: boolean;
  aValidar?: boolean;
  /** foco editorial do portal (economia, agro, notícias da UF...) */
  foco?: string;
  /** planejado em outra plataforma: só sinalizado, fora da verba e da estimativa */
  planoExterno?: string;
  /** id do portal na área do cliente (Descobrir > Portais) */
  portalId?: number;
  porQue?: string;
  icone?: string;
  bomPara?: BomPara;
  quandoUsar?: string[];
  formatos?: string[];
  ambientes?: string[];
  redes?: string[];
  plataformas?: string[];
  veiculos?: string[];
  segmentacao?: string[];
  comoCompra?: string[];
  mensuracao?: string[];
  especificacoes?: string[];
  condicoes?: string[];
  numeros?: string[];
  perguntasParaCliente?: string[];
  metricas?: string[];
  fluxo?: { etapa: string; texto: string }[];
  frase?: string;
  link?: string;
}

export interface Publico {
  id: string;
  title: string;
  group: string;
  product: string;
  signal: string;
  source: string;
  icone?: string;
  /** criado durante a reunião */
  extra?: boolean;
}

export interface CampanhaAnterior {
  id: string;
  start: number;
  end: number;
  image?: string;
  title: string;
  date: string;
  alt?: string;
  tags?: string[];
  source: string;
  extra?: string[];
  description: string;
  detail: string;
  takeaway: string;
}

export interface Cenario {
  label: string;
  amount: number;
  max: number;
}

export interface Trilho {
  titulo: string;
  ids: string[];
}

export type Canal = [string, string];

export interface Campanha {
  id: string;
  title: string;
  nomeAuto?: boolean;
  start: number;
  end: number;
  /** semana do ano (0–51) quando a campanha foi ajustada por semana; sem ela, vale o mês inteiro */
  sIni?: number;
  sFim?: number;
  type: string;
  product: string;
  goal: string;
  kpi: string;
  audience: string;
  theme: string;
  opportunity: string;
  history: string[];
  target: string[];
  channels: Canal[];
  metricas: string[];
  answers: Record<string, string>;
  local: boolean;
  praca: '' | 'nacional' | 'local';
  ufs: string[];
  /** formatos escolhidos por mídia: id da solução → formatos */
  formatos: Record<string, string[]>;
  /** públicos de dados próprios (1p:id) e remarketing (rmk:ant:id / rmk:camp:id) */
  sinais: string[];
  /** respostas do grupo às perguntas do balão */
  respostas: { etapa: string; pergunta: string; resposta: string }[];
  area: 'ambos' | 'capital' | 'interior';
  verbaDefinida: boolean;
  budget: { preset: string; amount: number };
  /** verba por mídia ajustada pelo time (nunca abaixo do mínimo da mídia) */
  verbaMidia?: Record<string, number>;
  origem: string;
  proof?: string;
  source?: string;
}

export type Sugestao = Partial<Campanha> & { id: string; title: string; start: number; end: number; channels: Canal[] };

export interface DadosCliente {
  cliente: {
    id: string;
    nome: string;
    descricao?: string;
    logo?: string;
    cor?: string;
    corEscura?: string;
    ano?: number;
    anoAnterior?: number;
    numeros?: { rotulo: string; valor: string }[];
    fonteNumeros?: string;
  };
  fontes?: Record<string, [string, string]>;
  campanhasAnteriores?: CampanhaAnterior[];
  publicos?: Publico[];
  objetivos?: string[];
  /** UFs onde o cliente é mais forte (opcional, sempre com fonte); recebem ✦ na aba Praça. */
  ufsDestaque?: string[];
  /** respostas prontas por etapa (sobrescrevem as padrão) */
  respostasRapidas?: Record<string, string[]>;
  /** fontes de dados próprios do cliente (1st party) que podem virar público */
  dadosProprios?: { id: string; titulo: string; descricao: string }[];
  objetivosNegocio?: { id: string; titulo: string; objetivo: string; nota?: string; extra?: boolean }[];
  temasAnunciados?: { titulo: string; fonte?: string }[];
  sugestoes?: Sugestao[];
  trilhos?: { esq: Trilho; dir: Trilho };
  solucoesFixas?: string[];
  porQue?: Record<string, string>;
  solucoesCliente?: Solucao[];
  cenarios?: Record<string, Cenario>;
  perguntasExtras?: Record<string, string[]>;
}

export interface Plano {
  id: string;
  nome: string;
  cenario: string;
  camps: string[];
}

export interface Estado {
  v: 1;
  campanhas: Campanha[];
  planos: Plano[];
  material: { registros?: boolean; anteriores?: boolean };
  fixas: string[];
  fixasBase?: string;
  vista: 't1' | 't2' | 't3' | 't4' | 's1' | 's2' | 'ano';
  notas: { publico: string; objetivos: string; proximos: string };
  /** públicos e objetivos de negócio criados na reunião */
  extras: { publicos: Publico[]; objetivos: { id: string; titulo: string; objetivo: string; nota?: string }[] };
  /** base editada na reunião (públicos e objetivos). Sem ela, vale o dados.js do cliente. */
  base?: BaseEditavel;
  /** portais da área do cliente acrescentados na reunião (ids de PORTAIS) */
  portaisExtras?: number[];
  /** grupos dos trilhos abertos por inteiro (fechados mostram só o que está em uso) */
  abertos?: string[];
}

export interface PortalArea {
  id: number; nome: string; dominio: string; foco: string; uf: string | null;
  nacional: boolean; top: number | null; topUf: boolean; resumo: string;
}

export interface BaseEditavel {
  publicos: Publico[];
  objetivosNegocio: { id: string; titulo: string; objetivo: string; nota?: string }[];
}

declare global {
  interface Window {
    BRAINSTORM?: DadosCliente;
    SOLUCOES?: Solucao[];
    METRICAS_POR_GRUPO?: Record<string, string[]>;
    PORTAIS?: { fonte: string; geradoEm: string; total: number; portais: PortalArea[] };
  }
}
