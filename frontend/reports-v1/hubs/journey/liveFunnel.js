// The four stages of the 3D funnel of Ao vivo, read from the visits. Pure functions: no React, no Three.js.

export const STAGES = [
  {id: 'arrived', label: 'Chegaram', rule: 'Todas as visitas, por origem'},
  {id: 'interested', label: 'Se interessaram', rule: 'Rolaram metade da página, clicaram ou abriram outra página'},
  {id: 'intent', label: 'Mostraram intenção', rule: 'Chegaram a uma página de contato, inscrição ou compra'},
  {id: 'converted', label: 'Converteram', rule: 'Fizeram uma conversão'},
];
export const LAST = STAGES.length - 1;
const CONVERSIONS = {conversion: 'Conversão', signup: 'Foi se inscrever', whatsapp: 'WhatsApp', form: 'Formulário', contact: 'Ligação ou e-mail'};
const HALF = 50;
// Steps that are an action of the person, not a page opening nor an event the site fires on its own.
const ACTIONS = new Set(['form_submit', 'whatsapp_click', 'outbound_click', 'contact_click', 'file_download']);
const INTENT = /(^|[/-])(contato|contact|fale-conosco|inscri|inscreva|matricul|cadastr|orcamento|proposta(?!s?-(?:pedagog|educa|curricular))|agend(?:ar|e|amento)|checkout|carrinho|cart(?=[/-]|$)|comprar)/;
// Who looks for a job is not a customer: the same addresses the conversions leave out (JOBS in reports_conversion_panel.py),
// plus sending a CV and the openings under contact. The openings of a school's enrolment (/matricula/vagas) are not jobs.
const JOBS = /(^|\/)(trabalhe-conosco|trabalhe-na-[a-z-]+|carreiras|careers|jobs|vagas-de-emprego|banco-de-talentos)(\/|$)|cadastr[^/]*[/-]curriculos?(?=[/-]|$)|contato\/([^/]*-)?(curriculos?|vagas)(?=[/-]|$)/;

export const pageKey = path => (String(path || '/').split('?')[0].replace(/\/+$/, '') || '/').toLowerCase();
const bareHost = value => String(value || '').toLowerCase().replace(/^www\./, '');

/** Pages the site's own flows draw in the "Intenção" stage; the automatic flow is a guess, so it does not count. */
export function intentPages(flows, siteHost) {
  const found = new Set();
  (flows || []).filter(flow => !flow.observed).forEach(flow => (flow.nodes || []).forEach(node => {
    if (node.type === 'page' && node.stage === 'intent' && node.path && (!node.host || bareHost(node.host) === bareHost(siteHost))) found.add(pageKey(node.path));
  }));
  return found;
}

/** The furthest stage a visit reached and, per stage, the page (or the conversion) that took it there. */
export function visitStage(session, intent = new Set()) {
  const steps = session.steps || [];
  const views = steps.filter(step => step.kind === 'page_view');
  const landing = pageKey((views[0] || steps[0] || {}).path);
  const via = [landing, null, null, null];
  views.forEach(step => {
    const key = pageKey(step.path);
    if (via[1] == null && (key !== landing || (step.scroll || 0) >= HALF || step.clicks?.length)) via[1] = key;
    if (via[2] == null && (intent.has(key) || (INTENT.test(key) && !JOBS.test(key)))) via[2] = key;
  });
  if (via[1] == null) via[1] = steps.filter(step => ACTIONS.has(step.kind)).map(step => pageKey(step.path))[0] ?? null;
  const signals = [...new Set(steps.filter(step => step.signal).map(step => step.signal))];
  via[3] = signals.length ? signals : null;
  const reach = via.reduce((far, value, index) => (value == null ? far : index), 0);
  return {reach, via, last: views.length ? pageKey(views[views.length - 1].path) : landing};
}

/** The visits of the whole window, sent by the server in groups of equal ones, as the ones buildFunnel counts (`times` each). */
export function windowVisits(window, intent = new Set()) {
  return window.visits.map(([times, origin, active, pages, actions]) => {
    const steps = [...pages.map(([path, engaged]) => ({kind: 'page_view', path: window.paths[path], scroll: engaged ? HALF : 0})),
      ...actions.map(([kind, path, signal]) => ({kind, path: window.paths[path], signal}))];
    return {times, origin: window.origins[origin] || origin, source: origin, active: Boolean(active), ...visitStage({steps}, intent)};
  });
}

const ranked = counts => [...counts.entries()].sort((a, b) => b[1] - a[1] || (String(a[0]) < String(b[0]) ? -1 : 1));
const add = (counts, key, times = 1) => counts.set(key, (counts.get(key) || 0) + times);
const sum = visits => visits.reduce((total, visit) => total + (visit.times || 1), 0);

/**
 * The funnel: a visit counts in the stage it reached and in every one before it, so the stages only narrow.
 * `skipped` went further without doing what defines the stage (straight to WhatsApp, for example).
 * `stopped` are the visits that ended in the stage; the ones still online (`here`) may go on.
 */
export function buildFunnel(visits) {
  const total = sum(visits);
  const stages = STAGES.map((stage, index) => {
    const inside = visits.filter(visit => visit.reach >= index);
    const ended = visits.filter(visit => visit.reach === index);
    const stopped = index === LAST ? [] : ended.filter(visit => !visit.active);
    const origins = new Map(), items = new Map(), stops = new Map();
    inside.forEach(visit => {
      add(origins, visit.origin, visit.times);
      if (index === 0) add(items, visit.origin, visit.times);
      else [].concat(visit.via[index] ?? []).forEach(key => add(items, key, visit.times));
    });
    stopped.forEach(visit => add(stops, visit.last, visit.times));
    return {...stage, count: sum(inside), origins, items: ranked(items), stopped: sum(stopped), here: sum(ended) - sum(stopped),
      skipped: index && index < LAST ? sum(inside.filter(visit => visit.via[index] == null)) : 0, stops: ranked(stops)};
  });
  stages.forEach((stage, index) => {stage.kept = index && stages[index - 1].count ? 100 * stage.count / stages[index - 1].count : null;});
  return {total, stages, order: ranked(stages[0].origins).map(([origin]) => origin)};
}

export const conversionLabel = kind => CONVERSIONS[kind] || kind;

/** Width of a stage on the board: it grows with its share of the visits, from `least`, the width it keeps with nobody in it. */
export const stageWidth = (count, total, widest, least) => least + (total ? (widest - least) * count / total : 0);

/** One strip per origin across the stage, in the same order in every stage, filling its width: [{origin, from, to}]. */
export function strips(stage, order, width) {
  let edge = -width / 2;
  return order.map(origin => {
    const from = edge;
    edge += stage.count ? width * (stage.origins.get(origin) || 0) / stage.count : 0;
    return {origin, from, to: edge};
  });
}

/**
 * Where a visit is at `at` (ms): {stage, leaving} or null (not on the board). Live, people stand in the stage they
 * reached and walk out for five minutes. In a replay the visit crosses its stages in order over its own time, stretched
 * to at least `hold` ms so a visit of a few seconds is still seen arriving and leaving.
 */
export function placeAt(visit, at, live, hold = 0) {
  const done = visit.reach === LAST;
  if (live) {
    if (visit.active) return {stage: visit.reach, leaving: false};
    return at - visit.end < 5 * 60000 ? {stage: visit.reach, leaving: true} : null;
  }
  const span = Math.max(visit.end - visit.start, hold * .65, 1);
  if (at < visit.start || at > visit.start + span + hold * .35) return null;
  // Whoever converted stays celebrating in the last stage instead of walking out.
  if (at > visit.start + span) return {stage: visit.reach, leaving: !done};
  return {stage: Math.min(visit.reach, Math.floor(((at - visit.start) / span) * (visit.reach + 1))), leaving: false};
}
