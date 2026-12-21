// Ícones de traço (24×24) e a escolha do ícone de cada peça.
import { seg, sol } from './dados';

const ICO: Record<string, string> = {
  tela: '<rect x="3" y="4" width="18" height="12" rx="1.5"/><path d="M12 16v4M8 20h8"/>',
  tv: '<rect x="3" y="6" width="18" height="13" rx="2"/><path d="m8 2 4 4 4-4"/>',
  toque: '<path d="M9 11V5a2 2 0 0 1 4 0v6"/><path d="M13 9a2 2 0 0 1 4 0v3a6 6 0 0 1-6 6h-1a5 5 0 0 1-4-2l-2-3a1.6 1.6 0 0 1 2.6-1.9L9 13"/>',
  jornal: '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 8h8M8 12h8M8 16h5"/>',
  play: '<rect x="2" y="5" width="20" height="14" rx="4"/><path d="m10 9 5 3-5 3z"/>',
  celular: '<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>',
  camera: '<rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><path d="M17 7h.01"/>',
  maleta: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 13h18"/>',
  fone: '<path d="M4 15v-3a8 8 0 0 1 16 0v3"/><rect x="3" y="14" width="4" height="6" rx="1.5"/><rect x="17" y="14" width="4" height="6" rx="1.5"/>',
  alvo: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
  carro: '<path d="M5 17h14v-5l-2-5H7l-2 5z"/><circle cx="8" cy="17" r="2"/><circle cx="16" cy="17" r="2"/><path d="M5 12h14"/>',
  sacola: '<path d="M5 8h14l-1 12H6z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
  trator: '<circle cx="7" cy="17" r="3"/><circle cx="18" cy="18" r="2"/><path d="M10 17h6M4 14V8h6l2 6M12 14h7v4M15 14V9"/>',
  mapa: '<path d="m3 6 6-2 6 2 6-2v14l-6 2-6-2-6 2z"/><path d="M9 4v14M15 6v14"/>',
  bola: '<circle cx="12" cy="12" r="9"/><path d="m12 7 4 3-1.5 4.5h-5L8 10z"/><path d="M12 3v4M21 10h-5M3 10h5M7 20l2.5-5.5M17 20l-2.5-5.5"/>',
  chip: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
  grafico: '<path d="M3 20h18"/><path d="M6 16v-4M11 16V8M16 16v-6M20 16V5"/>',
  tendencia: '<path d="m3 17 6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
  loja: '<path d="M4 10v10h16V10"/><path d="M3 10 5 4h14l2 6z"/><path d="M10 20v-5h4v5"/>',
  coracao: '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/>',
  pessoaMais: '<circle cx="9" cy="8" r="4"/><path d="M2 21a7 7 0 0 1 14 0M19 8v6M16 11h6"/>',
  pin: '<path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0z"/><circle cx="12" cy="10" r="3"/>',
  funil: '<path d="M3 4h18l-7 8v7l-4 2v-9z"/>',
  pessoa: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  pessoas: '<circle cx="9" cy="8" r="3.5"/><path d="M2 20a7 7 0 0 1 14 0"/><path d="M16 4.5a3.5 3.5 0 0 1 0 7M18 13.5a7 7 0 0 1 4 6.5"/>',
  raio: '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
  casa: '<path d="m3 11 9-8 9 8"/><path d="M5 10v10h14V10"/>',
  cartao: '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M2 10h20M6 15h4"/>',
  globo: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
  calendario: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
  olho: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  repetir: '<path d="m17 2 4 4-4 4"/><path d="M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4"/><path d="M21 13v2a3 3 0 0 1-3 3H3"/>',
  cursor: '<path d="m4 4 7 17 2.5-7.5L21 11z"/>',
  mensagem: '<path d="M21 12a8 8 0 0 1-12 7l-6 2 2-5.5A8 8 0 1 1 21 12z"/>',
  livro: '<path d="M4 4h6a3 3 0 0 1 3 3v14a2 2 0 0 0-2-2H4z"/><path d="M20 4h-6a3 3 0 0 0-3 3M20 4v15h-7"/>',
  moeda: '<circle cx="12" cy="12" r="9"/><path d="M15 9a3 3 0 0 0-3-1.5c-1.7 0-3 .9-3 2.2 0 3 6 1.6 6 4.6 0 1.3-1.3 2.2-3 2.2a3 3 0 0 1-3-1.5M12 6v1.5M12 16.5V18"/>',
  moedas: '<ellipse cx="9" cy="7" rx="6" ry="3"/><path d="M3 7v5c0 1.7 2.7 3 6 3s6-1.3 6-3V7"/><path d="M9 15v3c0 1.7 2.7 3 6 3s6-1.3 6-3v-5c0-1.7-2.7-3-6-3"/>',
  pino: '<path d="M12 17v5M9 3h6l-1 6 3 3v2H7v-2l3-3z"/>',
  mais: '<path d="M12 5v14M5 12h14"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  nota: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13 7 4 4"/>',
  balao: '<path d="M4 5h16v11H9l-5 4z"/>',
  estrela: '<path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z"/>',
  seta: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  voltar: '<path d="M19 12H5M11 18l-6-6 6-6"/>',
  copiar: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
  lixo: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
  base: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  brilho: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>'
};

export const ico = (n: string, cls = ''): string =>
  `<svg class="ico${cls ? ' ' + cls : ''}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICO[n] ?? ICO.alvo}</svg>`;

const ICO_SOL: Record<string, string> = {
  pdooh: 'tela', eletromidia: 'tela', ctv: 'tv', netflix: 'tv', globoplay: 'tv', 'paramount-plus': 'tv', 'samsung-tv-plus': 'tv', 'disney-plus': 'tv', 'prime-video': 'tv', 'hbo-max': 'tv',
  interativos: 'toque', youtube: 'play', twitch: 'play', tiktok: 'celular', kwai: 'celular', instagram: 'camera', linkedin: 'maleta',
  spotify: 'fone', deezer: 'fone', 'amazon-music': 'fone', 'podcast-ads': 'fone', 'google-dv360': 'alvo', 'gpt-ads': 'mensagem', 'amazon-ads': 'sacola',
  '99': 'carro', uber: 'carro', logan: 'carro', ifood: 'sacola', 'ge-globo-esporte': 'bola', techtudo: 'chip', infomoney: 'tendencia', 'valor-economico': 'tendencia',
  pegn: 'loja', 'canal-rural': 'trator', 'globo-rural': 'trator', tudogostoso: 'casa'
};
const ICO_GRUPO: Record<string, string> = { 'Portais e conteúdo': 'jornal', 'Vídeo e streaming': 'tv', 'Redes sociais': 'celular', 'Áudio e podcasts': 'fone', 'Programática e interativos': 'alvo', 'Telas e mobilidade': 'tela' };
const ICO_OBJ: Record<string, string> = { 'Adoção do app': 'celular', Engajamento: 'coracao', 'Aquisição': 'pessoaMais', 'Presença regional': 'pin', 'Geração de oportunidades': 'funil' };

export function icoSol(id: string): string {
  const s = sol(id);
  if (s?.icone) return s.icone;
  if (ICO_SOL[id]) return ICO_SOL[id];
  if (/regiona/.test(id)) return 'mapa';
  return (s && ICO_GRUPO[s.grupo]) || 'alvo';
}
export function icoPub(id: string): string {
  const p = seg(id);
  if (!p) return 'pessoa';
  if (p.icone) return p.icone;
  const t = (p.title + ' ' + p.product).toLowerCase();
  if (/rural|agro|produtor/.test(t)) return 'trator';
  if (/jovem|jovens/.test(t)) return 'raio';
  if (/famíl|famil/.test(t)) return 'casa';
  if (/praça|praca|local|bairro/.test(t)) return 'pin';
  if (/gestor|financeiro/.test(t)) return 'grafico';
  if (/comércio|comercio|varejo|maquin|sipag/.test(t)) return 'cartao';
  if (/mei|empresa/.test(t)) return 'loja';
  if (/cooperad/.test(t)) return 'pessoas';
  return p.group === 'B2B' ? 'maleta' : p.group === 'Agro' ? 'trator' : 'pessoa';
}
export function icoMet(m: string): string {
  const t = m.toLowerCase();
  if (/alcance|impacto|impress/.test(t)) return 'olho';
  if (/frequ/.test(t)) return 'repetir';
  if (/ctr|clique/.test(t)) return 'cursor';
  if (/lead|conversa|contato/.test(t)) return 'mensagem';
  if (/vídeo|video|vcr|visualiz|escuta/.test(t)) return 'play';
  if (/intera|quiz|jogo|conclus/.test(t)) return 'toque';
  if (/leitura/.test(t)) return 'livro';
  if (/retarget|audiên|audien/.test(t)) return 'alvo';
  if (/visita|praça|praca|local/.test(t)) return 'pin';
  if (/mobile/.test(t)) return 'celular';
  if (/lembran|marca/.test(t)) return 'coracao';
  return 'grafico';
}
export const icoObj = (o: string): string => ICO_OBJ[o] ?? 'alvo';

/** Peça = "tipo:valor" (obj, pub, praca, ant, sol, met, cen, camp). */
export function icoTok(tok: string): string {
  const i = tok.indexOf(':');
  const tipo = tok.slice(0, i);
  const v = tok.slice(i + 1);
  switch (tipo) {
    case 'sol': return icoSol(v);
    case 'obj': return icoObj(v);
    case 'pub': return icoPub(v);
    case 'praca': return v === 'local' ? 'pin' : 'globo';
    case 'uf': return 'mapa';
    case '1p': return 'base';
    case 'rmk': return 'repetir';
    case 'area': return v === 'interior' ? 'trator' : v === 'capital' ? 'loja' : 'mapa';
    case 'ant': return 'calendario';
    case 'met': return icoMet(v);
    case 'cen': return 'moedas';
    case 'camp': return 'pino';
    default: return 'alvo';
  }
}
