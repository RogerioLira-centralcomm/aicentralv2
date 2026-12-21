// Modal para editar os dados de texto de uma campanha (nome, período, produto, ideia, KPI, observações) num lugar só.
import { animate } from 'motion';
import { camp, definirMeses, salvar } from './estado';
import { ico } from './icones';
import { $, MES_F, esc, reduzMovimento } from './util';

export function abrirEditor(id: string, depois: () => void): void {
  const c = camp(id);
  const camada = $('#camada-modal');
  if (!c || !camada) return;
  const meses = (sel: number) => MES_F.map((m, i) => `<option value="${i}"${i === sel ? ' selected' : ''}>${m}</option>`).join('');
  const kpis = [...new Set([...c.metricas, c.kpi].filter(Boolean))];
  camada.innerHTML = `<div class="modal-veu"><form class="modal editor" role="dialog" aria-label="Editar campanha">
    <div class="ed-cab"><h2>${ico('nota')} Editar campanha</h2><button type="button" class="ib" data-ed="fechar" aria-label="Fechar">${ico('x')}</button></div>
    <label class="campo largo"><span>Nome</span><input name="title" value="${esc(c.title)}" required></label>
    <div class="ed-linha">
      <label class="campo"><span>De</span><select name="start">${meses(c.start)}</select></label>
      <label class="campo"><span>Até</span><select name="end">${meses(c.end)}</select></label>
      <label class="campo"><span>KPI principal</span>${kpis.length ? `<select name="kpi">${kpis.map((k) => `<option${k === c.kpi ? ' selected' : ''}>${esc(k)}</option>`).join('')}</select>` : `<input name="kpi" value="${esc(c.kpi)}" placeholder="Ex.: ativações do app">`}</label>
    </div>
    <label class="campo largo"><span>Produto ou oferta</span><input name="product" value="${esc(c.product)}" placeholder="Ex.: Conta PJ, Sipag, crédito rural"></label>
    <label class="campo largo"><span>Ideia / mensagem</span><textarea name="theme" rows="2" placeholder="Em uma frase, o que a campanha conta">${esc(c.theme)}</textarea></label>
    <label class="campo largo"><span>Oportunidade ou data</span><input name="opportunity" value="${esc(c.opportunity)}" placeholder="Ex.: Copa, safra, Dia do Cooperativismo"></label>
    <label class="campo largo"><span>Observações da reunião</span><textarea name="geral" rows="3" placeholder="Pendências, decisões, quem vai confirmar o quê">${esc(c.answers.geral ?? '')}</textarea></label>
    <div class="linha"><span class="espaco"></span><button type="button" class="btn" data-ed="fechar">Cancelar</button><button class="btn primario" type="submit">Salvar</button></div>
  </form></div>`;
  const form = $<HTMLFormElement>('form.editor', camada)!;
  const fechar = () => { camada.innerHTML = ''; camada.onclick = null; };
  const caixa = $('.modal', camada);
  if (caixa && !reduzMovimento()) animate(caixa, { scale: [0.94, 1], opacity: [0, 1] }, { type: 'spring', stiffness: 420, damping: 28 });
  $<HTMLInputElement>('[name="title"]', form)?.select();
  camada.onclick = (ev) => {
    const t = ev.target as HTMLElement;
    if (t.closest('[data-ed="fechar"]') || t.classList.contains('modal-veu')) fechar();
  };
  form.onsubmit = (ev) => {
    ev.preventDefault();
    const f = new FormData(form);
    const txt = (k: string) => String(f.get(k) ?? '').trim();
    const titulo = txt('title');
    if (titulo && titulo !== c.title) { c.title = titulo; c.nomeAuto = false; }
    let ini = +txt('start'), fim = +txt('end');
    if (fim < ini) [ini, fim] = [fim, ini];
    if (ini !== c.start || fim !== c.end) definirMeses(c, ini, fim);
    c.kpi = txt('kpi');
    if (c.kpi && !c.metricas.includes(c.kpi)) c.metricas.unshift(c.kpi);
    else if (c.kpi) c.metricas = [c.kpi, ...c.metricas.filter((m) => m !== c.kpi)];
    c.product = txt('product');
    c.theme = txt('theme');
    c.opportunity = txt('opportunity');
    if (txt('geral')) c.answers.geral = txt('geral'); else delete c.answers.geral;
    salvar();
    fechar();
    depois();
  };
}

// ───────── modais rápidos: nova campanha, novo público, novo objetivo ─────────
function modal(html: string, aoEnviar: (f: FormData, form: HTMLFormElement) => void): HTMLFormElement | null {
  const camada = $('#camada-modal');
  if (!camada) return null;
  camada.innerHTML = `<div class="modal-veu"><form class="modal editor">${html}</form></div>`;
  const form = $<HTMLFormElement>('form', camada)!;
  const fechar = () => { camada.innerHTML = ''; camada.onclick = null; };
  const caixa = $('.modal', camada);
  if (caixa && !reduzMovimento()) animate(caixa, { scale: [0.94, 1], opacity: [0, 1] }, { type: 'spring', stiffness: 420, damping: 28 });
  camada.onclick = (ev) => {
    const t = ev.target as HTMLElement;
    const chip = t.closest<HTMLElement>('[data-escolha]');
    if (chip) {
      const grupo = chip.dataset.escolha!;
      const multi = chip.dataset.multi != null;
      if (!multi) form.querySelectorAll<HTMLElement>(`[data-escolha="${grupo}"]`).forEach((x) => { if (x !== chip) x.setAttribute('aria-pressed', 'false'); });
      chip.setAttribute('aria-pressed', String(chip.getAttribute('aria-pressed') !== 'true'));
      return;
    }
    if (t.closest('[data-ed="fechar"]') || t.classList.contains('modal-veu')) fechar();
  };
  form.onsubmit = (ev) => { ev.preventDefault(); aoEnviar(new FormData(form), form); fechar(); };
  form.querySelector<HTMLInputElement>('input')?.focus();
  return form;
}
const escolhidos = (form: HTMLFormElement, grupo: string) => [...form.querySelectorAll<HTMLElement>(`[data-escolha="${grupo}"][aria-pressed="true"]`)].map((x) => x.dataset.v!);
const cab = (titulo: string, icone: string) => `<div class="ed-cab"><h2>${ico(icone)} ${esc(titulo)}</h2><button type="button" class="ib" data-ed="fechar" aria-label="Fechar">${ico('x')}</button></div>`;
const rodape = (rotulo: string) => `<div class="linha"><span class="espaco"></span><button type="button" class="btn" data-ed="fechar">Cancelar</button><button class="btn primario" type="submit">${esc(rotulo)}</button></div>`;

export interface NovaCampanha { title: string; start: number; end: number; goal: string; target: string[] }
export function abrirNovaCampanha(mes: number, objetivos: string[], publicos: { id: string; title: string }[], criar: (n: NovaCampanha) => void): void {
  const meses = (sel: number) => MES_F.map((m, i) => `<option value="${i}"${i === sel ? ' selected' : ''}>${m}</option>`).join('');
  modal(`${cab('Nova campanha', 'mais')}
    <label class="campo largo"><span>Nome (opcional: monta sozinho)</span><input name="title" placeholder="Ex.: Volta às aulas com o App"></label>
    <div class="ed-linha dois"><label class="campo"><span>De</span><select name="start">${meses(mes)}</select></label><label class="campo"><span>Até</span><select name="end">${meses(Math.min(11, mes + 1))}</select></label></div>
    <div class="campo"><span>Objetivo</span><div class="escolhas">${objetivos.map((o) => `<button type="button" class="escolha" data-escolha="obj" data-v="${esc(o)}" aria-pressed="false">${esc(o)}</button>`).join('')}</div></div>
    <div class="campo"><span>Públicos</span><div class="escolhas">${publicos.map((p) => `<button type="button" class="escolha" data-escolha="pub" data-multi data-v="${esc(p.id)}" aria-pressed="false">${esc(p.title)}</button>`).join('')}</div></div>
    ${rodape('Criar e montar')}`, (f, form) => {
    let ini = +String(f.get('start')), fim = +String(f.get('end'));
    if (fim < ini) [ini, fim] = [fim, ini];
    criar({ title: String(f.get('title') ?? '').trim(), start: ini, end: fim, goal: escolhidos(form, 'obj')[0] ?? '', target: escolhidos(form, 'pub') });
  });
}
export function abrirNovoPublico(criar: (p: { title: string; group: string; signal: string }) => void): void {
  modal(`${cab('Novo público', 'pessoaMais')}
    <label class="campo largo"><span>Nome do público</span><input name="title" required placeholder="Ex.: Universitários em cidades do interior"></label>
    <div class="campo"><span>Tipo</span><div class="escolhas">${['B2C', 'B2B', 'Agro'].map((g, i) => `<button type="button" class="escolha" data-escolha="grupo" data-v="${g}" aria-pressed="${i === 0}">${g}</button>`).join('')}</div></div>
    <label class="campo largo"><span>Como reconhecer (opcional)</span><input name="signal" placeholder="Ex.: estudam, usam Pix, moram perto das unidades"></label>
    ${rodape('Adicionar público')}`, (f, form) => {
    const title = String(f.get('title') ?? '').trim();
    if (title) criar({ title, group: escolhidos(form, 'grupo')[0] ?? 'B2C', signal: String(f.get('signal') ?? '').trim() });
  });
}
export function abrirNovoObjetivo(categorias: string[], criar: (o: { titulo: string; objetivo: string; nota: string }) => void): void {
  modal(`${cab('Novo objetivo de negócio', 'alvo')}
    <label class="campo largo"><span>O que o cliente quer mover</span><input name="titulo" required placeholder="Ex.: Crescer no crédito consignado"></label>
    <div class="campo"><span>Tipo de objetivo (guia as sugestões de mídia)</span><div class="escolhas">${categorias.map((o, i) => `<button type="button" class="escolha" data-escolha="cat" data-v="${esc(o)}" aria-pressed="${i === 0}">${esc(o)}</button>`).join('')}</div></div>
    <label class="campo largo"><span>Nota (opcional)</span><input name="nota" placeholder="Produto, meta ou prazo"></label>
    ${rodape('Adicionar objetivo')}`, (f, form) => {
    const titulo = String(f.get('titulo') ?? '').trim();
    if (titulo) criar({ titulo, objetivo: escolhidos(form, 'cat')[0] ?? categorias[0], nota: String(f.get('nota') ?? '').trim() });
  });
}
