// Modal "+ portais": escolhe portais da área do cliente (Descobrir > Portais) para o quadro.
import { animate } from 'motion';
import { PORTAIS, PORTAIS_FONTE, SOL, idPortal } from './dados';
import { S, addPortais } from './estado';
import { ico } from './icones';
import type { PortalArea } from './tipos';
import { $, esc, reduzMovimento } from './util';

type Vista = 'principais' | 'nacionais' | 'regionais';
const LIMITE = 120;
const norm = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]/g, '');

export function abrirPortais(depois: (n: number) => void): void {
  const camada = $('#camada-modal');
  if (!camada) return;
  if (!PORTAIS.length) {
    camada.innerHTML = `<div class="modal-veu"><div class="modal"><h2>Portais</h2><p>A lista de portais não foi carregada. Rode <code>ferramentas/exportar_portais.py</code> e confira o <code>modelo/portais.js</code> no index.html.</p><div class="linha"><button class="btn" data-pt="fechar">Fechar</button></div></div></div>`;
    camada.onclick = (ev) => { if ((ev.target as HTMLElement).closest('[data-pt="fechar"]') || (ev.target as HTMLElement).classList.contains('modal-veu')) camada.innerHTML = ''; };
    return;
  }
  const st = { vista: 'principais' as Vista, q: '', foco: '', uf: '', sel: new Set<number>() };
  // portais que já estão no quadro: os trazidos da área do cliente e os do catálogo com o mesmo nome
  const emUso = new Set([...S.fixas, ...S.campanhas.flatMap((c) => c.channels.map((x) => x[0]))]);
  const nomesNoQuadro = new Set(SOL.filter((s) => s.grupo === 'Portais e conteúdo' && emUso.has(s.id)).flatMap((s) => s.nome.split('/').map(norm)));
  const noQuadro = (p: PortalArea) => emUso.has(idPortal(p.id)) || nomesNoQuadro.has(norm(p.nome));
  const focos = [...new Set(PORTAIS.filter((p) => p.nacional).map((p) => p.foco))].sort((a, b) => a.localeCompare(b, 'pt-BR'));
  const ufs = [...new Set(PORTAIS.map((p) => p.uf).filter(Boolean) as string[])].sort();

  const lista = (): PortalArea[] => {
    const q = norm(st.q);
    let l = PORTAIS.filter((p) => {
      if (q && !norm(p.nome + ' ' + p.dominio + ' ' + p.foco).includes(q)) return false;
      // a busca procura nos 970; sem busca, Principais mostra só os Top 10
      if (st.vista === 'principais' && !q && !(p.top || p.topUf)) return false;
      if (st.vista === 'nacionais' && !p.nacional) return false;
      if (st.vista === 'regionais' && p.nacional) return false;
      if (st.foco && p.foco !== st.foco) return false;
      if (st.uf && p.uf !== st.uf) return false;
      return true;
    });
    l = l.sort((a, b) => (a.top ?? 99) - (b.top ?? 99) || Number(b.nacional) - Number(a.nacional) || (a.uf ?? '').localeCompare(b.uf ?? '') || Number(b.topUf) - Number(a.topUf) || a.nome.localeCompare(b.nome, 'pt-BR'));
    return l;
  };
  const linha = (p: PortalArea) => {
    const ja = noQuadro(p);
    const marcado = st.sel.has(p.id);
    const foco = p.nacional ? p.foco : `Notícias · ${p.uf ?? 'regional'}`;
    return `<label class="pt-linha${ja ? ' ja' : ''}${marcado ? ' on' : ''}" title="${esc(p.resumo || p.dominio)}">` +
      `<input type="checkbox" data-pt-sel="${p.id}"${ja ? ' disabled checked' : marcado ? ' checked' : ''}>` +
      `<span class="pt-nome"><b>${esc(p.nome)}</b><small>${esc(p.dominio)}</small></span>` +
      `<span class="pt-foco">${esc(foco)}</span>` +
      (p.top ? `<span class="pt-tag">Top ${p.top}</span>` : p.topUf ? `<span class="pt-tag uf">Top ${esc(p.uf ?? '')}</span>` : '<span></span>') +
      (ja ? '<span class="pt-ja">no quadro</span>' : '<span></span>') + '</label>';
  };
  const corpo = () => {
    const l = lista();
    const vis = l.slice(0, LIMITE);
    return (vis.length ? vis.map(linha).join('') : '<p class="pt-vazio">Nenhum portal com esse filtro.</p>') +
      (l.length > LIMITE ? `<p class="pt-vazio">Mostrando ${LIMITE} de ${l.length}. Refine pela busca, foco ou UF.</p>` : '');
  };
  const rodape = () => `<span class="pt-cont">${st.sel.size ? `<b>${st.sel.size}</b> selecionado${st.sel.size > 1 ? 's' : ''}` : 'Marque os portais que entram na conversa'}</span>` +
    `<button type="button" class="btn" data-pt="fechar">Cancelar</button><button type="button" class="btn primario" data-pt="add"${st.sel.size ? '' : ' disabled'}>${ico('mais')} Adicionar ao quadro</button>`;
  const vistas: [Vista, string][] = [['principais', 'Principais'], ['nacionais', 'Nacionais'], ['regionais', 'Regionais']];

  camada.innerHTML = `<div class="modal-veu"><div class="modal portais-modal" role="dialog" aria-label="Adicionar portais">
    <div class="ed-cab"><h2>${ico('jornal')} Adicionar portais <small>${esc(PORTAIS_FONTE)}</small></h2><button type="button" class="ib" data-pt="fechar" aria-label="Fechar">${ico('x')}</button></div>
    <div class="pt-filtros">
      <input type="search" class="pt-busca" data-pt-q placeholder="Buscar por nome, domínio ou foco" aria-label="Buscar portal">
      <span class="pt-vistas">${vistas.map(([k, r]) => `<button type="button" class="filtro" data-pt-vista="${k}" aria-pressed="${st.vista === k}">${r}</button>`).join('')}</span>
      <select data-pt-foco aria-label="Foco"><option value="">Todos os focos</option>${focos.map((f) => `<option>${esc(f)}</option>`).join('')}</select>
      <select data-pt-uf aria-label="UF"><option value="">Todas as UFs</option>${ufs.map((u) => `<option>${u}</option>`).join('')}</select>
    </div>
    <p class="pt-nota">Principais = Top 10 nacional e Top 10 de cada estado. Compra via Google DV360; mínimo de R$ 5 mil por portal.</p>
    <div class="pt-lista" data-pt-lista>${corpo()}</div>
    <div class="linha pt-rodape" data-pt-rodape>${rodape()}</div>
  </div></div>`;

  const elLista = $('[data-pt-lista]', camada)!, elRod = $('[data-pt-rodape]', camada)!;
  const marcarVista = (v: Vista) => { st.vista = v; camada.querySelectorAll<HTMLElement>('[data-pt-vista]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.ptVista === v))); };
  const redesenhar = () => { elLista.innerHTML = corpo(); elLista.scrollTop = 0; elRod.innerHTML = rodape(); };
  const fechar = () => { camada.innerHTML = ''; camada.onclick = null; camada.oninput = null; camada.onchange = null; };
  const caixa = $('.modal', camada);
  if (caixa && !reduzMovimento()) animate(caixa, { scale: [0.96, 1], opacity: [0, 1] }, { type: 'spring', stiffness: 420, damping: 30 });
  $<HTMLInputElement>('[data-pt-q]', camada)?.focus();

  camada.onclick = (ev) => {
    const t = ev.target as HTMLElement;
    if (t.classList.contains('modal-veu') || t.closest('[data-pt="fechar"]')) { fechar(); return; }
    const v = t.closest<HTMLElement>('[data-pt-vista]');
    if (v) {
      marcarVista(v.dataset.ptVista as Vista);
      redesenhar();
      return;
    }
    if (t.closest('[data-pt="add"]') && st.sel.size) {
      const n = addPortais([...st.sel]);
      fechar();
      depois(n);
    }
  };
  camada.oninput = (ev) => {
    const t = ev.target as HTMLInputElement;
    if (t.matches('[data-pt-q]')) { st.q = t.value; redesenhar(); }
  };
  camada.onchange = (ev) => {
    const t = ev.target as HTMLInputElement | HTMLSelectElement;
    if (t.matches('[data-pt-foco]')) { st.foco = t.value; if (t.value) marcarVista('nacionais'); redesenhar(); }
    else if (t.matches('[data-pt-uf]')) { st.uf = t.value; if (t.value) marcarVista('regionais'); redesenhar(); }
    else if (t.matches('[data-pt-sel]')) {
      const id = Number((t as HTMLInputElement).dataset.ptSel);
      if ((t as HTMLInputElement).checked) st.sel.add(id); else st.sel.delete(id);
      t.closest('.pt-linha')?.classList.toggle('on', (t as HTMLInputElement).checked);
      elRod.innerHTML = rodape();
    }
  };
}
