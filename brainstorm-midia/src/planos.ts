// Planos de mídia: cada brainstorm gera vários planos (conjunto de campanhas + cenário de verba).
import { animate } from 'motion';
import { contar, entrar, mola } from './anima';
import { ANO, ANO_ANT, C, CENARIOS, OBJETIVOS, sol } from './dados';
import { S, camp, novoPlano, ordenadas, periodo, plano, pracaTexto, prontidao, resumoPlano, salvar } from './estado';
import { ico, icoObj, icoSol } from './icones';
import { render } from './quadro';
import { avisar, confirmar, ui } from './ui';
import { $, $$, MES, brl, esc, reduzMovimento } from './util';

export function abrirPlanos(): void {
  ui.planos = true;
  ui.palco = null;
  renderPlanos();
  const raiz = $('.planos-tela');
  if (raiz && !reduzMovimento()) animate(raiz, { opacity: [0, 1] }, { duration: 0.2 });
  entrar($$('.plano, .camp-peca'), 0.03);
}
export function fecharPlanos(): void {
  ui.planos = false;
  const cam = $('#camada-palco');
  if (cam) cam.innerHTML = '';
  render();
}

function miniLinha(itens: ReturnType<typeof resumoPlano>['itens']): string {
  return `<div class="mini-linha">${MES.map((m) => `<span>${m[0]}</span>`).join('')}` +
    itens.map(({ c }) => `<i style="grid-column:${c.start + 1} / ${c.end + 2}" title="${esc(c.title)}"></i>`).join('') + '</div>';
}
function colunaPlano(p: ReturnType<typeof plano> & object): string {
  const r = resumoPlano(p);
  const foco = ui.planoFoco === p.id;
  return `<section class="plano${foco ? ' foco' : ''}" data-plano="${esc(p.id)}" data-act="foco-plano" data-id="${esc(p.id)}">
    <div class="plano-cab"><input class="plano-nome" data-plano-nome="${esc(p.id)}" value="${esc(p.nome)}" aria-label="Nome do plano">
      <button class="ib" data-act="dup-plano" data-id="${esc(p.id)}" title="Duplicar">${ico('copiar')}</button><button class="ib" data-act="del-plano" data-id="${esc(p.id)}" title="Excluir">${ico('lixo')}</button></div>
    <div class="plano-cen">${Object.entries(CENARIOS).map(([k, v]) => `<button class="cen-chip" data-act="cen-plano" data-id="${esc(p.id)}" data-cen="${k}" aria-pressed="${p.cenario === k}" title="${k === 'essencial' ? 'Cada mídia no seu investimento mínimo' : 'Verba ajustada pelo time em cada campanha'}">${ico('moedas')}${esc(v.label)}</button>`).join('')}</div>
    <div class="plano-total"><b data-total="${esc(p.id)}" data-v="${r.total}">${brl.format(r.total)}</b><span>verba ilustrativa · ${p.cenario === 'essencial' ? 'mínimo das mídias' : 'verba ajustada de cada campanha'}</span></div>
    <div class="plano-num"><div><b>${r.itens.length}</b><span>campanhas</span></div><div><b>${r.objs.size}/${OBJETIVOS.length}</b><span>objetivos</span></div><div><b>${r.sols.size}</b><span>mídias</span></div></div>
    <div class="plano-objs">${OBJETIVOS.map((o) => `<span class="${r.objs.has(o) ? 'ok' : ''}" title="${esc(o)}">${ico(icoObj(o))}</span>`).join('')}</div>
    ${miniLinha(r.itens)}
    <div class="plano-camps">${r.itens.map(({ c, aloc }) =>
      `<div class="plano-camp" data-pc="${esc(c.id)}"><b>${esc(c.title)}</b><small>${esc(periodo(c))}${c.goal ? ' · ' + esc(c.goal) : ''}${c.praca ? ' · ' + esc(pracaTexto(c)) : ''}</small>` +
      `<span class="mini-sol">${aloc.map((a) => `<span title="${esc(sol(a.id)?.nome ?? '')} · ${brl.format(a.valor)}">${ico(icoSol(a.id))}</span>`).join('') || '<em>sem mídias</em>'}</span>` +
      `<button class="tirar" data-act="tirar-do-plano" data-id="${esc(p.id)}" data-camp-id="${esc(c.id)}" aria-label="Tirar do plano">${ico('x')}</button></div>`).join('')}
      <div class="plano-solte">${ico('mais')} solte campanhas aqui</div></div>
  </section>`;
}

export function renderPlanos(): void {
  const camada = $('#camada-palco');
  if (!camada) return;
  const antes: Record<string, number> = {};
  $$<HTMLElement>('[data-total]').forEach((el) => { antes[el.dataset.total!] = +(el.dataset.v ?? 0); });
  const usadas: Record<string, number> = {};
  S.planos.forEach((p) => p.camps.forEach((id) => { usadas[id] = (usadas[id] ?? 0) + 1; }));
  const camps = ordenadas();
  if (!plano(ui.planoFoco)) ui.planoFoco = S.planos[S.planos.length - 1]?.id ?? null;
  const tem = S.planos.length > 0;
  camada.innerHTML = `<div class="planos-tela" role="dialog" aria-label="Planos de mídia">
    <header class="cons-topo"><button class="btn escuro" data-act="fechar-planos">${ico('voltar')} Quadro</button>
      <span class="cons-titulo">${ico('moedas')} Planos de mídia · ${esc(C.nome)} ${ANO}</span><span class="espaco"></span>
      <button class="btn escuro" data-act="material-ver"${tem ? '' : ' disabled'}>${ico('olho')} Ver material</button>
      <button class="btn primario" data-act="material-baixar"${tem ? '' : ' disabled'}>${ico('livro')} Baixar material para o cliente</button></header>
    <div class="planos-grid">
      <aside class="planos-lado"><h3>${ico('pino')} Campanhas do quadro</h3><p class="dica">Arraste até um plano ou clique para pôr no plano em destaque.</p>
        <div class="camp-pecas">${camps.length ? camps.map((c) => {
          const p = prontidao(c);
          return `<button class="camp-peca${usadas[c.id] ? ' usada' : ''}" draggable="true" data-drag="camp:${esc(c.id)}" data-act="add-plano" data-id="${esc(c.id)}">` +
            `<span class="plumbob mini ${p >= 1 ? 'verde' : p >= 0.5 ? 'amarelo' : 'vermelho'}"></span><b>${esc(c.title)}</b><small>${esc(periodo(c))}</small>` +
            `<span class="mini-sol">${c.channels.slice(0, 5).map((x) => `<span>${ico(icoSol(x[0]))}</span>`).join('')}</span>${usadas[c.id] ? `<i class="em">${usadas[c.id]}</i>` : ''}</button>`;
        }).join('') : '<p class="dica">Monte campanhas no quadro primeiro.</p>'}</div></aside>
      <div class="planos-centro">${tem ? S.planos.map((p) => colunaPlano(p)).join('') :
        `<div class="vazio-2027"><strong>Nenhum plano ainda</strong>Crie planos para comparar com o cliente: por cenário de verba, por foco (marca, regional, B2B) ou por semestre.
          <div class="btns"><button class="btn primario" data-act="planos-cenarios"${camps.length ? '' : ' disabled'}>${ico('moedas')} Um plano por cenário</button><button class="btn" data-act="novo-plano">${ico('mais')} Plano vazio</button></div></div>`}
        ${tem ? `<button class="plano novo" data-act="novo-plano">${ico('mais')}<span>Novo plano</span></button>` : ''}</div>
      <aside class="planos-lado dir"><h3>${ico('nota')} Apontamentos da reunião</h3>
        <textarea class="apont" data-nota="proximos" placeholder="Decisões, pendências e próximos passos que vão no material…">${esc(S.notas.proximos)}</textarea>
        <h3>${ico('livro')} No material</h3>
        <label class="opt"><input type="checkbox" data-opt="registros"${S.material.registros !== false ? ' checked' : ''}> Registros das perguntas</label>
        <label class="opt"><input type="checkbox" data-opt="anteriores"${S.material.anteriores !== false ? ' checked' : ''}> Aprendizados de ${ANO_ANT}</label>
        ${camps.length && !tem ? '' : `<button class="btn" data-act="planos-cenarios"${camps.length ? '' : ' disabled'}>${ico('moedas')} Um plano por cenário</button>`}
      </aside>
    </div></div>`;
  $$<HTMLElement>('[data-total]').forEach((el) => {
    const id = el.dataset.total!;
    if (antes[id] != null && antes[id] !== +(el.dataset.v ?? 0)) contar(el, antes[id], +(el.dataset.v ?? 0), (v) => brl.format(v));
  });
}

export function addAoPlano(pid: string | null, cid: string): void {
  const p = plano(pid) ?? plano(ui.planoFoco) ?? S.planos[S.planos.length - 1] ?? novoPlano();
  if (p.camps.includes(cid)) { avisar('Essa campanha já está em “' + p.nome + '”.'); return; }
  p.camps.push(cid);
  ui.planoFoco = p.id;
  salvar();
  renderPlanos();
  mola($(`[data-plano="${CSS.escape(p.id)}"] [data-pc="${CSS.escape(cid)}"]`), 0.5);
}

export function cliquePlanos(act: string, el: HTMLElement): boolean {
  const id = el.dataset.id ?? '';
  switch (act) {
    case 'fechar-planos': fecharPlanos(); return true;
    case 'foco-plano': if (ui.planoFoco !== id) { ui.planoFoco = id; $$('.plano').forEach((x) => x.classList.toggle('foco', x.dataset.plano === id)); } return true;
    case 'add-plano': addAoPlano(null, id); return true;
    case 'novo-plano': { ui.planoFoco = novoPlano().id; renderPlanos(); mola($(`[data-plano="${CSS.escape(ui.planoFoco)}"]`), 0.8); return true; }
    case 'planos-cenarios': {
      const todas = S.campanhas.map((x) => x.id);
      Object.entries(CENARIOS).forEach(([k, v]) => novoPlano('Plano ' + v.label, k, todas.slice()));
      renderPlanos();
      entrar($$('.plano'), 0.08);
      return true;
    }
    case 'dup-plano': { const p = plano(id); if (p) { ui.planoFoco = novoPlano(p.nome + ' (cópia)', p.cenario, p.camps.slice()).id; renderPlanos(); } return true; }
    case 'del-plano': {
      const p = plano(id);
      if (p) confirmar('Excluir plano?', `“${p.nome}” sai do brainstorm. As campanhas continuam no quadro.`, 'Excluir', () => { S.planos = S.planos.filter((x) => x.id !== id); salvar(); renderPlanos(); });
      return true;
    }
    case 'cen-plano': { const p = plano(id); if (p) { p.cenario = el.dataset.cen!; ui.planoFoco = id; salvar(); renderPlanos(); } return true; }
    case 'tirar-do-plano': { const p = plano(id); if (p) { p.camps = p.camps.filter((x) => x !== el.dataset.campId); salvar(); renderPlanos(); } return true; }
  }
  return false;
}
export const campDoToken = (tok: string) => camp(tok.slice(5));
