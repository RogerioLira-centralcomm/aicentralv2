import { BENCH, estimar, faixaNum, faixaPct, faixaPctAlcance, faixaReais, faixaVezes, numero, pracaEst, type LinhaEstimativa } from './estimativa';
// Modo construção (inspirado no "build mode" do The Sims):
// a campanha é um núcleo no centro; públicos e mídias entram em órbita; métricas viram medalhas;
// o catálogo fica embaixo, uma categoria por vez; o plumbob e as barras mostram o quanto ela está pronta.
import { animate } from 'motion';
import { confete, contar, encher, entrar, mola, pulsar, sacudir, voar } from './anima';
import { ANO_ANT, C, D, DADOS_PROPRIOS, MINIMO_PORTAIS, NOME_FAMILIA, ehRedeCtv, focoPortal, minimoDe, planoExterno, PORTAIS, ETAPAS, OBJETIVOS, SOL, ant, fonteLink, formatosDe, porQue, respostasRapidas, seg, sol, trilhosCfg } from './dados';
import { AREAS, REGIOES, UFS, fontesRemarketing, sinalNome, etapaFeita, pendencias, pracaLonga, pracaTexto, alocacao, aplicarPeca, camp, duplicar, excluir, metricasSugeridas, necessidades, ordenadas, partes, periodo, prontidao, removerPeca, salvar, sugerir, definirMeses, temPeca, ajustarMidia, sincronizarVerba, verbaDaMidia, portaisAbaixo, sugestaoVerba, verbaPorFamilia } from './estado';
import type { TipoPeca } from './estado';
import { abrirEditor } from './editor';
import { abrirGaveta, fecharGaveta } from './gaveta';
import { abrirPortais } from './portais';
import { ico, icoMet, icoObj, icoPub, icoSol, icoTok } from './icones';
import { render } from './quadro';
import type { Campanha } from './tipos';
import { type Aba, avisar, confirmar, ui } from './ui';
import { $, $$, MES_F, brlCurto, clamp, esc, reduzMovimento, toggle, urlAbs } from './util';

interface DefAba { id: Aba; rotulo: string; icone: string; etapa: string; unica: boolean }
const ABAS: DefAba[] = [
  { id: 'obj', rotulo: 'Objetivo', icone: 'alvo', etapa: 'objetivo', unica: true },
  { id: 'pub', rotulo: 'Público', icone: 'pessoas', etapa: 'publico', unica: false },
  { id: 'praca', rotulo: 'Praça', icone: 'pin', etapa: 'praca', unica: false },
  { id: 'sol', rotulo: 'Mídia', icone: 'tela', etapa: 'solucoes', unica: false },
  { id: 'fmt', rotulo: 'Formatos', icone: 'play', etapa: 'formatos', unica: false },
  { id: 'met', rotulo: 'Métricas', icone: 'grafico', etapa: 'medir', unica: false },
  { id: 'cen', rotulo: 'Verba', icone: 'moedas', etapa: 'verba', unica: true },
  { id: 'ant', rotulo: `Inspiração ${ANO_ANT}`, icone: 'calendario', etapa: 'momento', unica: false }
];
const abaDe = (t: TipoPeca): Aba => (t === 'fmt' ? 'fmt' : t === 'sol' ? 'sol' : t === 'camp' ? 'obj' : t === 'uf' || t === 'area' ? 'praca' : (t as Aba));

// ───────── abrir / fechar ─────────
export function abrirConstrucao(id: string): void {
  const c = camp(id);
  if (!c) return;
  ui.palco = id;
  ui.planos = false;
  ui.pergunta = 0;
  ui.anotar = false;
  ui.aba = proximaAba(c) ?? 'obj';
  ui.prontoAntes = prontidao(c);
  fecharGaveta();
  renderConstrucao();
  const raiz = $('.construcao');
  if (raiz && !reduzMovimento()) animate(raiz, { opacity: [0, 1], scale: [0.98, 1] }, { duration: 0.25 });
  entrar($$('.tile'), 0.02);
}
export function fecharConstrucao(): void {
  const raiz = $('.construcao');
  const fim = () => { ui.palco = null; const cam = $('#camada-palco'); if (cam) cam.innerHTML = ''; render(); };
  if (raiz && !reduzMovimento()) animate(raiz, { opacity: [1, 0], scale: [1, 0.98] }, { duration: 0.18 }).then(fim);
  else fim();
}
function proximaAba(c: Campanha): Aba | undefined {
  return ABAS.find((a) => a.id !== 'ant' && !abaFeita(c, a.id))?.id;
}
function abaFeita(c: Campanha, a: Aba): boolean {
  switch (a) {
    case 'obj': return !!c.goal;
    case 'pub': return c.target.length > 0;
    case 'praca': return !!(c.praca || c.ufs.length);
    case 'sol': return c.channels.length > 0;
    case 'fmt': return etapaFeita(c, 'formatos');
    case 'met': return c.metricas.length > 0;
    case 'cen': return c.verbaDefinida;
    case 'ant': return c.history.length > 0;
  }
}

// ───────── palco: fluxo da campanha (Quem → Campanha → Onde → Como medir) ─────────
const tirar = (tok: string, rot: string) => `<button class="tirar" data-act="remover" data-peca="${esc(tok)}" aria-label="Tirar ${esc(rot)}">${ico('x')}</button>`;
const mais = (aba: Aba, rot: string) => `<button class="fl-add" data-act="aba" data-aba="${aba}">${ico('mais')}${esc(rot)}</button>`;

function palco(c: Campanha): string {
  const p = prontidao(c);
  const cor = p >= 1 ? 'verde' : p >= 0.5 ? 'amarelo' : 'vermelho';
  const valor: Record<string, number> = {};
  alocacao(c).forEach((a) => { valor[a.id] = a.valor; });
  const est = estimar(c);
  const estDe = (id: string) => est?.linhas.find((l) => l.id === id);

  // 1 · Quem: públicos, dados próprios / remarketing e praça
  const pubs = c.target.map((id) => {
    const nome = seg(id)?.title ?? id;
    return `<div class="fl-item pub" data-tok="pub:${esc(id)}" data-liga="quem"><span class="fl-av">${ico(icoPub(id))}</span><span class="fl-txt"><b>${esc(nome)}</b><small>${esc(seg(id)?.group ?? '')}</small></span>${tirar('pub:' + id, nome)}</div>`;
  }).join('');
  const sinais = c.sinais.map((tok) => {
    const [t] = partes(tok);
    return `<div class="fl-item pub ${t === '1p' ? 'p1' : 'rmk'}" data-tok="${esc(tok)}" data-liga="quem"><span class="fl-av">${ico(icoTok(tok))}</span><span class="fl-txt"><b>${esc(sinalNome(tok).replace(/^Remarketing · /, ''))}</b><small>${t === '1p' ? 'dados próprios' : 'remarketing'}</small></span>${tirar(tok, sinalNome(tok))}</div>`;
  }).join('');
  const pe = BENCH ? pracaEst(c) : null;
  const popTxt = pe ? `${numero(pe.pop)} pessoas${pe.fator !== 1 ? ` · custo ×${pe.fator.toLocaleString('pt-BR', { maximumFractionDigits: 2 })}` : ''}` : '';
  const praca = c.praca
    ? `<div class="fl-praca" data-tok="praca:${c.praca}" data-liga="praca" title="${esc(pracaLonga(c))}">${ico(c.praca === 'local' ? (c.area === 'interior' ? 'trator' : 'pin') : 'globo')}<span class="fp-txt"><b>${esc(pracaTexto(c))}</b>${pe ? `<small>${esc(pe.definida ? popTxt : 'escolha os estados para calcular a população')}</small>` : ''}</span>${tirar('praca:' + c.praca, 'praça')}</div>`
    : `<button class="fl-praca vazio" data-act="aba" data-aba="praca" data-liga="praca">${ico('pin')}<span class="fp-txt"><b>Onde a campanha roda?</b><small>sem praça, a estimativa usa o Brasil inteiro</small></span></button>`;

  // 2 · Campanha: objetivo, período e verba
  const nucleo = `<div class="nucleo${c.goal ? '' : ' sem'}" data-alvo="nucleo" ${c.goal ? `data-tok="obj:${esc(c.goal)}"` : ''}>
      <span class="n-status ${cor}" title="${Math.round(p * 100)}% pronta para o plano"><span class="plumbob mini ${cor}"></span>${p >= 1 ? 'Pronta' : Math.round(p * 100) + '%'}</span>
      ${c.goal ? `<span class="n-ic">${ico(icoObj(c.goal))}</span><strong>${esc(c.goal)}</strong>${tirar('obj:' + c.goal, c.goal)}` :
        `<button class="n-ic vazio" data-act="aba" data-aba="obj">${ico('alvo')}</button><strong>Qual o objetivo?</strong>`}
      <span class="n-per">${esc(periodo(c))}</span>
      ${c.verbaDefinida ? `<span class="n-verba" data-tok="cen:${esc(c.budget.preset)}">${ico('moedas')}<b data-verba>${brlCurto(c.budget.amount)}</b>${tirar('cen:' + c.budget.preset, 'verba')}</span>` : `<button class="n-verba vazio" data-act="aba" data-aba="cen">${ico('moedas')} verba?</button>`}
    </div>`;

  // 3 · Onde: mídias (a primeira é a prioridade) com formatos e verba
  const sols = c.channels.map(([id], i) => {
    const s = sol(id);
    const fm = c.formatos[id] ?? [];
    const ext = planoExterno(id);
    return `<div class="fl-item sol${i === 0 ? ' prio' : ''}${s?.aValidar ? ' a-cotar' : ''}${ext ? ' externo' : ''}" data-tok="sol:${esc(id)}" data-liga="onde" title="${esc(porQue(id))}">` +
      `<span class="fl-bloco">${ico(icoSol(id))}${i === 0 ? '<i class="coroa">★</i>' : ''}</span>` +
      `<span class="fl-txt"><b>${esc(s?.nome ?? id)}</b>${ext ? `<small class="via ext">planejado na ${esc(ext)}</small>` : s?.grupo === 'Portais e conteúdo' ? `<small class="via">${esc(focoPortal(id))}</small>` : ''}` +
      `<span class="fl-fmts">${ext ? `<i class="ext">plataforma própria</i>` : fm.length ? fm.map((f) => `<i>${esc(f)}</i>`).join('') : '<button class="fmts falta" data-act="aba" data-aba="fmt">escolher formato</button>'}</span>${linhaEst(estDe(id))}</span>` +
      (ext ? '<span class="v ext" title="Fora da verba e da estimativa deste quadro">à parte</span>' : c.verbaDefinida && valor[id] ? `<span class="v">${brlCurto(valor[id])}</span>` : minimoDe(id) != null ? `<span class="v min" title="Investimento mínimo">mín. ${brlCurto(minimoDe(id)!)}</span>` : '') + tirar('sol:' + id, s?.nome ?? id) + '</div>';
  }).join('');

  // 4 · Como medir: KPI e métricas
  const mets = c.metricas.map((m, i) => `<div class="fl-item met${i === 0 ? ' kpi' : ''}" data-tok="met:${esc(m)}" data-liga="medir"><span class="fl-med">${ico(icoMet(m))}</span><span class="fl-txt"><b>${esc(m)}</b>${i === 0 ? '<small>KPI principal</small>' : ''}</span>${tirar('met:' + m, m)}</div>`).join('');

  const col = (cls: string, n: string, titulo: string, corpo: string) => `<section class="fl-col ${cls}"><h3><span>${n}</span>${titulo}</h3><div class="fl-corpo">${corpo}</div></section>`;
  const densa = c.channels.length > 4 || c.target.length + c.sinais.length > 4 || c.metricas.length > 4;
  return `<div class="lote fluxo cruz${densa ? ' densa' : ''}${c.channels.length > 4 ? ' muitas' : ''}" data-lote="${esc(c.id)}">
    <svg class="fl-ligas" aria-hidden="true"></svg>
    ${col('col-quem', '1', 'Quem', pubs + sinais + mais('pub', 'público'))}
    ${col('col-praca', '2', 'Onde roda', praca)}
    <section class="fl-col col-camp"><div class="fl-corpo">${nucleo}</div></section>
    ${col('col-onde', '3', 'Mídias', sols + mais('sol', 'mídia'))}
    ${col('col-medir', '4', 'Como medir', mets + mais('met', c.channels.length ? 'métrica' : 'métrica (escolha mídias antes)'))}
  </div>`;
}

// ───────── estimativa por benchmarks ─────────
function linhaEst(l: LinhaEstimativa | undefined): string {
  if (!l) return '';
  if (l.aCotar) return '<span class="fl-est cotar">sem benchmark · cotar com o veículo</span>';
  const custo = l.modelo === 'cpc' ? `CPC ${faixaReais(l.custo!)}` : `CPM ${faixaReais(l.custo!)}`;
  return `<span class="fl-est">${custo} · CTR ${faixaPct(l.ctr!)} · <b>${faixaNum(l.impressoes!)}</b> imp.</span>`;
}
const DICA_SEM_BENCH: Record<string, string> = {
  ctv: 'CTV não tem preço único: troque por uma rede (Globoplay, Netflix, Prime Video, Disney+, Max, Paramount+, Samsung TV Plus).',
};
function painelEst(c: Campanha): string {
  if (!BENCH) return '';
  const e = estimar(c);
  const pe = pracaEst(c);
  const lin = (rot: string, val: string, dica = '') => `<div class="est-l"${dica ? ` title="${esc(dica)}"` : ''}><span>${rot}</span><b>${val}</b></div>`;
  const blocoPraca = `<div class="est-praca${pe.definida ? '' : ' sem'}">${ico(pe.definida ? 'pin' : 'globo')}<span><b>${esc(pe.definida ? pe.txt : 'Praça não definida')}</b>` +
    `<small>${pe.definida ? `${numero(pe.pop)} pessoas (IBGE 2022)${pe.fator !== 1 ? ` · custo de mídia ×${pe.fator.toLocaleString('pt-BR', { maximumFractionDigits: 2 })}` : ''}` : `usando Brasil, ${numero(pe.pop)} pessoas. Marque os estados na aba Praça.`}</small></span></div>`;
  const cab = `<h3>${ico('grafico')} Estimativa <small>atualiza sozinha</small></h3>${blocoPraca}`;
  if (!e) {
    const falta = !c.channels.length ? 'mídias' : 'a verba';
    return `<aside class="painel-est">${cab}<p class="est-vazio">Escolha ${falta} para ver impressões, alcance, cliques, CPM e CTR.</p></aside>`;
  }
  const semBench = e.aCotar.map((id) => `<li><b>${esc(sol(id)?.nome ?? id)}</b>${DICA_SEM_BENCH[id] ? ' · ' + esc(DICA_SEM_BENCH[id]) : ' · cotar com o veículo'}</li>`).join('');
  if (!e.verbaEstimada) {
    return `<aside class="painel-est">${cab}<p class="est-vazio">Nenhuma mídia desta campanha tem benchmark.</p><ul class="est-cotar">${semBench}</ul></aside>`;
  }
  const porMidia = e.linhas.filter((l) => !l.aCotar).map((l) => `<tr><td>${esc(sol(l.id)?.nome ?? l.id)}<small>${brlCurto(l.valor)}</small></td><td>${faixaNum(l.impressoes!)}</td><td>${l.modelo === 'cpc' ? 'CPC ' : ''}${faixaReais(l.custo!)}</td></tr>`).join('');
  const ext = c.channels.map(([id]) => id).filter((id) => planoExterno(id));
  const notaExt = ext.length ? `<p class="est-pe">${ext.map((id) => `<b>${esc(sol(id)?.nome ?? id)}</b>`).join(', ')}: planejado na ${esc(planoExterno(ext[0])!)}, fora desta conta.</p>` : '';
  const sat = e.saturado ? '<p class="est-aviso">Verba alta para o tamanho da praça: o alcance chega perto do teto e a frequência sobe. Vale ampliar a praça ou reduzir a verba.</p>' : '';
  return `<aside class="painel-est">${cab}
    <div class="est-destaque"><div><b>${faixaNum(e.alcance)}</b><span>pessoas alcançadas</span><small>${faixaPctAlcance(e.alcancePct)} de quem a mídia alcança na praça</small></div></div>
    ${lin('Impressões', faixaNum(e.impressoes))}
    ${lin('Duração', `${e.semanas} semana${e.semanas > 1 ? 's' : ''} · ${brlCurto(e.verbaSemana)}/sem.`, 'Verba com benchmark dividida pelas semanas no ar')}
    ${lin('Frequência', faixaVezes(e.frequencia) + 'x', `No período todo. Por semana: ${faixaVezes(e.freqSemana)}x`)}
    ${lin('Cliques', faixaNum(e.cliques))}
    ${lin('CPM médio', faixaReais(e.cpm))}
    ${lin('CTR médio', faixaPct(e.ctr))}
    ${e.resultado[1] >= 1 ? lin(e.resultadoNome[0].toUpperCase() + e.resultadoNome.slice(1), faixaNum(e.resultado)) + lin('Custo por resultado', faixaReais(e.custoResultado)) : ''}
    <table class="est-tab"><thead><tr><th>Mídia</th><th>Impr.</th><th>CPM</th></tr></thead><tbody>${porMidia}</tbody></table>
    ${semBench ? `<p class="est-aviso">Fora da conta (${brlCurto(e.verba - e.verbaEstimada)}):</p><ul class="est-cotar">${semBench}</ul>` : ''}${sat}${notaExt}
    <p class="est-pe">Faixa provável com benchmarks de mercado (${esc(BENCH.geradoEm)}). Não considera dados próprios nem remarketing.</p></aside>`;
}

/** Desenha as ligações: públicos (em cima) e praça (à esquerda) chegam à campanha; dela saem as mídias (à direita) e as métricas (embaixo). */
/**
 * Mesa com zoom: quando a campanha tem muitas peças, a mesa inteira diminui para caber sem rolagem
 * (até 55%). Usa CSS zoom, que mantém o layout e os cliques corretos.
 */
export function ajustarZoom(): void {
  const lote = $<HTMLElement>('.lote.fluxo');
  const palco = $<HTMLElement>('.cons-palco');
  if (!lote || !palco) return;
  lote.style.zoom = '1';
  const cs = getComputedStyle(palco);
  const w = palco.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  const h = palco.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
  const z = Math.max(0.55, Math.min(1, w / lote.scrollWidth, h / lote.scrollHeight));
  lote.style.zoom = String(Math.floor(z * 100) / 100);
  palco.dataset.zoom = z < 1 ? Math.round(z * 100) + '%' : '';
}
export function ligarFluxo(): void {
  ajustarZoom();
  const lote = $<HTMLElement>('.lote.fluxo');
  const svg = $<SVGSVGElement>('.fl-ligas');
  const nuc = $('.nucleo');
  if (!lote || !svg || !nuc) return;
  const z = parseFloat(lote.style.zoom || '1') || 1;
  const b = lote.getBoundingClientRect();
  const r = (el: Element) => el.getBoundingClientRect();
  const P = (x: number, y: number) => `${(x - b.left) / z} ${(y - b.top) / z}`;
  const horiz = (x1: number, y1: number, x2: number, y2: number, cls: string) => {
    const dx = Math.max(30, Math.abs(x2 - x1) * 0.5) * Math.sign(x2 - x1 || 1);
    return `<path class="liga-fl ${cls}" d="M${P(x1, y1)} C${P(x1 + dx, y1)} ${P(x2 - dx, y2)} ${P(x2, y2)}"/>`;
  };
  const vert = (x1: number, y1: number, x2: number, y2: number, cls: string) => {
    const dy = Math.max(24, Math.abs(y2 - y1) * 0.5) * Math.sign(y2 - y1 || 1);
    return `<path class="liga-fl ${cls}" d="M${P(x1, y1)} C${P(x1, y1 + dy)} ${P(x2, y2 - dy)} ${P(x2, y2)}"/>`;
  };
  const n = r(nuc);
  const cx = n.left + n.width / 2, cy = n.top + n.height / 2;
  let html = '';
  $$('[data-liga="quem"]', lote).forEach((el) => { const a = r(el); html += vert(a.left + a.width / 2, a.bottom, cx, n.top, 'quem'); });
  $$('[data-liga="praca"]', lote).forEach((el) => { const a = r(el); html += horiz(a.right, a.top + a.height / 2, n.left, cy, 'praca'); });
  $$('[data-liga="onde"]', lote).forEach((el, i) => { const a = r(el); html += horiz(n.right, cy, a.left, a.top + a.height / 2, 'onde' + (i === 0 ? ' prio' : '')); });
  $$('[data-liga="medir"]', lote).forEach((el) => { const a = r(el); html += vert(cx, n.bottom, a.left + a.width / 2, a.top, 'medir'); });
  svg.setAttribute('width', String(b.width / z));
  svg.setAttribute('height', String(b.height / z));
  svg.innerHTML = html;
}

// ───────── painel de necessidades ─────────
function painel(c: Campanha): string {
  const p = prontidao(c);
  const falta = pendencias(c);
  const barras = necessidades(c).map((b) => `<div class="nec" data-nec="${b.id}" title="${esc(b.dica)}"><span class="nec-ic">${ico(b.icone)}</span><span class="nec-rot">${esc(b.rotulo)}</span>` +
    `<span class="nec-barra"><i data-val="${b.valor}" class="${b.valor >= 70 ? 'alto' : b.valor >= 35 ? 'medio' : 'baixo'}" style="width:${b.valor}%"></i></span></div>`).join('');
  const hist = c.history.map((id) => ant(id) ? `<span class="hist" data-tok="ant:${esc(id)}">${ico('calendario')}${esc(ant(id)!.title)}${tirar('ant:' + id, ant(id)!.title)}</span>` : '').join('');
  return `<aside class="necessidades" aria-label="Como está a campanha">
    <div class="pronto"><span class="pct" data-pct>${Math.round(p * 100)}%</span><span>${p >= 1 ? 'Pronta para o plano' : 'pronta'}</span></div>
    ${falta.length ? `<div class="falta"><h3>Falta para o plano</h3>${falta.map((f) => `<button class="falta-item" data-act="aba" data-aba="${f.aba}"><i></i><span><b>${esc(f.rotulo)}</b>${f.detalhe ? `<small>${esc(f.detalhe)}</small>` : ''}</span>${ico('seta')}</button>`).join('')}</div>` : `<div class="falta ok">${ico('estrela')} Tudo certo para entrar num plano</div>`}
    <h3>Equilíbrio</h3>
    ${barras}
    ${hist ? `<h3>Inspirada em</h3><div class="hists">${hist}</div>` : ''}
    ${c.proof ? `<details class="prova-d"><summary>Por que faz sentido</summary><p>${esc(c.proof)} ${fonteLink(c.source)}</p></details>` : ''}
  </aside>`;
}

// ───────── catálogo (barra de baixo) ─────────
interface PerguntaAba { texto: string; etapa: string; sol?: string; para: 'cliente' | 'agencia'; r?: string[] }
function perguntasDaAba(c: Campanha): PerguntaAba[] {
  const a = ABAS.find((x) => x.id === ui.aba) ?? ABAS[0];
  const et = ETAPAS.find((e) => e.id === a.etapa);
  const lista: PerguntaAba[] = (et?.perguntas ?? []).map((p): PerguntaAba => ({ texto: p.t, etapa: a.etapa, para: p.para, r: p.r }))
    .concat((D.perguntasExtras?.[a.etapa] ?? []).map((t) => ({ texto: t, etapa: a.etapa, para: 'cliente' as const })));
  if (a.id === 'sol') {
    ETAPAS.find((e) => e.id === 'mensagem')?.perguntas.forEach((p) => lista.push({ texto: p.t, etapa: 'mensagem', para: p.para, r: p.r }));
    (D.perguntasExtras?.mensagem ?? []).forEach((t) => lista.push({ texto: t, etapa: 'mensagem', para: 'cliente' }));
    c.channels.forEach(([id]) => (sol(id)?.perguntasParaCliente ?? []).forEach((t) => lista.push({ texto: t, etapa: 'solucoes', sol: sol(id)!.nome, para: 'cliente' })));
  }
  return lista;
}
function balao(c: Campanha): string {
  const ps = perguntasDaAba(c);
  const i = clamp(ui.pergunta, 0, Math.max(0, ps.length - 1));
  const p = ps[i];
  if (!p) return '';
  const resp = c.respostas.find((r) => r.pergunta === p.texto)?.resposta ?? '';
  const marcadas = resp.split('; ').filter(Boolean);
  const rapidas = respostasRapidas(p.etapa, !!p.sol, p.r);
  const feitas = ps.map((q) => c.respostas.some((r) => r.pergunta === q.texto && r.resposta.trim()));
  return `<div class="facilitador"><span class="avatar">${ico('balao')}</span>
    <div class="fala${resp ? ' respondida' : ''}"><span class="quem"><i class="para ${p.para}">${p.para === 'agencia' ? 'Centralcomm propõe · o cliente confirma' : 'Pergunta ao cliente'}</i>${p.sol ? ' · ' + esc(p.sol) : ''}${resp ? ' · respondida ✓' : ''}</span><p>${esc(p.texto)}</p>
      <div class="rapidas">${rapidas.map((r) => `<button class="rapida${marcadas.includes(r) ? ' on' : ''}" data-act="rapida" data-r="${esc(r)}">${esc(r)}</button>`).join('')}
        <input class="resp-linha" data-resposta-q="${i}" value="${esc(resp)}" placeholder="ou anote a resposta em poucas palavras…" aria-label="Resposta"></div></div>
    <div class="fala-acoes">
      <button class="ib" data-act="pergunta" data-i="${i - 1}" ${i ? '' : 'disabled'} aria-label="Pergunta anterior">‹</button>
      <span class="pontos">${feitas.map((f, k) => `<i class="${f ? 'ok' : ''}${k === i ? ' atual' : ''}"></i>`).join('')}</span>
      <button class="ib" data-act="pergunta" data-i="${i + 1}" ${i < ps.length - 1 ? '' : 'disabled'} aria-label="Próxima pergunta">›</button>
    </div></div>`;
}
function tile(tok: string, rot: string, sub: string, extra: { sug?: boolean; cotar?: boolean; img?: string; titulo?: string } = {}): string {
  const usado = ui.palco ? temPeca(camp(ui.palco)!, tok) : false;
  const [t] = partes(tok);
  return `<button class="tile t-${t}${usado ? ' usado' : ''}${extra.sug ? ' sug' : ''}${extra.cotar ? ' cotar' : ''}" data-tile="${esc(tok)}" title="${esc(extra.titulo ?? '')}"${extra.img ? ` style="--img:url('${esc(urlAbs(extra.img))}')"` : ''}>` +
    `<span class="t-ic">${ico(icoTok(tok))}</span><span class="t-rot">${esc(rot)}</span>${sub ? `<span class="t-sub">${esc(sub)}</span>` : ''}` +
    (usado ? '<span class="selo ok">✓</span>' : extra.sug ? '<span class="selo sug">✦</span>' : '') + '</button>';
}
function tiles(c: Campanha): string {
  switch (ui.aba) {
    case 'obj': {
      const neg = D.objetivosNegocio ?? [];
      return OBJETIVOS.map((o) => tile('obj:' + o, o, neg.filter((n) => n.objetivo === o).map((n) => n.titulo).join(' · '))).join('') +
        `<button class="tile t-novo" data-act="novo-objetivo"><span class="t-ic">${ico('mais')}</span><span class="t-rot">Novo objetivo</span><span class="t-sub">do cliente</span></button>`;
    }
    case 'pub': {
      const pubs = (D.publicos ?? []).slice().sort((a, b) => a.title.localeCompare(b.title, 'pt-BR')).map((p) => tile('pub:' + p.id, p.title, p.group, { titulo: p.signal })).join('');
      const p1 = DADOS_PROPRIOS.map((d) => tile('1p:' + d.id, d.titulo, 'dados próprios', { titulo: d.descricao })).join('');
      const rmk = fontesRemarketing(c).map((f) => tile(f.tok, f.titulo, 'quem viu ou interagiu · ' + f.sub)).join('');
      return `${pubs}<button class="tile t-novo" data-act="novo-publico"><span class="t-ic">${ico('mais')}</span><span class="t-rot">Novo público</span><span class="t-sub">criar na hora</span></button><div class="sep-tiles"><span>${ico('base')} Dados próprios do ${esc(C.nome)}</span><small>1st party · confirmar base e LGPD</small></div>${p1}` +
        (rmk ? `<div class="sep-tiles rmk"><span>${ico('repetir')} Remarketing</span><small>de campanhas anteriores</small></div>${rmk}` : '');
    }
    case 'praca': {
      const dest = D.ufsDestaque ?? [];
      const areas = (Object.keys(AREAS) as (keyof typeof AREAS)[]).map((k) => tile('area:' + k, AREAS[k], k === 'interior' ? 'cidades fora das capitais' : k === 'capital' ? 'capitais e entorno' : 'sem recorte')).join('');
      const grade = REGIOES.map((r) => `<div class="uf-regiao"><span class="uf-reg-tit">${esc(r)}</span><div class="uf-grade">` +
        Object.entries(UFS).filter(([, v]) => v[1] === r).map(([uf, v]) => {
          const on = c.ufs.includes(uf);
          return `<button class="uf${on ? ' on' : ''}${dest.includes(uf) ? ' dest' : ''}" data-tile="uf:${uf}" title="${esc(v[0])}${dest.includes(uf) ? ' · forte presença do cliente' : ''}">${uf}</button>`;
        }).join('') + '</div></div>').join('');
      return tile('praca:nacional', 'Nacional', 'todo o país') + `<div class="uf-bloco"><span class="uf-tit">${ico('mapa')} Estados <small>${c.ufs.length ? c.ufs.length + ' marcados' : 'clique para marcar'}</small></span><div class="uf-regioes">${grade}</div></div>` + areas;
    }
    case 'sol': {
      const sug = sugerir(c, 8);
      const sugIds = sug.map((x) => x.s.id);
      const cfg = trilhosCfg();
      let ids: string[];
      if (ui.filtroMidia === 'sug') ids = [...sugIds, ...c.channels.map((x) => x[0]).filter((id) => !sugIds.includes(id))];
      else if (ui.filtroMidia === 'esq') ids = cfg.esq.ids;
      else if (ui.filtroMidia === 'dir') ids = cfg.dir.ids;
      else ids = SOL.map((s) => s.id).filter((id) => id !== 'ctv' || c.channels.some((x) => x[0] === 'ctv'));
      const filtros = ([['sug', '✦ Sugeridas'], ['esq', cfg.esq.titulo], ['dir', cfg.dir.titulo], ['todas', 'Todas']] as const)
        .map(([k, r]) => `<button class="filtro" data-act="filtro" data-f="${k}" aria-pressed="${ui.filtroMidia === k}">${esc(r)}</button>`).join('');
      const corpo = ids.length ? ids.map((id) => { const s = sol(id); return s ? tile('sol:' + id, s.nome, planoExterno(id) ? 'plataforma própria' : s.grupo === 'Portais e conteúdo' ? focoPortal(id) : ehRedeCtv(id) ? 'rede CTV' : s.grupo, { sug: sugIds.includes(id), cotar: s.aValidar, titulo: porQue(id) || s.resumo }) : ''; }).join('') :
        `<p class="dica-tile">Escolha objetivo e público para receber sugestões, ou veja todas.</p>`;
      return `<div class="filtros">${filtros}${PORTAIS.length ? `<button class="filtro mais-portais" data-act="portais">${ico('mais')} portais</button>` : ''}</div>${corpo}`;
    }
    case 'fmt': {
      if (!c.channels.length) return `<button class="dica-tile" data-act="aba" data-aba="sol">${ico('tela')} Coloque mídias primeiro: cada uma traz seus formatos.</button>`;
      return c.channels.filter(([id]) => !planoExterno(id)).map(([id]) => {
        const s = sol(id);
        const tem = (c.formatos[id] ?? []).length;
        return `<div class="fmt-bloco${tem ? ' ok' : ''}"><span class="fmt-tit"><span class="sol-ic">${ico(icoSol(id))}</span>${esc(s?.nome ?? id)}${tem ? ' ✓' : ''}</span><div class="fmt-chips">` +
          formatosDe(id).map((f) => `<button class="fmt-chip${c.formatos[id]?.includes(f) ? ' on' : ''}" data-tile="fmt:${esc(id + '|' + f)}">${esc(f)}</button>`).join('') + '</div></div>';
      }).join('');
    }
    case 'met': {
      const mets = [...new Set([...metricasSugeridas(c), ...c.metricas])];
      return mets.length ? mets.map((m) => tile('met:' + m, m, c.metricas[0] === m ? 'KPI' : '')).join('') :
        `<button class="dica-tile" data-act="aba" data-aba="sol">${ico('tela')} Coloque mídias primeiro: as métricas vêm delas.</button>`;
    }
    case 'cen': {
      if (!c.channels.length) return '<p class="dica-tile">Escolha as mídias: cada uma entra com o seu investimento mínimo e o time ajusta daqui.</p>';
      const passo = 5000;
      const sug = sugestaoVerba(c);
      const externos = c.channels.map(([id]) => id).filter((id) => planoExterno(id)).map((id) =>
        `<div class="vm-linha externo"><span class="vm-nome"><span class="vm-ic">${ico(icoSol(id))}</span><b>${esc(sol(id)?.nome ?? id)}</b><small>planejado na ${esc(planoExterno(id)!)} · fora desta verba</small></span></div>`).join('');
      const linhas = c.channels.filter(([id]) => !planoExterno(id)).map(([id]) => {
        const min = minimoDe(id);
        const v = verbaDaMidia(c, id);
        const noMin = min != null && v <= min;
        return `<div class="vm-linha${!min && !v ? ' sem' : ''}"><span class="vm-nome"><span class="vm-ic">${ico(icoSol(id))}</span><b>${esc(sol(id)?.nome ?? id)}</b><small>${min != null ? 'mínimo ' + brlCurto(min) : 'sem mínimo informado'}${sug[id] && sug[id] !== v ? ' · sugestão ' + brlCurto(sug[id]) : ''}</small></span>` +
          `<span class="vm-ajuste"><button class="ib" data-act="verba-midia" data-id="${esc(id)}" data-delta="-${passo}" ${noMin || v <= 0 ? 'disabled' : ''} aria-label="Diminuir ${esc(sol(id)?.nome ?? id)}">−</button>` +
          `<span class="vm-campo">R$ <input inputmode="numeric" data-verba-midia="${esc(id)}" value="${v ? v.toLocaleString('pt-BR') : ''}" placeholder="${min ? '' : 'definir'}" aria-label="Verba de ${esc(sol(id)?.nome ?? id)}"></span>` +
          `<button class="ib" data-act="verba-midia" data-id="${esc(id)}" data-delta="${passo}" aria-label="Aumentar ${esc(sol(id)?.nome ?? id)}">+</button></span></div>`;
      }).join('');
      const ajustada = Object.keys(c.verbaMidia ?? {}).length > 0;
      const fam = verbaPorFamilia(c).filter((f) => f.valor > 0);
      const total = c.budget.amount || 1;
      const barra = `<div class="vm-mix">${fam.map((f) => `<i class="mx-${f.familia}" style="flex:${f.valor}" title="${NOME_FAMILIA[f.familia]} ${Math.round((100 * f.valor) / total)}%"></i>`).join('')}</div>` +
        `<div class="vm-mix-leg">${fam.map((f) => `<span><i class="mx-${f.familia}"></i>${NOME_FAMILIA[f.familia]} ${Math.round((100 * f.valor) / total)}%</span>`).join('')}</div>`;
      const pa = portaisAbaixo(c);
      return `<div class="verba-midias"><div class="vm-total"><span class="vm-tot-ic">${ico('moedas')}</span><span>Total da campanha</span><b>${brlCurto(c.budget.amount)}</b>` +
        `<small>${ajustada ? 'ajustada pelo time' : c.goal ? 'sugestão para ' + esc(c.goal) : 'sugestão (escolha o objetivo para equilibrar)'}</small>${barra}` +
        (pa ? `<small class="vm-alerta">Portais somados abaixo de ${brlCurto(MINIMO_PORTAIS)}: faltam ${brlCurto(pa)}.</small>` : '') +
        `<span class="vm-botoes">${ajustada ? '<button class="btn pequeno" data-act="verba-sugestao" title="Voltar à sugestão pelo objetivo">Sugestão</button>' : ''}<button class="btn pequeno" data-act="verba-minimos" title="Tudo no mínimo de cada mídia">Mínimos</button></span>` +
        `<small class="vm-dica">− e + mudam R$ 5 mil; não desce do mínimo</small></div>${linhas}${externos}</div>`;
    }
    case 'ant': return (D.campanhasAnteriores ?? []).map((a) => tile('ant:' + a.id, a.title, a.date, { img: a.image, titulo: a.takeaway })).join('');
  }
}
function catalogo(c: Campanha): string {
  const abas = ABAS.map((a) => `<button class="aba${ui.aba === a.id ? ' ativa' : ''}${abaFeita(c, a.id) ? ' feita' : ''}" data-act="aba" data-aba="${a.id}">` +
    `<span class="a-ic">${ico(a.icone)}</span><span>${esc(a.rotulo)}</span>${abaFeita(c, a.id) ? '<i class="check">✓</i>' : ''}</button>`).join('');
  const prox = proximaAba(c);
  return `<section class="catalogo">
    ${balao(c)}
    <div class="abas" role="tablist">${abas}<span class="espaco"></span>
      ${prox && prox !== ui.aba ? `<button class="btn prox" data-act="aba" data-aba="${prox}">Próximo: ${esc(ABAS.find((a) => a.id === prox)!.rotulo)} ${ico('seta')}</button>` : ''}
      ${!prox ? `<button class="btn prox pronto" data-act="fechar-palco">${ico('estrela')} Pronta · voltar ao quadro</button>` : ''}</div>
    <div class="tiles" data-tiles>${tiles(c)}</div>
  </section>`;
}

// ───────── render ─────────
export function renderConstrucao(): void {
  const c = camp(ui.palco);
  const camada = $('#camada-palco');
  if (!c || !camada) { ui.palco = null; return; }
  const scroll = $('[data-tiles]')?.scrollLeft ?? 0;
  const barrasAntes: Record<string, number> = {};
  $$<HTMLElement>('[data-nec] i').forEach((i) => { barrasAntes[i.closest<HTMLElement>('[data-nec]')!.dataset.nec!] = +(i.dataset.val ?? 0); });
  const pctAntes = $('[data-pct]') ? parseInt($('[data-pct]')!.textContent ?? '0', 10) : null;
  const verbaAntes = $('[data-verba]')?.textContent ?? null;
  const ordem = ordenadas();
  const k = ordem.findIndex((x) => x.id === c.id);
  const foco = (document.activeElement as HTMLElement | null)?.dataset?.respostaQ;
  const opcoes = (sel: number) => MES_F.map((m, i) => `<option value="${i}"${i === sel ? ' selected' : ''}>${m}</option>`).join('');

  camada.innerHTML = `<div class="construcao" role="dialog" aria-label="Montando ${esc(c.title)}">
    <header class="cons-topo">
      <button class="btn escuro" data-act="fechar-palco">${ico('voltar')} Quadro</button>
      <label class="cons-nome-wrap" title="Clique para renomear">${ico('nota')}<input class="cons-nome" data-campo="title" value="${esc(c.title)}" aria-label="Nome da campanha"></label>
      <button class="btn escuro" data-act="editar">${ico('nota')} Editar dados</button>
      <span class="cons-per">${ico('calendario')}<select data-campo="start" aria-label="Primeiro mês">${opcoes(c.start)}</select><span>a</span><select data-campo="end" aria-label="Último mês">${opcoes(c.end)}</select></span>
      <span class="espaco"></span>
      <button class="ib claro" data-act="anterior-camp" ${k > 0 ? '' : 'disabled'} aria-label="Campanha anterior">‹</button><span class="cont">${k + 1}/${ordem.length}</span>
      <button class="ib claro" data-act="proxima-camp" ${k < ordem.length - 1 ? '' : 'disabled'} aria-label="Próxima campanha">›</button>
      <button class="ib claro" data-act="duplicar" title="Duplicar">${ico('copiar')}</button>
      <button class="ib claro" data-act="excluir" title="Excluir">${ico('lixo')}</button>
    </header>
    <div class="cons-corpo">${painel(c)}<div class="cons-palco">${palco(c)}</div>${painelEst(c)}</div>
    ${catalogo(c)}
  </div>`;

  const tl = $('[data-tiles]');
  if (tl) tl.scrollLeft = scroll;
  // barras e números: animam do valor anterior
  $$<HTMLElement>('[data-nec] i').forEach((i) => {
    const id = i.closest<HTMLElement>('[data-nec]')!.dataset.nec!;
    const novo = +(i.dataset.val ?? 0);
    if (barrasAntes[id] != null && barrasAntes[id] !== novo) encher(i, barrasAntes[id], novo);
  });
  const pctEl = $('[data-pct]');
  if (pctEl && pctAntes != null) contar(pctEl, pctAntes, Math.round(prontidao(c) * 100), (v) => v + '%');
  const vEl = $('[data-verba]');
  if (vEl && verbaAntes && verbaAntes !== vEl.textContent) pulsar(vEl.parentElement);
  requestAnimationFrame(ligarFluxo);
  if (foco != null) { const t = $<HTMLInputElement>('[data-resposta-q]'); if (t) { t.focus(); t.setSelectionRange(t.value.length, t.value.length); } }
}

// ───────── aplicar peças (com voo e mola) ─────────
function alvoVisual(t: TipoPeca): Element | null {
  if (t === 'praca' || t === 'uf' || t === 'area') return $('.col-praca .fl-corpo');
  if (t === 'pub' || t === '1p' || t === 'rmk') return $('.col-quem .fl-corpo');
  if (t === 'sol' || t === 'fmt') return $('.col-onde .fl-corpo');
  if (t === 'met') return $('.col-medir .fl-corpo');
  if (t === 'ant') return $('.necessidades');
  return $('.nucleo');
}
export async function colocar(tok: string, origem?: Element | null): Promise<void> {
  const c = camp(ui.palco);
  if (!c) return;
  const [t] = partes(tok);
  if ((t === 'uf' || t === 'fmt') && temPeca(c, tok)) { removerPeca(c, tok); renderConstrucao(); return; }
  if (temPeca(c, tok)) {
    sacudir($(`[data-tok="${CSS.escape(tok)}"]`) ?? origem ?? null);
    avisar('Essa peça já está na campanha.');
    return;
  }
  const destino = alvoVisual(t);
  if (origem && destino) await voar(origem.querySelector('.t-ic') ?? origem, destino);
  const antes = prontidao(c);
  if (!aplicarPeca(c, tok)) return;
  const def = ABAS.find((a) => a.id === abaDe(t));
  if (def?.unica) { const prox = proximaAba(c); if (prox) { ui.aba = prox; ui.pergunta = 0; ui.anotar = false; } }
  renderConstrucao();
  const novo = $(`.lote [data-tok="${CSS.escape(tok)}"], .necessidades [data-tok="${CSS.escape(tok)}"]`);
  if (novo) mola(novo, 0.3);
  if (t === 'obj') pulsar($('.nucleo'));
  if (def?.unica) { entrar($$('.tile'), 0.015); pulsar($('.aba.ativa')); }
  celebrar(c, antes);
}
async function tirarPeca(tok: string): Promise<void> {
  const c = camp(ui.palco);
  if (!c) return;
  const el = $(`[data-tok="${CSS.escape(tok)}"]`);
  if (el && !reduzMovimento()) await animate(el, { scale: [1, 0.2], opacity: [1, 0] }, { duration: 0.18 });
  removerPeca(c, tok);
  renderConstrucao();
}

function gravarResposta(c: Campanha, etapa: string, pergunta: string, resposta: string): void {
  c.respostas = c.respostas.filter((r) => r.pergunta !== pergunta);
  if (resposta.trim()) c.respostas.push({ etapa, pergunta, resposta: resposta.trim() });
  salvar();
}
function celebrar(c: Campanha, antes: number): void {
  if (prontidao(c) >= 1 && antes < 1) { confete($('.plumbob')); pulsar($('.plumbob')); avisar('Campanha pronta! Ela já pode entrar nos planos.'); }
}

// ───────── eventos ─────────
export function cliqueConstrucao(act: string, el: HTMLElement): boolean {
  const c = camp(ui.palco);
  if (!c) return false;
  switch (act) {
    case 'verba-midia': {
      const id = el.dataset.id!;
      const antes = prontidao(c);
      ajustarMidia(c, id, verbaDaMidia(c, id) + Number(el.dataset.delta));
      renderConstrucao();
      celebrar(c, antes);
      return true;
    }
    case 'verba-sugestao':
      c.verbaMidia = {};
      sincronizarVerba(c);
      salvar();
      renderConstrucao();
      return true;
    case 'verba-minimos':
      c.verbaMidia = Object.fromEntries(c.channels.filter(([id]) => minimoDe(id) != null && !planoExterno(id)).map(([id]) => [id, minimoDe(id)!]));
      c.verbaDefinida = true;
      sincronizarVerba(c);
      salvar();
      renderConstrucao();
      return true;
    case 'aba': ui.aba = el.dataset.aba as Aba; ui.pergunta = 0; ui.anotar = false; renderConstrucao(); entrar($$('.tile'), 0.015); return true;
    case 'filtro': ui.filtroMidia = el.dataset.f as typeof ui.filtroMidia; renderConstrucao(); entrar($$('.tile'), 0.012); return true;
    case 'remover': void tirarPeca(el.dataset.peca!); return true;
    case 'pergunta': ui.pergunta = +(el.dataset.i ?? 0); ui.anotar = false; renderConstrucao(); return true;
    case 'rapida': {
      const ps = perguntasDaAba(c);
      const i = clamp(ui.pergunta, 0, Math.max(0, ps.length - 1));
      const p = ps[i];
      if (!p) return true;
      const antes = prontidao(c);
      const atual = c.respostas.find((r) => r.pergunta === p.texto);
      const lista = (atual?.resposta ?? '').split('; ').filter(Boolean);
      toggle(lista, el.dataset.r!);
      gravarResposta(c, p.etapa, p.texto, lista.join('; '));
      renderConstrucao();
      celebrar(c, antes);
      if (!atual?.resposta && lista.length && i < ps.length - 1) window.setTimeout(() => { if (ui.palco === c.id && ui.pergunta === i) { ui.pergunta = i + 1; renderConstrucao(); } }, 450);
      return true;
    }
    case 'fechar-palco': fecharConstrucao(); return true;
    case 'anterior-camp': case 'proxima-camp': {
      const ordem = ordenadas();
      const k = ordem.findIndex((x) => x.id === c.id) + (act === 'proxima-camp' ? 1 : -1);
      if (ordem[k]) abrirConstrucao(ordem[k].id);
      return true;
    }
    case 'duplicar': abrirConstrucao(duplicar(c).id); avisar('Campanha duplicada.'); return true;
    case 'excluir':
      confirmar('Excluir campanha?', `“${c.title}” sai do quadro e dos planos.`, 'Excluir', () => { excluir(c.id); fecharConstrucao(); });
      return true;
    case 'catalogo': abrirGaveta('catalogo'); return true;
    case 'portais': abrirPortais((n) => { ui.filtroMidia = 'esq'; renderConstrucao(); avisar(n ? `${n} portal(is) no quadro e na lista de mídias.` : 'Esses portais já estavam no quadro.'); }); return true;
    case 'editar': abrirEditor(c.id, renderConstrucao); return true;
  }
  return false;
}
export function entradaConstrucao(t: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement, tipo: 'input' | 'change'): boolean {
  const c = camp(ui.palco);
  if (!c) return false;
  if (t.dataset.respostaQ != null) {
    const p = perguntasDaAba(c)[+t.dataset.respostaQ];
    if (!p) return true;
    const antes = prontidao(c);
    gravarResposta(c, p.etapa, p.texto, t.value);
    if (tipo === 'change') { renderConstrucao(); celebrar(c, antes); }
    return true;
  }
  if (t.dataset.verbaMidia && tipo === 'change') {
    const id = t.dataset.verbaMidia;
    const pedido = Number(t.value.replace(/\D/g, ''));
    const antes = prontidao(c);
    const aplicado = ajustarMidia(c, id, pedido);
    if (aplicado > pedido) avisar(`${sol(id)?.nome ?? id}: o mínimo é ${brlCurto(aplicado)}.`);
    renderConstrucao();
    celebrar(c, antes);
    return true;
  }
  if (t.dataset.campo === 'title' && tipo === 'input') { c.title = t.value; c.nomeAuto = false; salvar(); return true; }
  if ((t.dataset.campo === 'start' || t.dataset.campo === 'end') && tipo === 'change') {
    const v = +t.value;
    if (t.dataset.campo === 'start') definirMeses(c, v, Math.max(v, c.end)); else definirMeses(c, Math.min(v, c.start), v);
    salvar();
    renderConstrucao();
    return true;
  }
  return false;
}

// Arrastar peças do catálogo até o palco (ponteiro, com fantasma que segue o cursor).
interface Arrasto { tok: string; el: HTMLElement; x0: number; y0: number; fantasma?: HTMLElement }
let arr: Arrasto | null = null;
export function instalarArrastoConstrucao(): void {
  document.addEventListener('pointerdown', (ev) => {
    $$('.fantasma-arrasto, .voando').forEach((x) => x.remove());
    const el = (ev.target as HTMLElement).closest<HTMLElement>('[data-tile]');
    if (!el || ev.button !== 0) return;
    arr = { tok: el.dataset.tile!, el, x0: ev.clientX, y0: ev.clientY };
  });
  document.addEventListener('pointermove', (ev) => {
    if (!arr) return;
    if (!arr.fantasma) {
      if (Math.hypot(ev.clientX - arr.x0, ev.clientY - arr.y0) < 6) return;
      const f = arr.el.cloneNode(true) as HTMLElement;
      f.classList.add('fantasma-arrasto');
      document.body.appendChild(f);
      arr.fantasma = f;
      document.body.classList.add('arrastando');
    }
    const r = arr.fantasma.getBoundingClientRect();
    arr.fantasma.style.transform = `translate(${ev.clientX - r.width / 2}px, ${ev.clientY - r.height / 2}px) rotate(-4deg) scale(1.05)`;
    const sobre = document.elementFromPoint(ev.clientX, ev.clientY)?.closest('.lote');
    $('.lote')?.classList.toggle('alvo', !!sobre);
  });
  document.addEventListener('pointerup', (ev) => {
    const a = arr;
    arr = null;
    if (!a) return;
    document.body.classList.remove('arrastando');
    $('.lote')?.classList.remove('alvo');
    if (!a.fantasma) { void colocar(a.tok, a.el); return; } // clique
    const f = a.fantasma;
    f.style.visibility = 'hidden';
    const sobre = document.elementFromPoint(ev.clientX, ev.clientY)?.closest('.lote');
    f.style.visibility = '';
    if (sobre) { f.remove(); void colocar(a.tok, null); }
    else if (!reduzMovimento()) {
      const o = a.el.getBoundingClientRect();
      animate(f, { transform: `translate(${o.left}px, ${o.top}px) rotate(0deg) scale(1)`, opacity: 0.3 }, { duration: 0.25 }).then(() => f.remove());
      window.setTimeout(() => f.remove(), 400);
    } else f.remove();
  });
  document.addEventListener('pointercancel', () => { arr?.fantasma?.remove(); arr = null; document.body.classList.remove('arrastando'); });
}
