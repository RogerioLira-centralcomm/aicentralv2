// Ponto de entrada: monta o quadro e liga os eventos (clique, digitação, arrastar, teclado).
import './estilo.css';
import { mola } from './anima';
import { abrirConstrucao, cliqueConstrucao, ligarFluxo, renderConstrucao, colocar, entradaConstrucao, fecharConstrucao, instalarArrastoConstrucao } from './construcao';
import { ANO, C, D, OBJETIVOS, ant, seg, sol, temDados } from './dados';
import { S, definirMeses, definirSemanas, semFim, semIni, addCanal, addObjetivo, addPublico, baseJson, importarBaseJson, removerObjetivo, removerPublico, restaurarBase, nomear, periodo, aplicarPeca, camp, criarEm, daSugestao, partes, recomecar, repetirAnterior, salvar } from './estado';
import { abrirEditor, abrirNovaCampanha, abrirNovoObjetivo, abrirNovoPublico } from './editor';
import { abrirGaveta, fecharGaveta, renderGaveta } from './gaveta';
import { baixarMaterial, exportar, importar, resumo } from './material';
import { abrirPortais } from './portais';
import { abrirPlanos, addAoPlano, cliquePlanos, fecharPlanos } from './planos';
import { VISTAS, destacar, janela, render, sairCapa, setas, unFim, unIni } from './quadro';
import { avisar, confirmar, fecharModal, modalAberto, ui } from './ui';
import { $, $$, MES_F, clamp } from './util';
/** Campanha nova numa semana (trimestre): 4 semanas a partir dela. */
const SEMANAS_PADRAO = 4;

const app = $('#app');
if (!app) throw new Error('#app não encontrado');
if (!temDados) {
  app.innerHTML = '<p style="padding:40px;font:16px system-ui">Dados do cliente não encontrados. Confira se <code>dados.js</code> foi carregado antes do quadro.</p>';
  throw new Error('window.BRAINSTORM ausente');
}
if (C.cor) document.documentElement.style.setProperty('--cliente', C.cor);
if (C.corEscura) document.documentElement.style.setProperty('--cliente-escuro', C.corEscura);
document.title = `Media Brainstorm · ${C.nome} ${ANO}`;

function novaNoMes(mes: number, sem?: number): void {
  const n = criarEm(mes);
  if (sem != null) { definirSemanas(n, sem, sem + SEMANAS_PADRAO - 1); salvar(); }
  render();
  abrirConstrucao(n.id);
}
function novaRapida(mes: number): void {
  abrirNovaCampanha(mes, OBJETIVOS, D.publicos ?? [], (d) => {
    const n = criarEm(d.start, { start: d.start, end: d.end, goal: d.goal, target: d.target, ...(d.title ? { title: d.title, nomeAuto: false } : {}) });
    nomear(n);
    salvar();
    render();
    abrirConstrucao(n.id);
  });
}
export function novoPublico(depois: () => void): void {
  abrirNovoPublico((p) => {
    addPublico(p); depois(); avisar(`Público “${p.title}” adicionado.`);
  });
}
export function novoObjetivo(depois: () => void): void {
  abrirNovoObjetivo(OBJETIVOS, (o) => {
    addObjetivo(o); depois(); avisar(`Objetivo “${o.titulo}” adicionado.`);
  });
}

// ───────── cliques ─────────
document.addEventListener('click', (ev) => {
  const el = (ev.target as HTMLElement).closest<HTMLElement>('[data-act]');
  if (!el || !app.contains(el)) return;
  const act = el.dataset.act!;
  const id = el.dataset.id ?? '';
  if (el.tagName === 'A') ev.preventDefault();
  if (ui.palco && cliqueConstrucao(act, el)) return;
  if (ui.planos && cliquePlanos(act, el)) return;
  switch (act) {
    case 'fechar-capa': sairCapa(); break;
    case 'capa': ui.capa = true; render(); break;
    case 'vista': S.vista = el.dataset.v as typeof S.vista; salvar(); render(); break;
    case 'tela': if (document.fullscreenElement) void document.exitFullscreen(); else void document.documentElement.requestFullscreen?.(); break;
    case 'sugestoes': case 'catalogo': case 'mais': abrirGaveta(act); break;
    case 'portais': abrirPortais((n) => { render(); avisar(n ? `${n} portal(is) no quadro.` : 'Esses portais já estavam no quadro.'); }); break;
    case 'recolher': { const a = S.abertos ?? []; S.abertos = a.includes(id) ? a.filter((x) => x !== id) : [...a, id]; salvar(); render(); break; }
    case 'ficha': case 'anterior': case 'publico': ev.stopPropagation(); abrirGaveta(act, id); break;
    case 'fechar-gaveta': fecharGaveta(); break;
    case 'fixar': if (!S.fixas.includes(id)) S.fixas.push(id); salvar(); if (!ui.palco && !ui.planos) render(); else renderGaveta(); break;
    case 'desafixar': S.fixas = S.fixas.filter((x) => x !== id); salvar(); if (!ui.palco && !ui.planos) render(); else renderGaveta(); break;
    case 'nova': novaNoMes(+(el.dataset.mes ?? 0), el.dataset.sem != null ? +el.dataset.sem : undefined); break;
    case 'nova-rapida': novaRapida(+(el.dataset.mes ?? (VISTAS[S.vista] ?? VISTAS.t1)[0])); break;
    case 'novo-publico': novoPublico(ui.palco ? renderConstrucao : render); break;
    case 'tirar-publico': {
      ev.stopPropagation();
      const p = seg(id);
      const usam = S.campanhas.filter((c) => c.target.includes(id)).length;
      const tirar = () => { removerPublico(id); render(); avisar(`Público “${p?.title}” tirado da base.`); };
      if (usam) confirmar('Tirar público da base?', `“${p?.title}” está em ${usam} campanha(s) e sai delas também.`, 'Tirar', tirar); else tirar();
      break;
    }
    case 'tirar-objetivo': {
      ev.stopPropagation();
      const o = (D.objetivosNegocio ?? []).find((x) => x.id === id);
      removerObjetivo(id); render(); avisar(`Objetivo “${o?.titulo}” tirado da base.`);
      break;
    }
    case 'base-exportar': {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([JSON.stringify(baseJson(), null, 2)], { type: 'application/json' }));
      a.download = `base-${C.id}-${ANO}.json`;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      break;
    }
    case 'base-restaurar':
      confirmar('Voltar à base do cliente?', 'Públicos e objetivos voltam a ser os do dados.js; os criados ou tirados na reunião se perdem. Campanhas continuam.', 'Restaurar', () => { restaurarBase(); render(); });
      break;
    case 'novo-objetivo': novoObjetivo(ui.palco ? renderConstrucao : render); break;
    case 'repetir': { const n = repetirAnterior(id); fecharGaveta(); render(); if (n) { avisar(`“${n.title}” entrou no quadro.`); abrirConstrucao(n.id); } break; }
    case 'usar-sugestao': {
      const n = daSugestao(id);
      render();
      renderGaveta();
      if (n) { avisar(`“${n.title}” entrou em ${MES_F[n.start]}.`); mola($(`.novo-card[data-camp="${CSS.escape(n.id)}"]`), 0.6); }
      break;
    }
    case 'palco': fecharGaveta(); abrirConstrucao(id); break;
    case 'editar-camp': ev.stopPropagation(); abrirEditor(id, render); break;
    case 'peca': { fecharGaveta(); void colocar(el.dataset.peca!, null); break; }
    case 'planos': fecharGaveta(); abrirPlanos(); break;
    case 'material-ver': void baixarMaterial(true); break;
    case 'material-baixar': void baixarMaterial(false); break;
    case 'resumo': fecharGaveta(); resumo(); break;
    case 'exportar': exportar(); break;
    case 'recomecar':
      confirmar('Recomeçar o quadro?', `Todas as campanhas de ${ANO} e anotações deste navegador serão apagadas. Exporte o JSON antes se quiser guardar.`, 'Apagar e recomeçar', () => { recomecar(); fecharGaveta(); render(); });
      break;
  }
});

// ───────── digitação ─────────
document.addEventListener('input', (ev) => {
  const t = ev.target as HTMLInputElement | HTMLTextAreaElement;
  if (!app.contains(t)) return;
  if (t.dataset.nota) { S.notas[t.dataset.nota as keyof typeof S.notas] = t.value; salvar(); return; }
  if (t.dataset.planoNome) { const p = S.planos.find((x) => x.id === t.dataset.planoNome); if (p) { p.nome = t.value; ui.planoFoco = p.id; salvar(); } return; }
  if (t.dataset.busca != null && ui.gaveta) {
    ui.gaveta.q = t.value;
    renderGaveta();
    const b = $<HTMLInputElement>('[data-busca]');
    if (b) { b.focus(); b.setSelectionRange(b.value.length, b.value.length); }
    return;
  }
  if (ui.palco) entradaConstrucao(t, 'input');
});
document.addEventListener('change', (ev) => {
  const t = ev.target as HTMLInputElement | HTMLSelectElement;
  if (!app.contains(t)) return;
  if (t instanceof HTMLInputElement && t.dataset.importar != null && t.files?.[0]) { importar(t.files[0], () => { fecharGaveta(); render(); }); return; }
  if (t instanceof HTMLInputElement && t.dataset.importarBase != null && t.files?.[0]) {
    t.files[0].text().then((txt) => { try { importarBaseJson(JSON.parse(txt)); render(); avisar('Base importada.'); } catch (e) { avisar('Arquivo não reconhecido: ' + (e as Error).message); } });
    return;
  }
  if (t instanceof HTMLInputElement && t.dataset.opt) { S.material[t.dataset.opt as 'registros' | 'anteriores'] = t.checked; salvar(); return; }
  if (ui.palco) entradaConstrucao(t, 'change');
});

// destaque das setas ao passar o mouse numa campanha do quadro
app.addEventListener('mouseover', (ev) => {
  if (ui.palco || ui.planos) return;
  const el = (ev.target as HTMLElement).closest<HTMLElement>('[data-camp]');
  const id = el?.dataset.camp ?? null;
  if (id !== ui.hover) destacar(id);
});

// ───────── arrastar e soltar (quadro, planos, catálogo → construção) ─────────
let arrasto: string | null = null;
app.addEventListener('dragstart', (ev) => {
  const el = (ev.target as HTMLElement).closest<HTMLElement>('[data-drag]');
  if (!el || !ev.dataTransfer) return;
  arrasto = el.dataset.drag!;
  ev.dataTransfer.setData('text/plain', arrasto);
  ev.dataTransfer.effectAllowed = 'copyMove';
  document.body.classList.add('arrastando-' + partes(arrasto)[0]);
  if (arrasto.startsWith('sol:') && ui.gaveta?.tipo === 'catalogo') window.setTimeout(fecharGaveta, 0);
});
const limparAlvos = () => { $$('.alvo').forEach((x) => x.classList.remove('alvo')); document.body.className = document.body.className.replace(/\barrastando-\w+/g, '').trim(); };
app.addEventListener('dragend', () => { arrasto = null; limparAlvos(); });
function alvoDe(ev: DragEvent): HTMLElement | null {
  if (!arrasto) return null;
  const [tipo] = partes(arrasto);
  const t = ev.target as HTMLElement;
  if (ui.planos) return tipo === 'camp' ? t.closest<HTMLElement>('[data-plano]') : null;
  if (ui.palco) return tipo !== 'camp' ? t.closest<HTMLElement>('[data-lote]') : null;
  const slot = t.closest<HTMLElement>('[data-slot]');
  if (slot && ['ant', 'camp', 'sol'].includes(tipo)) return slot;
  const card = t.closest<HTMLElement>('[data-camp]');
  if (card && ['sol', 'ant', 'pub', 'obj', '1p'].includes(tipo)) return card;
  const tr = t.closest<HTMLElement>('[data-trilho]');
  if (tr && tipo === 'sol') return tr;
  return null;
}
app.addEventListener('dragover', (ev) => {
  const alvo = alvoDe(ev);
  $$('.alvo').forEach((x) => { if (x !== alvo) x.classList.remove('alvo'); });
  if (!alvo) return;
  ev.preventDefault();
  alvo.classList.add('alvo');
});
app.addEventListener('drop', (ev) => {
  const alvo = alvoDe(ev);
  if (!alvo) return;
  ev.preventDefault();
  const tok = ev.dataTransfer?.getData('text/plain') || arrasto || '';
  const [tipo, id] = partes(tok);
  arrasto = null;
  limparAlvos();
  if (alvo.dataset.lote) { void colocar(tok, null); return; }
  if (alvo.dataset.plano) { addAoPlano(alvo.dataset.plano, id); return; }
  let destaqueId: string | null = null;
  if (alvo.dataset.slot != null) {
    const mes = +alvo.dataset.slot;
    const sem = alvo.dataset.sem != null ? +alvo.dataset.sem : null;
    // mover mantendo a duração: por semana no trimestre, por mês no ano
    const mover = (c: Parameters<typeof semIni>[0]) => {
      if (sem != null) { const d = semFim(c) - semIni(c); definirSemanas(c, sem, sem + d); }
      else { const d = c.end - c.start; definirMeses(c, mes, clamp(mes + d, mes, 11)); }
    };
    if (tipo === 'ant') { const n = repetirAnterior(id, mes); if (n) { if (sem != null) mover(n); salvar(); avisar(`“${n.title}” repetida em ${MES_F[mes]}.`); destaqueId = n.id; } }
    if (tipo === 'camp') { const c = camp(id); if (c) { mover(c); salvar(); destaqueId = c.id; } }
    if (tipo === 'sol') { const n = criarEm(mes, { channels: [[id, '']] }); if (sem != null) { definirSemanas(n, sem, sem + SEMANAS_PADRAO - 1); salvar(); } avisar(`Nova campanha em ${MES_F[mes]} com ${sol(id)?.nome}.`); render(); abrirConstrucao(n.id); return; }
  } else if (alvo.dataset.camp) {
    const c = camp(alvo.dataset.camp);
    if (c) {
      destaqueId = c.id;
      if (tipo === 'sol' && addCanal(c, id)) { salvar(); avisar(`${sol(id)?.nome} ligado a “${c.title}”.`); }
      if (tipo === 'ant' && aplicarPeca(c, tok)) avisar(`Ligada a “${ant(id)?.title}”.`);
      if (tipo === '1p' && aplicarPeca(c, tok)) avisar(`Dados próprios em “${c.title}”.`);
      if ((tipo === 'pub' || tipo === 'obj') && aplicarPeca(c, tok)) avisar(`${tipo === 'pub' ? seg(id)?.title : id} em “${c.title}”.`);
    }
  } else if (alvo.dataset.trilho && !S.fixas.includes(id)) {
    S.fixas.push(id);
    salvar();
  }
  render();
  if (destaqueId) mola($(`.novo-card[data-camp="${CSS.escape(destaqueId)}"]`), 0.7);
});
instalarArrastoConstrucao();

// esticar a campanha pelas alças do cartão (muda início ou fim, mês a mês)
let alca: { c: ReturnType<typeof camp>; lado: 'start' | 'end'; lane: DOMRect; j: ReturnType<typeof janela> } | null = null;
app.addEventListener('pointerdown', (ev) => {
  const h = (ev.target as HTMLElement).closest<HTMLElement>('[data-alca]');
  if (!h) return;
  const lane = h.closest('.lane')?.getBoundingClientRect();
  const c = camp(h.dataset.cid);
  if (!lane || !c) return;
  ev.preventDefault();
  ev.stopPropagation();
  alca = { c, lado: h.dataset.alca as 'start' | 'end', lane, j: janela() };
  document.body.classList.add('esticando');
});
document.addEventListener('pointermove', (ev) => {
  if (!alca?.c) return;
  const j = alca.j;
  const col = clamp(Math.floor(((ev.clientX - alca.lane.left) / alca.lane.width) * j.cols), 0, j.cols - 1) + j.a;
  const c = alca.c;
  const ini = unIni(j, c), fim = unFim(j, c);
  const antes = ini + ':' + fim;
  const [ni, nf] = alca.lado === 'start' ? [Math.min(col, fim), fim] : [ini, Math.max(col, ini)];
  if (antes !== ni + ':' + nf) {
    if (j.porSemana) definirSemanas(c, ni, nf); else definirMeses(c, ni, nf);
    const el = $<HTMLElement>(`.novo-card[data-camp="${CSS.escape(c.id)}"]`);
    if (el) { el.style.gridColumn = `${Math.max(ni, j.a) - j.a + 1} / ${Math.min(nf, j.b) - j.a + 2}`; const p = el.querySelector('.periodo'); if (p) p.textContent = periodo(c); }
    requestAnimationFrame(setas);
  }
});
let ignorarClique = false;
document.addEventListener('pointerup', () => {
  if (!alca) return;
  alca = null;
  ignorarClique = true;
  window.setTimeout(() => { ignorarClique = false; }, 300);
  document.body.classList.remove('esticando');
  salvar();
  window.setTimeout(render, 0);
});
app.addEventListener('dragstart', (ev) => { if (alca || document.body.classList.contains('esticando')) ev.preventDefault(); }, true);
document.addEventListener('click', (ev) => { if (ignorarClique || (ev.target as HTMLElement).closest('[data-alca]')) { ignorarClique = false; ev.stopPropagation(); ev.preventDefault(); } }, true);

// ───────── teclado ─────────
document.addEventListener('keydown', (ev) => {
  const ativo = document.activeElement as HTMLElement | null;
  const digitando = !!ativo && /^(INPUT|TEXTAREA|SELECT)$/.test(ativo.tagName);
  if (ev.key === 'Escape') {
    if (modalAberto()) { fecharModal(); return; }
    if (ui.capa) { sairCapa(); return; }
    if (ui.gaveta) { fecharGaveta(); return; }
    if (ui.palco) { fecharConstrucao(); return; }
    if (ui.planos) { fecharPlanos(); return; }
  }
  if (ui.palco && ev.altKey && (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight')) {
    ev.preventDefault();
    const b = $<HTMLButtonElement>(`[data-act="${ev.key === 'ArrowRight' ? 'proxima' : 'anterior'}-camp"]`);
    if (b && !b.disabled) b.click();
    return;
  }
  if (digitando || ev.metaKey || ev.ctrlKey || ev.altKey) return;
  if (ui.capa && (ev.key === 'Enter' || ev.key === ' ')) { ev.preventDefault(); sairCapa(); return; }
  if (ui.palco || ui.gaveta || ui.capa || ui.planos) return;
  const k = ev.key.toLowerCase();
  if (k === 'p') abrirPlanos();
  else if (k === 'f') $('[data-act="tela"]')?.click();
  else if (k === 'n') novaRapida((VISTAS[S.vista] ?? VISTAS.t1)[0]);
  else if (k === '1' || k === '2' || k === '3' || k === '4') { S.vista = (['t1', 't2', 't3', 't4'] as const)[+k - 1]; salvar(); render(); }
  else if (k === '0') { S.vista = 'ano'; salvar(); render(); }
});

window.addEventListener('resize', () => requestAnimationFrame(() => { setas(); if (ui.palco) ligarFluxo(); }));
new ResizeObserver(() => requestAnimationFrame(setas)).observe(document.body);
render();
