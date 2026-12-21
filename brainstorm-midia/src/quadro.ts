// Quadro principal: capa, topo, linha do tempo (ano anterior × próximo ano), laterais de soluções e base.
import { entrar } from './anima';
import { renderConstrucao } from './construcao';
import { ANO, ANO_ANT, BASE, C, D, DADOS_PROPRIOS, OBJETIVOS, ETAPAS, PORTAIS, ehRedeCtv, focoPortal, planoExterno, porQue, seg, sol, trilhosCfg } from './dados';
import { renderGaveta } from './gaveta';
import { ico, icoObj, icoPub, icoSol } from './icones';
import { S, baseEditada, semFim, semIni, camp, etapaFeita, periodo, pracaLonga, pracaTexto, prontidao, sinalNome } from './estado';
import { renderPlanos } from './planos';
import type { Campanha, CampanhaAnterior } from './tipos';
import { ui } from './ui';
import { $, $$, MES, MES_F, diasDaSem, esc, semDoMes, urlAbs } from './util';

export const VISTAS: Record<string, [number, number]> = { t1: [0, 2], t2: [3, 5], t3: [6, 8], t4: [9, 11], s1: [0, 5], s2: [6, 11], ano: [0, 11] };
/**
 * Janela da linha do tempo. Trimestre = colunas por semana (13), com os meses no cabeçalho;
 * Ano = colunas por mês. ini/fim dão a coluna de cada campanha na unidade da janela.
 */
export interface Janela { porSemana: boolean; a: number; b: number; cols: number; meses: [number, number] }
export function janela(): Janela {
  const [va, vb] = VISTAS[S.vista] ?? VISTAS.t1;
  const porSemana = S.vista.startsWith('t');
  const a = porSemana ? semDoMes(va) : va, b = porSemana ? semDoMes(vb + 1) - 1 : vb;
  return { porSemana, a, b, cols: b - a + 1, meses: [va, vb] };
}
export const unIni = (j: Janela, c: { start: number; end: number; sIni?: number; sFim?: number }) => (j.porSemana ? semIni(c) : c.start);
export const unFim = (j: Janela, c: { start: number; end: number; sIni?: number; sFim?: number }) => (j.porSemana ? semFim(c) : c.end);

export function logoCliente(): string {
  const nome = `<span class="nome">${esc(C.nome)}</span>`;
  if (!C.logo) return nome;
  return `<img src="${esc(C.logo)}" alt="${esc(C.nome)}" onerror="this.hidden=true;this.nextElementSibling.hidden=false"><span class="nome" hidden>${esc(C.nome)}</span>`;
}

function topo(): string {
  const v = (id: string, rot: string, dica = '') => `<button class="btn" data-act="vista" data-v="${id}" aria-pressed="${S.vista === id}"${dica ? ` title="${dica}"` : ''}>${rot}</button>`;
  return `<header class="topo">
    <div class="marca"><img src="${BASE}marca/logo-centralcomm.png" alt=""><div><strong>centralcomm</strong><span>Media Brainstorm</span></div></div>
    <button class="cliente-bloco" data-act="capa" title="Abrir a capa">${logoCliente()}<span class="ano">${ANO}</span></button>
    <div class="acoes"><div class="grupo-vista" role="group" aria-label="Período visível">${v('t1', 'T1', 'Jan a Mar, por semana')}${v('t2', 'T2', 'Abr a Jun, por semana')}${v('t3', 'T3', 'Jul a Set, por semana')}${v('t4', 'T4', 'Out a Dez, por semana')}${v('ano', 'Ano', 'Visão do ano, por mês')}</div>
      <button class="btn nova-top" data-act="nova-rapida">${ico('mais')} Nova campanha</button>
      <button class="btn" data-act="sugestoes">${ico('brilho')} Ideias prontas</button>
      <button class="btn destaque" data-act="planos">${ico('moedas')} Planos de mídia${S.planos.length ? ' · ' + S.planos.length : ''}</button>
      <button class="btn" data-act="resumo" title="Resumo para imprimir">${ico('livro')}</button>
      <button class="btn" data-act="mais" aria-label="Mais opções">⋯</button>
      <button class="btn" data-act="tela" title="Tela cheia (F)">⛶</button></div></header>`;
}

const CTV_GENERICO = 'ctv';
function grupoTrilho(id: string): string {
  const g = sol(id)?.grupo ?? '';
  if (ehRedeCtv(id) || id === CTV_GENERICO) return 'CTV · redes';
  if (id === 'youtube' || id === 'twitch') return 'Vídeo';
  return g === 'Áudio e podcasts' ? 'Áudio' : g === 'Telas e mobilidade' ? 'Telas' : g === 'Programática e interativos' ? 'Programática' : g === 'Redes sociais' ? 'Social' : g;
}
function rotuloSol(id: string): string {
  const s = sol(id)!;
  const ext = planoExterno(id);
  if (ext) return ext;
  if (s.grupo === 'Portais e conteúdo') return focoPortal(id);
  if (ehRedeCtv(id)) return 'rede CTV';
  if (s.grupo === 'Áudio e podcasts') return id === 'podcast-ads' ? 'podcasts' : 'streaming de áudio';
  return s.grupo;
}
function cartaoSol(id: string, auto = false, mini = false): string {
  const s = sol(id);
  if (!s) return '';
  const usos = S.campanhas.filter((c) => c.channels.some((x) => x[0] === id)).length;
  const ext = planoExterno(id);
  const cls = `sol${mini ? ' mini' : ''}${s.aValidar ? ' a-cotar' : ''}${ext ? ' externo' : ''}${usos ? ' em-uso' : ''}`;
  const titulo = (ext ? `Planejado na ${ext}: só sinalizado aqui. ` : '') + (porQue(id) || rotuloSol(id));
  if (mini) return `<button class="${cls}" title="${esc(s.nome + ' · ' + titulo)}" draggable="true" data-drag="sol:${esc(id)}" data-act="ficha" data-id="${esc(id)}" data-sol="${esc(id)}">` +
    `${esc(s.nome)}${usos ? `<span class="usos">${usos}</span>` : ''}</button>`;
  return `<button class="${cls}" title="${esc(titulo)}" draggable="true" data-drag="sol:${esc(id)}" data-act="ficha" data-id="${esc(id)}" data-sol="${esc(id)}">` +
    `<span class="sol-ic">${ico(icoSol(id))}</span><span class="sol-txt"><strong>${esc(s.nome)}</strong><small>${esc(rotuloSol(id))}${auto ? ' · em campanha' : ''}</small></span>` +
    (usos ? `<span class="usos" title="Campanhas que usam">${usos}</span>` : '') + '</button>';
}
/**
 * Laterais recolhíveis: cada grupo fechado vira uma nuvem de nomes (as setas continuam chegando nele);
 * aberto, mostra os cartões completos. O estado fica salvo por grupo.
 */
function trilhos(): { esq: string; dir: string } {
  const cfg = trilhosCfg();
  const esq: string[] = [], dir: string[] = [];
  // mídias usadas em campanhas aparecem mesmo sem estarem fixadas, para toda ligação ter sua seta
  const usadas = S.campanhas.flatMap((c) => c.channels.map((x) => x[0]));
  const auto = new Set(usadas.filter((id) => !S.fixas.includes(id)));
  [...S.fixas, ...auto].filter((id, i, a) => a.indexOf(id) === i).forEach((id) => {
    const s = sol(id);
    if (!s) return;
    if (cfg.esq.ids.includes(id)) esq.push(id);
    else if (cfg.dir.ids.includes(id)) dir.push(id);
    else (s.grupo === 'Portais e conteúdo' ? esq : dir).push(id);
  });
  const abertos = S.abertos ?? [];
  const seta = (aberto: boolean) => `<span class="tg-seta" aria-hidden="true">${aberto ? '▾' : '▸'}</span>`;
  const bloco = (chave: string, ids: string[]) => {
    const aberto = abertos.includes(chave);
    return aberto ? ids.map((id) => cartaoSol(id, auto.has(id))).join('') : `<div class="sol-nuvem">${ids.map((id) => cartaoSol(id, auto.has(id), true)).join('')}</div>`;
  };
  const agrupar = (lado: string, ids: string[]) => {
    const grupos = [...new Set(ids.map(grupoTrilho))];
    if (grupos.length < 2) return bloco('t:' + lado, ids);
    return grupos.map((g) => {
      const chave = 'g:' + g, doGrupo = ids.filter((id) => grupoTrilho(id) === g), aberto = abertos.includes(chave);
      return `<button class="trilho-sub" data-act="recolher" data-id="${esc(chave)}" aria-expanded="${aberto}">${seta(aberto)}<span>${esc(g)}</span><i>${doGrupo.length}</i></button>` + bloco(chave, doGrupo);
    }).join('');
  };
  const tr = (lado: string, titulo: string, ids: string[]) => {
    const unico = new Set(ids.map(grupoTrilho)).size < 2, aberto = abertos.includes('t:' + lado);
    const cab = unico
      ? `<button class="trilho-tit tg" data-act="recolher" data-id="t:${lado}" aria-expanded="${aberto}">${ico(lado === 'esq' ? 'jornal' : 'tela')}<span>${esc(titulo)}</span><i>${ids.length}</i>${seta(aberto)}</button>`
      : `<h2 class="trilho-tit">${ico(lado === 'esq' ? 'jornal' : 'tela')}${esc(titulo)}</h2>`;
    const add = lado === 'esq' && PORTAIS.length ? `<button class="fixar" data-act="portais">${ico('mais')} portais</button>` : `<button class="fixar" data-act="catalogo">${ico('mais')} solução</button>`;
    return `<aside class="trilho" data-trilho="${lado}" aria-label="${esc(titulo)}">${cab}${agrupar(lado, ids)}${add}</aside>`;
  };
  return { esq: tr('esq', cfg.esq.titulo, esq), dir: tr('dir', cfg.dir.titulo, dir) };
}

function recorte(j: Janela, item: { start: number; end: number; sIni?: number; sFim?: number }) {
  const ini = unIni(j, item), fim = unFim(j, item);
  const s = Math.max(ini, j.a), e = Math.min(fim, j.b);
  if (s > e) return null;
  return { col: `${s - j.a + 1} / ${e - j.a + 2}`, antes: ini < j.a, depois: fim > j.b };
}
function cartaoAnt(a: CampanhaAnterior, j: Janela): string {
  const r = recorte(j, a);
  if (!r) return '';
  return `<button class="ant" style="grid-column:${r.col};--img:url('${esc(urlAbs(a.image))}')" draggable="true" data-drag="ant:${esc(a.id)}" data-act="anterior" data-id="${esc(a.id)}" title="Arraste para ${ANO} para repetir">` +
    `<strong>${esc(a.title)}</strong><small>${esc(a.date)}</small></button>`;
}
function plumbobMini(c: Campanha): string {
  const p = prontidao(c);
  return `<span class="plumbob mini ${p >= 1 ? 'verde' : p >= 0.5 ? 'amarelo' : 'vermelho'}" title="${Math.round(p * 100)}% pronta"></span>`;
}
function cartaoNovo(c: Campanha, j: Janela): string {
  const r = recorte(j, c);
  if (!r) return '';
  const feitas = ETAPAS.map((e) => `<i class="${etapaFeita(c, e.id) ? 'ok' : ''}"></i>`).join('');
  const pubs = c.target.slice(0, 3).map((id) => `<span class="av" title="${esc(seg(id)?.title ?? '')}">${ico(icoPub(id))}</span>`).join('');
  return `<button class="novo-card" style="grid-column:${r.col}" draggable="true" data-drag="camp:${esc(c.id)}" data-act="palco" data-id="${esc(c.id)}" data-camp="${esc(c.id)}">` +
    plumbobMini(c) +
    `<span class="alca esq" data-alca="start" data-cid="${esc(c.id)}" title="Arraste para mudar o início"></span><span class="alca dir" data-alca="end" data-cid="${esc(c.id)}" title="Arraste para esticar a campanha"></span>` +
    (r.antes ? '<span class="corte" style="left:4px">←</span>' : '') + (r.depois ? '<span class="corte" style="right:4px">→</span>' : '') +
    `<span class="periodo">${esc(periodo(c))}${c.origem === 'repetida' ? ' · repete ' + ANO_ANT : ''}</span>` +
    `<span class="titulo">${c.goal ? ico(icoObj(c.goal)) : ''}${esc(c.title)}</span>` +
    `<span class="card-editar" role="button" tabindex="0" data-act="editar-camp" data-id="${esc(c.id)}" title="Editar nome e dados">${ico('nota')}</span>` +
    (c.sinais.length ? `<span class="sinais">${c.sinais.some((x) => x.startsWith('1p:')) ? `<span class="sinal-tag p1" title="${esc(c.sinais.filter((x) => x.startsWith('1p:')).map(sinalNome).join(', '))}">${ico('base')}1P</span>` : ''}${c.sinais.some((x) => x.startsWith('rmk:')) ? `<span class="sinal-tag rmk" title="${esc(c.sinais.filter((x) => x.startsWith('rmk:')).map(sinalNome).join(', '))}">${ico('repetir')}RMK</span>` : ''}</span>` : '') +
    (c.praca ? `<span class="praca-tag" title="${esc(pracaLonga(c))}">${ico(c.praca === 'nacional' ? 'globo' : 'pin')}${esc(pracaTexto(c))}</span>` : '') +
    (pubs ? `<span class="avatares">${pubs}</span>` : '') +
    `<span class="mini-sol">${c.channels.map((x) => sol(x[0]) ? `<span title="${esc(sol(x[0])!.nome)}">${ico(icoSol(x[0]))}</span>` : '').join('')}</span>` +
    `<span class="progresso" title="Etapas">${feitas}</span></button>`;
}

function linhaTempo(): string {
  const j = janela();
  const [va, vb] = j.meses;
  const meses: number[] = [];
  for (let m = va; m <= vb; m++) meses.push(m);
  const semanas: number[] = [];
  for (let w = j.a; w <= j.b; w++) semanas.push(w);
  const anteriores = D.campanhasAnteriores ?? [];
  const antes = anteriores.map((a) => cartaoAnt(a, j)).join('');
  const fora = anteriores.filter((a) => !recorte(j, a)).length;
  const temas = (D.temasAnunciados ?? []).map((t) => `<span class="chip">${esc(t.titulo)}</span>`).join('');
  const rotSem = (w: number) => { const d = diasDaSem(w, ANO); return `${d.ini}–${d.fim} ${MES[d.m].toLowerCase()}`; };
  const slots = j.porSemana
    ? semanas.map((w) => `<button class="slot" style="grid-column:${w - j.a + 1}" data-act="nova" data-mes="${diasDaSem(w, ANO).m}" data-sem="${w}" data-slot="${diasDaSem(w, ANO).m}" title="Nova campanha na semana de ${rotSem(w)}">${ico('mais')}</button>`).join('')
    : meses.map((m) => `<button class="slot" style="grid-column:${m - va + 1}" data-act="nova" data-mes="${m}" data-slot="${m}" title="Nova campanha em ${MES_F[m]}">${ico('mais')}</button>`).join('');
  const visiveis = S.campanhas.filter((c) => recorte(j, c)).sort((a, b) => semIni(a) - semIni(b));
  const cab = j.porSemana
    ? `<div class="grade meses"><span></span>${meses.map((m) => `<div class="mes" style="grid-column:${semDoMes(m) - j.a + 2} / span ${semDoMes(m + 1) - semDoMes(m)}">${MES_F[m].toUpperCase()}</div>`).join('')}</div>` +
      `<div class="grade semanas"><span></span>${semanas.map((w) => { const d = diasDaSem(w, ANO); return `<div class="sem-rot${d.ini === 1 ? ' inicio' : ''}" title="Semana de ${rotSem(w)}">${d.ini}–${d.fim}</div>`; }).join('')}</div>`
    : `<div class="grade meses"><span></span>${meses.map((m) => `<div class="mes">${MES[m].toUpperCase()}</div>`).join('')}</div>`;
  const vazio = `<div class="vazio-2027"><strong>${S.campanhas.length ? 'Nenhuma campanha neste período' : 'Vamos montar ' + ANO}</strong>` +
    `Clique em + no mês, arraste uma campanha de ${ANO_ANT} para cá ou comece por uma ideia pronta.` +
    `<div class="btns"><button class="btn primario" data-act="nova-rapida" data-mes="${va}">${ico('mais')} Nova campanha</button><button class="btn" data-act="sugestoes">${ico('brilho')} Ideias prontas</button></div></div>`;
  return `<section class="linha-tempo${j.porSemana ? ' por-semana' : ''}" style="--cols:${j.cols}">
    ${cab}
    <div class="grade"><div class="ano-rot">${ANO_ANT}</div><div class="lane">${antes || `<span class="sem">Sem campanhas mapeadas neste período${fora ? ` (${fora} em outros meses)` : ''}.</span>`}</div></div>
    <div class="pesquisa"><span>${ico('calendario')} Pesquisa pública · ${anteriores.length} campanhas</span>${temas}</div>
    <div class="grade"><div class="ano-rot novo">${ANO}</div><div class="lane">${slots}${visiveis.map((c) => cartaoNovo(c, j)).join('')}</div></div>
    ${visiveis.length ? '' : `<div class="grade" style="margin-top:10px"><span></span><div class="lane">${vazio}</div></div>`}
  </section>`;
}

function base(): string {
  const cont: Record<string, number> = {};
  S.campanhas.forEach((c) => c.target.forEach((id) => { cont[id] = (cont[id] ?? 0) + 1; }));
  const pubs = (D.publicos ?? []).slice().sort((a, b) => a.title.localeCompare(b.title, 'pt-BR'));
  const top = pubs.filter((p) => cont[p.id]).sort((a, b) => cont[b.id] - cont[a.id]).slice(0, 2);
  const objCont: Record<string, number> = {};
  S.campanhas.forEach((c) => { if (c.goal) objCont[c.goal] = (objCont[c.goal] ?? 0) + 1; });
  const objs = D.objetivosNegocio ?? OBJETIVOS.map((o) => ({ id: o, titulo: o, objetivo: o, nota: '' }));
  return `<section class="base">
    <article class="caixa"><h2>${ico('pessoas')} Público principal da maioria das campanhas<button class="btn pequeno add" data-act="novo-publico">${ico('mais')} público</button></h2>
      ${top.length ? `<p class="destaque-pub">Hoje o quadro fala mais com <b>${top.map((p) => esc(p.title)).join('</b> e <b>')}</b>.</p>` : '<p>Arraste um público até uma campanha.</p>'}
      <ul class="lista-pub">${pubs.map((p) => `<li draggable="true" data-drag="pub:${esc(p.id)}"><button class="lp-abrir" data-act="publico" data-id="${esc(p.id)}"><span class="lp-ic">${ico(icoPub(p.id))}</span><span class="lp-nome">${esc(p.title)}</span><span class="lp-grupo">${esc(p.group)}</span></button><span class="n${cont[p.id] ? '' : ' zero'}" title="Campanhas com este público">${cont[p.id] ?? 0}</span><button class="lp-tirar" data-act="tirar-publico" data-id="${esc(p.id)}" aria-label="Tirar ${esc(p.title)} da base">${ico('x')}</button></li>`).join('')}</ul>
      <div class="p1-linha"><span class="p1-tit">${ico('base')} Dados próprios e remarketing</span>
        ${DADOS_PROPRIOS.map((d) => { const n = S.campanhas.filter((c) => c.sinais.includes('1p:' + d.id)).length; return `<span class="chip p1" draggable="true" data-drag="1p:${esc(d.id)}" title="${esc(d.descricao)}">${ico('base')}<span>${esc(d.titulo)}</span><span class="n">${n}</span></span>`; }).join('')}
        <span class="chip rmk" title="Campanhas que reimpactam quem viu campanhas anteriores">${ico('repetir')}<span>Com remarketing</span><span class="n">${S.campanhas.filter((c) => c.sinais.some((x) => x.startsWith('rmk:'))).length}</span></span></div>
      <textarea data-nota="publico" placeholder="Anotações do grupo sobre o público…">${esc(S.notas.publico)}</textarea></article>
    <article class="caixa"><h2>${ico('alvo')} Objetivos de negócio<button class="btn pequeno add" data-act="novo-objetivo">${ico('mais')} objetivo</button></h2><p>Em vermelho, objetivos ainda sem campanha.</p>
      <div class="lista-obj">${objs.map((o) => { const n = objCont[o.objetivo] ?? 0; return `<div draggable="true" data-drag="obj:${esc(o.objetivo)}"><span class="oi">${ico(icoObj(o.objetivo))}</span><strong>${esc(o.titulo)}</strong><small>${esc(o.objetivo)}${o.nota ? ' · ' + esc(o.nota) : ''}</small><span class="n${n ? '' : ' zero'}">${n}</span><button class="lp-tirar" data-act="tirar-objetivo" data-id="${esc(o.id)}" aria-label="Tirar ${esc(o.titulo)} da base">${ico('x')}</button></div>`; }).join('')}</div>
      <textarea data-nota="objetivos" placeholder="Anotações do grupo sobre os objetivos…">${esc(S.notas.objetivos)}</textarea></article>
    <div class="base-json">${ico('base')}<span><b>Base de públicos e objetivos</b> ${baseEditada() ? 'editada nesta reunião (JSON neste navegador)' : 'do arquivo do cliente'}</span>
      <button class="btn pequeno" data-act="base-exportar">Exportar base.json</button><label class="btn pequeno">Importar base.json<input type="file" accept="application/json,.json" data-importar-base hidden></label>
      ${baseEditada() ? '<button class="btn pequeno" data-act="base-restaurar">Restaurar original</button>' : ''}</div></section>`;
}

export function capa(): string {
  const nums = (C.numeros ?? []).map((n) => `<div><b>${esc(n.valor)}</b><span>${esc(n.rotulo)}</span></div>`).join('');
  return `<div class="capa" id="capa" role="dialog" aria-label="Capa"><div class="capa-conteudo">
    <div class="capa-logos"><div class="cc"><img src="${BASE}marca/logo-centralcomm.png" alt="">centralcomm</div><span class="x">×</span><div class="cliente-bloco">${logoCliente()}</div></div>
    <h1>Media Brainstorm<span>${esc(C.nome)} ${ANO}</span></h1>
    <p>${esc(C.descricao ?? '')}. Olhamos o que foi feito em ${ANO_ANT}, os públicos e os objetivos de negócio, e montamos juntos as campanhas e as soluções de mídia de ${ANO}.</p>
    ${nums ? `<div class="numeros">${nums}</div>` : ''}
    <button class="btn primario" data-act="fechar-capa" autofocus>Começar o brainstorm ${ico('seta')}</button>
    <div class="atalhos"><kbd>N</kbd> nova campanha · <kbd>P</kbd> planos · <kbd>F</kbd> tela cheia · <kbd>1</kbd>–<kbd>4</kbd> trimestre · <kbd>0</kbd> ano · <kbd>Esc</kbd> volta</div></div></div>`;
}

let primeira = true;
export function render(): void {
  const app = $('#app');
  if (!app) return;
  const t = trilhos();
  app.innerHTML = topo() +
    `<main class="mesa" id="mesa">${t.esq}${linhaTempo()}${t.dir}<svg class="setas" id="setas" aria-hidden="true"><defs><marker id="ponta" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L8 4L0 8z"/></marker></defs></svg></main>` +
    base() + '<div id="camada-palco"></div><div id="camada-gaveta"></div><div id="camada-modal"></div><div class="resumo-print" id="resumo"></div>' +
    (ui.capa ? capa() : '');
  requestAnimationFrame(setas);
  if (primeira && !ui.capa) { entrar($$('.ant, .novo-card, .sol')); primeira = false; }
  if (ui.palco) renderConstrucao();
  else if (ui.planos) renderPlanos();
  if (ui.gaveta) renderGaveta();
}
export function sairCapa(): void {
  ui.capa = false;
  $('#capa')?.classList.add('saindo');
  window.setTimeout(() => { $('#capa')?.remove(); if (primeira) { entrar($$('.ant, .novo-card, .sol, .caixa')); primeira = false; } }, 280);
}

export function setas(): void {
  const svg = $<SVGSVGElement>('#setas'), mesa = $('#mesa');
  if (!svg || !mesa) return;
  $$('path.liga', svg).forEach((p) => p.remove());
  const box = mesa.getBoundingClientRect();
  let html = '';
  $$<HTMLElement>('[data-camp]', mesa).forEach((el) => {
    const c = camp(el.dataset.camp);
    if (!c) return;
    const r = el.getBoundingClientRect();
    c.channels.forEach(([id]) => {
      const alvo = $(`[data-sol="${CSS.escape(id)}"]`, mesa);
      if (!alvo) return;
      const t = alvo.getBoundingClientRect();
      const esquerda = t.right < r.left;
      const x1 = (esquerda ? r.left : r.right) - box.left, y1 = r.top + r.height / 2 - box.top;
      const x2 = (esquerda ? t.right : t.left) - box.left, y2 = t.top + t.height / 2 - box.top;
      const dx = Math.max(40, Math.abs(x2 - x1) * 0.45) * (esquerda ? -1 : 1);
      html += `<path class="liga${ui.hover === c.id ? ' ativa' : ''}" marker-end="url(#ponta)" d="M${x1} ${y1} C${x1 + dx} ${y1} ${x2 - dx} ${y2} ${x2} ${y2}"/>`;
    });
  });
  svg.insertAdjacentHTML('beforeend', html);
}

export function destacar(id: string | null): void {
  ui.hover = id;
  const h = camp(id);
  $$<HTMLElement>('[data-camp]').forEach((x) => x.classList.toggle('ativa', x.dataset.camp === id));
  $$<HTMLElement>('[data-sol]').forEach((x) => {
    const usa = !!h?.channels.some((y) => y[0] === x.dataset.sol);
    x.classList.toggle('ativa', usa);
    x.classList.toggle('apagada', !!h && !usa);
  });
  setas();
}
