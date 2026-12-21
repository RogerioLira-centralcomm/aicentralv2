// Gaveta lateral: ficha da solução, campanha anterior, catálogo, ideias prontas, público, arquivo.
import { animate } from 'motion';
import { entrar } from './anima';
import { ANO, ANO_ANT, C, D, SOL, ant, fonteLink, planoExterno, porQue, seg, sol, viaDv360 } from './dados';
import { S } from './estado';
import { ico, icoSol } from './icones';
import { type Gaveta, ui } from './ui';
import { $, $$, MES, esc, reduzMovimento } from './util';

const lista = (titulo: string, itens?: string[]) => (itens?.length ? `<h3>${titulo}</h3><ul>${itens.map((i) => `<li>${esc(i)}</li>`).join('')}</ul>` : '');

export function abrirGaveta(tipo: string, id?: string): void {
  const nova = !ui.gaveta;
  ui.gaveta = { tipo, id } as Gaveta;
  renderGaveta();
  const g = $('.gaveta');
  if (nova && g && !reduzMovimento()) {
    animate(g, { x: ['100%', '0%'] }, { type: 'spring', stiffness: 300, damping: 32 });
    entrar($$('.gaveta-corpo > *').slice(0, 14), 0.02);
  }
}
export function fecharGaveta(): void {
  if (!ui.gaveta) return;
  ui.gaveta = null;
  const camada = $('#camada-gaveta');
  const g = $('.gaveta');
  if (g && !reduzMovimento()) animate(g, { x: '100%' }, { duration: 0.2 }).then(() => { if (!ui.gaveta && camada) camada.innerHTML = ''; });
  else if (camada) camada.innerHTML = '';
}

function ficha(id: string): [string, string] | null {
  const s = sol(id);
  if (!s) return null;
  const fixa = S.fixas.includes(s.id);
  const pq = porQue(s.id);
  const corpo = `<div class="ficha-cab"><span class="sol-ic grande">${ico(icoSol(s.id))}</span><span class="chip">${esc(s.grupo)}</span></div>
    <p class="resumo">${esc(s.resumo)}</p>
    ${pq ? `<p class="por-que">${ico('alvo')}<span><b>Para o ${esc(C.nome)}:</b> ${esc(pq)}</span></p>` : ''}
    ${planoExterno(s.id) ? `<p class="a-cotar-nota">Planejado na <b>${esc(planoExterno(s.id)!)}</b>: aqui só sinalizamos a mídia na campanha. Verba, telas e estimativa saem de lá.</p>` : viaDv360(s.id) ? `<p class="a-cotar-nota">${s.foco ? `Foco: <b>${esc(s.foco)}</b>. ` : ''}Compra em programática pelo Google DV360 (deal ou PMP).</p>` : s.aValidar ? '<p class="a-cotar-nota">Fora do catálogo da Centralcomm: confirmar formato, disponibilidade e compra com o time de mídia.</p>' : ''}
    ${lista('Quando usar', s.quandoUsar)}
    ${s.fluxo ? `<h3>Sync Mobile</h3><div class="fluxo-sync">${s.fluxo.map((f) => `<div><b>${esc(f.etapa)}</b>${esc(f.texto)}</div>`).join('')}</div>${s.frase ? `<p class="frase">“${esc(s.frase)}”</p>` : ''}` : ''}
    ${lista('Formatos', s.formatos)}${lista('Ambientes', s.ambientes)}${lista('Redes parceiras', s.redes)}${lista('Plataformas', s.plataformas)}${lista('Veículos', s.veiculos)}
    ${lista('Segmentação', s.segmentacao)}${lista('Como contratar', s.comoCompra)}${lista('Mensuração', s.mensuracao)}
    ${lista('Especificações', s.especificacoes)}${lista('Condições', s.condicoes)}${lista('Números públicos', s.numeros)}
    ${lista('Perguntas para o cliente', s.perguntasParaCliente)}
    ${s.bomPara ? `<h3>Combina com</h3><p>${esc(s.bomPara.objetivos.join(', '))} · ${esc(s.bomPara.grupos.join(', '))}${s.bomPara.praca ? ' · recorte por praça' : ''}</p>` : ''}
    <div class="acoes-ficha">${ui.palco ? `<button class="btn primario" data-act="peca" data-peca="sol:${esc(s.id)}">${ico('mais')} Pôr na campanha</button>` : ''}
      ${fixa ? `<button class="btn" data-act="desafixar" data-id="${esc(s.id)}">Tirar do quadro</button>` : `<button class="btn${ui.palco ? '' : ' primario'}" data-act="fixar" data-id="${esc(s.id)}">Colocar no quadro</button>`}
      ${s.link ? `<a class="btn" href="${esc(s.link)}" target="_blank" rel="noopener">Página da solução ↗</a>` : ''}</div>`;
  return [s.nome, corpo];
}

export function renderGaveta(): void {
  const g = ui.gaveta;
  const camada = $('#camada-gaveta');
  if (!g || !camada) return;
  let titulo = '', corpo = '';
  if (g.tipo === 'ficha') {
    const f = ficha(g.id ?? '');
    if (!f) { fecharGaveta(); return; }
    [titulo, corpo] = f;
  } else if (g.tipo === 'anterior') {
    const a = ant(g.id ?? '');
    if (!a) { fecharGaveta(); return; }
    titulo = a.title;
    corpo = (a.image ? `<img class="capa-img" src="${esc(a.image)}" alt="${esc(a.alt ?? '')}">` : '') +
      `<p><b>${esc(a.date)}</b></p><div class="linha">${(a.tags ?? []).map((t) => `<span class="chip">${esc(t)}</span>`).join('')}</div>` +
      `<p class="resumo">${esc(a.description)}</p><h3>O que se sabe</h3><p>${esc(a.detail)}</p><h3>Leitura para ${ANO}</h3><p>${esc(a.takeaway)}</p>` +
      `<h3>Fontes</h3><p class="fonte">${[a.source, ...(a.extra ?? [])].map(fonteLink).join('<br>')}</p>` +
      `<div class="acoes-ficha"><button class="btn primario" data-act="repetir" data-id="${esc(a.id)}">${ico('repetir')} Repetir em ${ANO}</button></div>`;
  } else if (g.tipo === 'catalogo') {
    titulo = 'Soluções de mídia';
    const q = (g.q ?? '').toLowerCase();
    const porGrupo: Record<string, typeof SOL> = {};
    SOL.filter((s) => !q || (s.nome + ' ' + s.grupo + ' ' + s.resumo).toLowerCase().includes(q)).forEach((s) => { (porGrupo[s.grupo] ??= []).push(s); });
    corpo = `<input class="busca" type="search" placeholder="Buscar solução, canal ou formato" data-busca value="${esc(g.q ?? '')}">` +
      Object.keys(porGrupo).sort().map((gr) => `<h3 class="grupo-tit">${esc(gr)}</h3>` + porGrupo[gr].map((s) =>
        `<div class="item-lista" draggable="true" data-drag="sol:${esc(s.id)}"><span class="sol-ic">${ico(icoSol(s.id))}</span><div><b>${esc(s.nome)}${s.destaque ? ' ★' : ''}</b><p>${esc(s.resumo)}</p>` +
        `<span class="linha">${ui.palco ? `<button class="btn pequeno primario" data-act="peca" data-peca="sol:${esc(s.id)}">Pôr na campanha</button>` : ''}` +
        (S.fixas.includes(s.id) ? `<button class="btn pequeno" data-act="desafixar" data-id="${esc(s.id)}">No quadro ✓</button>` : `<button class="btn pequeno" data-act="fixar" data-id="${esc(s.id)}">Fixar no quadro</button>`) +
        `<button class="btn pequeno" data-act="ficha" data-id="${esc(s.id)}">Ficha</button></span></div></div>`).join('')).join('');
  } else if (g.tipo === 'sugestoes') {
    titulo = 'Ideias prontas para ' + ANO;
    corpo = `<p class="intro">Propostas preparadas pela Centralcomm a partir das campanhas de ${ANO_ANT} e dos públicos. Coloque no quadro e ajuste com o grupo.</p>` +
      (D.sugestoes ?? []).map((s) => {
        const ja = S.campanhas.some((c) => c.title === s.title);
        return `<div class="item-lista ideia"><span class="sol-ic">${ico('brilho')}</span><div><b>${esc(s.title)} · ${esc(MES[s.start])}${s.end !== s.start ? '–' + esc(MES[s.end]) : ''}</b><p>${esc(s.goal ?? '')} · ${esc(s.product ?? '')}. ${esc(s.theme ?? '')}</p>` +
          `<span class="mini-sol">${s.channels.map((x) => sol(x[0]) ? `<span title="${esc(sol(x[0])!.nome)}">${ico(icoSol(x[0]))}</span>` : '').join('')}</span>` +
          `<button class="btn pequeno${ja ? '' : ' primario'}" data-act="usar-sugestao" data-id="${esc(s.id)}">${ja ? 'Usar de novo' : 'Colocar no quadro'}</button></div></div>`;
      }).join('');
  } else if (g.tipo === 'publico') {
    const p = seg(g.id ?? '');
    if (!p) { fecharGaveta(); return; }
    titulo = p.title;
    const usam = S.campanhas.filter((c) => c.target.includes(p.id));
    corpo = `<p><span class="chip">${esc(p.group)}</span></p><h3>Produtos</h3><p>${esc(p.product)}</p><h3>Sinais de interesse</h3><p>${esc(p.signal)}</p>` +
      `<h3>Fonte</h3><p class="fonte">${fonteLink(p.source)}</p><h3>Campanhas de ${ANO}</h3>` +
      (usam.length ? `<ul>${usam.map((c) => `<li><a href="#" data-act="palco" data-id="${esc(c.id)}">${esc(c.title)}</a></li>`).join('')}</ul>` : '<p>Nenhuma ainda.</p>');
  } else if (g.tipo === 'mais') {
    titulo = 'Arquivo do brainstorm';
    corpo = '<p class="intro">O quadro fica salvo neste navegador. Para levar a outro computador ou guardar a versão da reunião, exporte o arquivo.</p>' +
      `<div class="acoes-ficha"><button class="btn primario" data-act="exportar">Exportar JSON</button><label class="btn">Importar JSON<input type="file" accept="application/json,.json" data-importar hidden></label><button class="btn" data-act="resumo">Resumo para PDF</button></div>` +
      `<h3>Recomeçar</h3><p>Apaga as campanhas de ${ANO} deste navegador (o arquivo do cliente não muda).</p><div class="acoes-ficha"><button class="btn" data-act="recomecar">Recomeçar quadro</button></div>` +
      '<h3>Atalhos</h3><p class="atalho"><kbd>N</kbd> nova campanha · <kbd>P</kbd> planos · <kbd>F</kbd> tela cheia · <kbd>1</kbd> <kbd>2</kbd> <kbd>3</kbd> período · na construção: <kbd>Alt</kbd>+<kbd>←</kbd>/<kbd>→</kbd> campanha anterior/seguinte, <kbd>Esc</kbd> volta.</p>';
  }
  camada.innerHTML = `<div class="veu" data-act="fechar-gaveta"></div><aside class="gaveta" role="dialog" aria-label="${esc(titulo)}">` +
    `<div class="gaveta-topo"><h2>${esc(titulo)}</h2><button class="ib" data-act="fechar-gaveta" aria-label="Fechar">${ico('x')}</button></div><div class="gaveta-corpo">${corpo}</div></aside>`;
}
