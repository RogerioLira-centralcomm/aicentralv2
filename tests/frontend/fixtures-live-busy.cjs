// A busy hour of a simulated school site for the Ao vivo screen: visits spread over a four-stage flow, some of them
// clicking WhatsApp or finishing the sign-up. `convertAt` (seconds from now) places two more: a form and a WhatsApp click.
const PAGES = [['/', 'Início'], ['/unidades', 'Unidades'], ['/medio', 'Ensino médio'], ['/valores', 'Valores e bolsas'], ['/matricula', 'Matrícula']];
const ORIGINS = [['google', 'Google Ads'], ['meta', 'Meta Ads'], ['organic', 'Busca orgânica'], ['direct', 'Acesso direto']];
const FLOW = {id: 'f', name: 'Colégio de nome bem comprido — Matrículas 2027 abertas', nodes: [
  {id: 'a', type: 'page', kind: 'page.landing', stage: 'entry', title: 'Início', path: '/', isEntry: true},
  {id: 'b', type: 'page', kind: 'page.offer', stage: 'exploration', title: 'Unidades', path: '/unidades'},
  {id: 'c', type: 'page', kind: 'page.offer', stage: 'exploration', title: 'Ensino médio', path: '/medio'},
  {id: 'd', type: 'page', kind: 'page.offer', stage: 'intent', title: 'Valores e bolsas', path: '/valores'},
  {id: 'e', type: 'page', kind: 'page.form', stage: 'intent', title: 'Matrícula', path: '/matricula'},
  {id: 'w', type: 'whatsapp', kind: 'goal.whatsapp', stage: 'intent', title: 'WhatsApp'},
  {id: 'g', type: 'form', kind: 'goal.form', stage: 'conversion', title: 'Inscrição enviada'}],
  edges: [['a', 'b'], ['a', 'c'], ['b', 'd'], ['c', 'd'], ['d', 'e'], ['d', 'w'], ['e', 'g']].map(([from, to]) => ({from, to}))};

function busyLive({now = Date.now(), convertAt = null} = {}) {
  const iso = seconds => new Date(now - seconds * 1000).toISOString();
  const visit = (n, start, depth, signal, gap = 14) => {
    const [origin, label] = ORIGINS[n % 4];
    const steps = PAGES.slice(0, depth).map(([path], i) => ({kind: 'page_view', path, at: iso(start - i * gap), scroll: 60, clicks: []}));
    const last = start - (depth - 1) * gap;
    if (signal) steps.push({kind: signal, path: PAGES[depth - 1][0], at: iso(last - 6), signal});
    return {session_id: `${String(n).padStart(8, '0')}-0000-4000-8000-000000000000`, origin, origin_label: label, campaign: 'Matrículas 2027',
      device: {os: n % 3 ? 'Android' : 'Windows', browser: 'Chrome', width: n % 3 ? 390 : 1440}, remarketing: n % 5 === 0,
      started_at: iso(start), last_seen_at: steps.at(-1).at, active: true, current_path: '/', returning: null, steps};
  };
  const sessions = [];
  for (let n = 0; n < 26; n += 1) {
    const depth = 1 + (n * 7) % 5;
    sessions.push(visit(n, 30 + (n * 13) % 50 + (depth - 1) * 14, depth, n % 9 === 0 ? 'whatsapp' : ''));
  }
  for (let n = 26; n < 90; n += 1) sessions.push(visit(n, 200 + n * 34, 1 + (n * 3) % 5, n % 11 === 0 ? 'form' : n % 6 === 0 ? 'whatsapp' : ''));
  if (convertAt !== null) {
    sessions.push(visit(500, 62 - convertAt, 5, 'form', 14));       // the form is sent `convertAt` seconds from now
    sessions.push(visit(501, 48 - convertAt - 4, 4, 'whatsapp', 14));
  }
  return {generated_at: iso(0), window_start: iso(3600), window_end: iso(0), window_label: 'Última hora', site: {id: 's-1', host: 'escola.com.br'},
    pages: Object.fromEntries(PAGES.map(([path, title]) => [path, {title}])), truncated: false, sessions};
}
module.exports = {busyLive, FLOW};
