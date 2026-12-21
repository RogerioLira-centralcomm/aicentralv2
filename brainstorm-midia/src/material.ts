import { estimar, faixaNum, faixaPct, faixaReais } from './estimativa';
// Material para o cliente (HTML autônomo para imprimir em PDF), resumo da reunião e arquivo JSON.
import { ANO, ANO_ANT, BASE, C, CENARIOS, D, ETAPAS, OBJETIVOS, fonteLink, focoPortal, planoExterno, seg, sol } from './dados';
import { S, pracaLonga, sinalNome, alocacao, camp, etapaFeita, exportavel, ordenadas, periodo, resumoPlano, substituir } from './estado';
import type { Campanha, Estado } from './tipos';
import { avisar } from './ui';
import { $, MES, brl, esc } from './util';

async function dataUrl(src: string): Promise<string> {
  try {
    const r = await fetch(src);
    if (!r.ok) return '';
    const b = await r.blob();
    return await new Promise((ok) => { const f = new FileReader(); f.onload = () => ok(String(f.result)); f.onerror = () => ok(''); f.readAsDataURL(b); });
  } catch { return ''; }
}

const CSS = 'body{margin:0;font:15px/1.5 Inter,system-ui,-apple-system,"Segoe UI",sans-serif;color:#171e32;background:#f6f6f9}main{max-width:1080px;margin:0 auto;padding:0 28px 60px}' +
  '.capa{background:#171e31;color:#eef2fb;padding:56px 28px;margin-bottom:34px}.capa .in{max-width:1080px;margin:0 auto}.logos{display:flex;align-items:center;gap:22px;margin-bottom:40px}.logos .cc{display:flex;align-items:center;gap:10px;font-size:24px;font-weight:750;letter-spacing:-.04em}.logos img{height:44px}.cli{padding:8px 18px;border-radius:10px;background:var(--cli);font-weight:800;letter-spacing:.04em;text-transform:uppercase;font-size:20px}.cli img{height:34px;display:block}' +
  '.capa h1{font-size:54px;line-height:1;letter-spacing:-.04em;margin:0}.capa h1 span{color:#fdb515;display:block}.capa p{color:#c6d0e7;max-width:60ch;font-size:17px}' +
  'h2{font-size:26px;letter-spacing:-.02em;margin:44px 0 6px}h2+p.sub{color:#48566b;margin:0 0 16px}h3{margin:0 0 4px;font-size:18px}' +
  '.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}.card{background:#fff;border:1px solid #dce1eb;border-radius:14px;padding:16px 18px;break-inside:avoid}' +
  '.tag{display:inline-block;padding:2px 9px;margin:2px 3px 2px 0;border-radius:999px;font-size:12px;font-weight:600;background:#eef1f7;color:#48566b}.t-sol{background:#fde3a4;color:#5c3f05}.t-met{background:#fde7ea;color:#8c2335}.t-pub{background:#e1f5ec;color:#1f6a4b}.t-obj{background:#e6edfd;color:#1f4596}' +
  '.k{font-size:12px;font-weight:700;color:#74819a;text-transform:uppercase;letter-spacing:.06em;margin-top:10px}.muted{color:#74819a;font-size:13px}' +
  'table{width:100%;border-collapse:collapse;background:#fff;border-radius:12px;overflow:hidden;border:1px solid #dce1eb}th,td{padding:10px 12px;text-align:left;vertical-align:top;border-bottom:1px solid #eceff5;font-size:14px}th{background:#f0f2f7;font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:#48566b}td.v{white-space:nowrap;font-weight:700}' +
  '.tl{display:grid;grid-template-columns:repeat(12,1fr);gap:4px 3px;margin:12px 0 16px}.tl span{font-size:11px;color:#74819a;text-align:center}.tl i{font-style:normal;font-size:11px;font-weight:600;padding:3px 6px;border-radius:5px;background:#171e31;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}' +
  '.nums{display:flex;flex-wrap:wrap;gap:26px;margin:8px 0}.nums b{display:block;font-size:24px}.nums span{color:#74819a;font-size:12px}.plano{background:#fff;border:1px solid #dce1eb;border-radius:16px;padding:20px 22px;margin:16px 0;break-inside:avoid-page}' +
  '.nota{margin-top:30px;color:#74819a;font-size:12.5px}.reg{margin:6px 0 0;padding-left:18px}.reg li{margin:3px 0}a{color:#224eae}' +
  '@media print{body{background:#fff}.capa,.tl i,.tag,.cli{-webkit-print-color-adjust:exact;print-color-adjust:exact}@page{size:A4;margin:12mm}h2{break-after:avoid}.card,.plano{break-inside:avoid}}';

export async function material(): Promise<string> {
  const logoCC = await dataUrl(BASE + 'marca/logo-centralcomm.png');
  const logoCli = C.logo ? await dataUrl(C.logo) : '';
  const resumos = S.planos.map((p) => ({ p, r: resumoPlano(p) }));
  const ids: string[] = [];
  resumos.forEach(({ r }) => r.itens.forEach(({ c }) => { if (!ids.includes(c.id)) ids.push(c.id); }));
  const camps = ids.map((id) => camp(id)).filter((c): c is Campanha => !!c).sort((a, b) => a.start - b.start);
  const regs = S.material.registros !== false, antes = S.material.anteriores !== false;
  const nomeSol = (id: string) => sol(id)?.nome ?? id;
  const pubNome = (id: string) => seg(id)?.title ?? id;
  const linhaTempo = (itens: { c: Campanha }[]) => `<div class="tl">${MES.map((m) => `<span>${m}</span>`).join('')}${itens.map(({ c }) => `<i style="grid-column:${c.start + 1} / ${c.end + 2}">${esc(c.title)}</i>`).join('')}</div>`;
  const objCont: Record<string, number> = {}, pubCont: Record<string, number> = {};
  camps.forEach((c) => { if (c.goal) objCont[c.goal] = (objCont[c.goal] ?? 0) + 1; c.target.forEach((t) => { pubCont[t] = (pubCont[t] ?? 0) + 1; }); });

  const comparativo = '<table><thead><tr><th>Plano</th><th>Campanhas</th><th>Período</th><th>Objetivos</th><th>Soluções</th><th>Verba ilustrativa</th></tr></thead><tbody>' +
    resumos.map(({ p, r }) => {
      const ms = [...r.meses].sort((a, b) => a - b);
      return `<tr><td><b>${esc(p.nome)}</b><br><span class="muted">Cenário ${esc(CENARIOS[p.cenario]?.label ?? '')}</span></td><td>${r.itens.length}</td><td>${ms.length ? MES[ms[0]] + ' a ' + MES[ms[ms.length - 1]] : '-'}</td><td>` +
        [...r.objs].map((o) => `<span class="tag t-obj">${esc(o)}</span>`).join('') + '</td><td>' + [...r.sols].map((s) => `<span class="tag t-sol">${esc(nomeSol(s))}</span>`).join('') + `</td><td class="v">${brl.format(r.total)}</td></tr>`;
    }).join('') + '</tbody></table>';
  const planos = resumos.map(({ p, r }) => `<section class="plano"><h3>${esc(p.nome)}</h3><div class="nums"><div><b>${brl.format(r.total)}</b><span>verba ilustrativa</span></div><div><b>${r.itens.length}</b><span>campanhas</span></div><div><b>${r.objs.size} de ${OBJETIVOS.length}</b><span>objetivos cobertos</span></div><div><b>${r.pubs.size}</b><span>públicos</span></div></div>` +
    linhaTempo(r.itens) +
    '<table><thead><tr><th>Campanha</th><th>Objetivo e KPI</th><th>Soluções e verba</th></tr></thead><tbody>' + r.itens.map(({ c, aloc }) =>
      `<tr><td><b>${esc(c.title)}</b><br><span class="muted">${esc(periodo(c))}</span></td><td>${esc(c.goal || '-')}${c.kpi ? `<br><span class="muted">KPI: ${esc(c.kpi)}</span>` : ''}</td><td>` +
      (aloc.length ? aloc.map((a) => `${esc(nomeSol(a.id))}${sol(a.id)?.grupo === 'Portais e conteúdo' ? ` <span class="muted">(${esc(focoPortal(a.id))})</span>` : ''} · <b>${brl.format(a.valor)}</b>${(c.formatos[a.id] ?? []).length ? `<br><span class="muted">${esc(c.formatos[a.id].join(', '))}</span>` : ''}`).join('<br>') : '<span class="muted">Soluções a definir</span>') + c.channels.filter(([id]) => planoExterno(id)).map(([id]) => `<br>${esc(nomeSol(id))} <span class="muted">(planejado na ${esc(planoExterno(id)!)})</span>`).join('') + '</td></tr>').join('') + '</tbody></table></section>').join('');
  const campanhas = camps.map((c) => {
    const respostas = regs ? [...ETAPAS.filter((e) => (c.answers[e.id] ?? '').trim()).map((e) => `<li><b>${esc(e.titulo)}:</b> ${esc(c.answers[e.id])}</li>`), ...c.respostas.map((r) => `<li><b>${esc(r.pergunta)}</b> ${esc(r.resposta)}</li>`)].join('') : '';
    return `<div class="card"><h3>${esc(c.title)}</h3><div class="muted">${esc(periodo(c))}${c.praca ? ' · ' + esc(pracaLonga(c)) : ''}</div>` +
      (c.goal ? `<div class="k">Objetivo</div><span class="tag t-obj">${esc(c.goal)}</span>` : '') +
      (c.target.length ? '<div class="k">Públicos</div>' + c.target.map((t) => `<span class="tag t-pub">${esc(pubNome(t))}</span>`).join('') : '') +
      (c.sinais.length ? '<div class="k">Dados próprios e remarketing</div>' + c.sinais.map((t) => `<span class="tag t-pub">${esc(sinalNome(t))}</span>`).join('') : '') +
      (c.theme ? `<div class="k">Ideia</div><div>${esc(c.theme)}</div>` : '') +
      (c.channels.length ? '<div class="k">Soluções de mídia</div>' + c.channels.map(([id, t]) => `<span class="tag t-sol" title="${esc(t)}">${esc(nomeSol(id))}${(c.formatos[id] ?? []).length ? ' · ' + esc(c.formatos[id].join(', ')) : ''}</span>`).join('') : '') +
      (c.metricas.length ? '<div class="k">Métricas</div>' + c.metricas.map((m) => `<span class="tag t-met">${esc(m === c.kpi ? '★ ' + m : m)}</span>`).join('') : '') +
      estMaterial(c) +
      (respostas ? `<div class="k">Registros da reunião</div><ul class="reg">${respostas}</ul>` : '') + '</div>';
  }).join('');
  const aprend = antes ? (D.campanhasAnteriores ?? []).map((a) => `<div class="card"><h3>${esc(a.title)}</h3><div class="muted">${esc(a.date)}</div><p>${esc(a.takeaway)}</p><div class="muted">Fonte: ${fonteLink(a.source)}</div></div>`).join('') : '';
  const objs = (D.objetivosNegocio ?? []).map((o) => `<div class="card"><h3>${esc(o.titulo)}</h3><span class="tag t-obj">${esc(o.objetivo)}</span> <span class="muted">${objCont[o.objetivo] ? objCont[o.objetivo] + ' campanha(s)' : 'sem campanha nos planos'}</span>${o.nota ? `<p class="muted">${esc(o.nota)}</p>` : ''}</div>`).join('');
  const pubs = (D.publicos ?? []).filter((p) => pubCont[p.id]).sort((a, b) => pubCont[b.id] - pubCont[a.id]).map((p) => `<div class="card"><h3>${esc(p.title)}</h3><span class="tag t-pub">${esc(p.group)}</span> <span class="muted">${pubCont[p.id]} campanha(s)</span><p class="muted">${esc(p.signal)}</p></div>`).join('');
  const prox = S.notas.proximos.trim();
  const hoje = new Date().toLocaleDateString('pt-BR', { day: 'numeric', month: 'long', year: 'numeric' });
  return `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Planejamento de mídia ${ANO} · ${esc(C.nome)} · Centralcomm</title><style>:root{--cli:${esc(C.cor ?? '#2f6fd6')}}${CSS}</style></head><body>` +
    `<header class="capa"><div class="in"><div class="logos"><span class="cc">${logoCC ? `<img src="${logoCC}" alt="">` : ''}centralcomm</span><span style="opacity:.5">×</span><span class="cli">${logoCli ? `<img src="${logoCli}" alt="${esc(C.nome)}">` : esc(C.nome)}</span></div>` +
    `<h1>Planejamento de mídia<span>${esc(C.nome)} ${ANO}</span></h1><p>Resultado do Media Brainstorm de ${esc(hoje)}: campanhas, objetivos, públicos e métricas organizados em ${S.planos.length} ${S.planos.length === 1 ? 'plano possível' : 'planos possíveis'} de mídia.</p></div></header><main>` +
    '<h2>Planos possíveis</h2><p class="sub">Compare investimento, cobertura de objetivos e soluções. Cada plano é um ponto de partida para o planejamento detalhado.</p>' + comparativo + planos +
    '<h2>Campanhas</h2><p class="sub">O que montamos juntos para cada campanha.</p><div class="grid">' + campanhas + '</div>' +
    (objs ? `<h2>Objetivos de negócio</h2><p class="sub">O que o ${esc(C.nome)} precisa mover em ${ANO} e como os planos respondem.</p><div class="grid">${objs}</div>` : '') +
    (pubs ? `<h2>Públicos</h2><p class="sub">Públicos mais presentes nas campanhas dos planos.</p><div class="grid">${pubs}</div>` : '') +
    (aprend ? `<h2>Aprendizados de ${ANO_ANT}</h2><p class="sub">Campanhas anteriores, a partir de fontes públicas.</p><div class="grid">${aprend}</div>` : '') +
    (prox ? `<h2>Apontamentos e próximos passos</h2><div class="card" style="white-space:pre-wrap">${esc(prox)}</div>` : '') +
    '<p class="nota">Valores de verba ilustrativos, para comparar cenários. A distribuição segue a prioridade das soluções em cada campanha e depende de cotação, disponibilidade e aprovação. Material preparado pela Centralcomm.</p></main></body></html>';
}

export async function baixarMaterial(abrir: boolean): Promise<void> {
  const html = await material();
  const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
  if (abrir) {
    if (!window.open(url, '_blank')) avisar('O navegador bloqueou a nova aba. Use “Baixar material”.');
  } else {
    const a = document.createElement('a');
    a.href = url;
    a.download = `planejamento-midia-${C.id}-${ANO}.html`;
    a.click();
    avisar('Material baixado. Abra no navegador e use Imprimir → Salvar como PDF.');
  }
  window.setTimeout(() => URL.revokeObjectURL(url), 60000);
}

export function resumo(): void {
  const el = $('#resumo');
  if (!el) return;
  const lin = (k: string, v?: string) => (v ? `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>` : '');
  const cs = ordenadas();
  el.innerHTML = `<header><div><h1>Media Brainstorm · ${esc(C.nome)} ${ANO}</h1><p>Resumo da reunião · ${new Date().toLocaleDateString('pt-BR')}</p></div><img src="${BASE}marca/logo-centralcomm.png" alt="Centralcomm"></header>` +
    `<h2>Campanhas (${cs.length})</h2>` + cs.map((c) => {
      const pend = ETAPAS.filter((e) => !etapaFeita(c, e.id)).map((e) => e.titulo);
      const aloc = alocacao(c);
      return `<article><h3>${esc(c.title)} · ${esc(periodo(c))}</h3><dl>` +
        lin('Objetivo', c.goal) + lin('Produto', c.product) + lin('KPI', c.kpi) +
        lin('Públicos', c.target.map((id) => seg(id)?.title).filter(Boolean).join(', ')) + lin('Praça', pracaLonga(c)) +
        lin('Dados próprios e remarketing', c.sinais.map(sinalNome).join(', ')) + lin('Ideia', c.theme) + lin('Observações', c.answers.geral) + lin('Métricas', c.metricas.join(', ')) +
        lin('Soluções', c.channels.map(([id, t]) => (sol(id) ? sol(id)!.nome + (t ? ` (${t})` : '') : '')).filter(Boolean).join('; ')) +
        lin('Verba ilustrativa', c.verbaDefinida && aloc.length ? brl.format(c.budget.amount) + ': ' + aloc.map((a) => sol(a.id)!.nome + ' ' + brl.format(a.valor)).join(', ') : '') +
        ETAPAS.map((e) => lin('Resposta · ' + e.titulo, c.answers[e.id])).join('') + c.respostas.map((r) => lin(r.pergunta, r.resposta)).join('') + lin('Formatos', c.channels.filter(([id]) => (c.formatos[id] ?? []).length).map(([id]) => (sol(id)?.nome ?? id) + ': ' + c.formatos[id].join(', ')).join('; ')) + lin('Em aberto', pend.join(', ')) + '</dl></article>';
    }).join('') +
    (S.notas.publico ? `<h2>Público</h2><p>${esc(S.notas.publico)}</p>` : '') +
    (S.notas.objetivos ? `<h2>Objetivos de negócio</h2><p>${esc(S.notas.objetivos)}</p>` : '');
  document.body.classList.add('imprimindo');
  const fim = () => { document.body.classList.remove('imprimindo'); window.removeEventListener('afterprint', fim); };
  window.addEventListener('afterprint', fim);
  window.print();
}

export function exportar(): void {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(exportavel(), null, 2)], { type: 'application/json' }));
  a.download = `brainstorm-${C.id}-${ANO}-${new Date().toISOString().slice(0, 10)}.json`;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
export function importar(file: File, depois: () => void): void {
  const r = new FileReader();
  r.onload = () => {
    try {
      const s = JSON.parse(String(r.result)) as Estado & { cliente?: string };
      if (s.v !== 1 || !Array.isArray(s.campanhas)) throw new Error('formato');
      if (s.cliente && s.cliente !== C.id) throw new Error('outro cliente (' + s.cliente + ')');
      substituir(s);
      depois();
      avisar('Quadro importado.');
    } catch (e) { avisar('Arquivo não reconhecido: ' + (e as Error).message); }
  };
  r.readAsText(file);
}

function estMaterial(c: Campanha): string {
  const e = estimar(c);
  if (!e) return '';
  return `<div class="k">Estimativa (faixa provável, benchmarks de mercado)</div><div>${faixaNum(e.impressoes)} impressões · ${faixaNum(e.alcance)} pessoas · ${faixaNum(e.cliques)} cliques · CPM ${faixaReais(e.cpm)} · CTR ${faixaPct(e.ctr)}` +
    (e.resultado[1] >= 1 ? ` · ${faixaNum(e.resultado)} ${esc(e.resultadoNome)}` : '') + '</div>' +
    (e.aCotar.length ? `<div class="muted">Sem benchmark, a cotar: ${e.aCotar.map((id) => esc(sol(id)?.nome ?? id)).join(', ')}.</div>` : '');
}
