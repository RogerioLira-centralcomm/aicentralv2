// The stages of the 3D funnel of Ao vivo. Run with: node --test tests/frontend/reports-live-funnel.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import {buildFunnel, intentPages, placeAt, stageWidth, strips, visitStage, windowVisits} from '../../frontend/reports-v1/hubs/journey/liveFunnel.js';
import {LEAST, WIDEST} from '../../frontend/reports-v1/hubs/journey/liveStage.js';

const view = (path, extra = {}) => ({kind: 'page_view', path, ...extra});
const stage = (steps, intent) => visitStage({steps}, intent).reach;

test('each visit stops in the furthest stage it reached', () => {
  assert.equal(stage([view('/')]), 0);
  assert.equal(stage([view('/', {scroll: 49})]), 0);
  assert.equal(stage([view('/', {scroll: 50})]), 1);
  assert.equal(stage([view('/', {clicks: ['Saiba mais']})]), 1);
  assert.equal(stage([view('/'), view('/sobre')]), 1);
  assert.equal(stage([view('/a'), view('/A/')]), 0, 'a mesma página não é outra página');
  assert.equal(stage([view('/'), {kind: 'custom_event', path: '/'}]), 0, 'evento do site não é interesse');
  assert.equal(stage([view('/'), {kind: 'outbound_click', path: '/'}]), 1);
  assert.equal(stage([view('/contato')]), 2);
  assert.equal(stage([view('/curso/inscricao-2027/')]), 2);
  assert.equal(stage([view('/contato/trabalhe-conosco')]), 0, 'quem procura emprego não é cliente');
  assert.equal(stage([view('/matricula/vagas-abertas')]), 2, 'vaga de matrícula não é emprego');
  ['/cadastro-de-curriculo', '/cadastre-seu-curriculo', '/contato/vagas', '/contato/envie-seu-curriculo'].forEach(path => assert.equal(stage([view(path)]), 0, path));
  assert.equal(stage([view('/proposta-pedagogica')]), 0);
  assert.equal(stage([view('/agenda')]), 0, 'agenda de eventos não é agendamento');
  assert.equal(stage([view('/agendar-visita')]), 2);
  assert.equal(stage([view('/cartoes')]), 0, 'cartões não é carrinho');
  assert.equal(stage([view('/anuncie-na-netflix')]), 0);
  assert.equal(stage([view('/planos')], new Set(['/planos'])), 2, 'a página de intenção do fluxo conta');
  assert.equal(stage([view('/'), {kind: 'whatsapp_click', path: '/', signal: 'whatsapp'}]), 3);
  assert.equal(stage([]), 0);
});

test('only the pages of the site in flows someone built are intent pages', () => {
  const node = (path, more = {}) => ({type: 'page', stage: 'intent', path, ...more});
  const found = intentPages([{observed: false, nodes: [node('/Planos/'), node('/fora', {host: 'outro.com'}), node('/x', {stage: 'entry'}), node('/dentro', {host: 'www.site.com'})]},
    {observed: true, nodes: [node('/chute')]}], 'site.com');
  assert.deepEqual([...found], ['/planos', '/dentro']);
  assert.equal(intentPages(undefined, 'site.com').size, 0);
});

const visit = (steps, more = {}) => ({origin: 'Acesso direto', active: false, start: 0, end: 10000, ...visitStage({steps}), ...more});

test('the stages only narrow, and everyone who left or stayed is accounted for', () => {
  const visits = [visit([view('/')]), visit([view('/')], {origin: 'Meta Ads'}), visit([view('/')], {active: true}),
    visit([view('/', {scroll: 80})]), visit([view('/contato')]), visit([view('/'), {kind: 'form_submit', path: '/', signal: 'form'}, {kind: 'conversion', path: '/', signal: 'conversion'}])];
  const {stages, total, order} = buildFunnel(visits);
  assert.equal(total, 6);
  assert.deepEqual(stages.map(item => item.count), [6, 3, 2, 1]);
  assert.deepEqual(stages.map(item => item.stopped), [2, 1, 1, 0]);
  stages.slice(0, 3).forEach((item, index) => assert.equal(item.stopped + item.here + stages[index + 1].count, item.count));
  assert.deepEqual(order, ['Acesso direto', 'Meta Ads']);
  assert.deepEqual(stages[3].items, [['conversion', 1], ['form', 1]]);
  assert.deepEqual(stages[2].items, [['/contato', 1]]);
  assert.deepEqual(stages.map(item => item.skipped), [0, 1, 1, 0], 'quem pulou o que define a etapa');
  assert.equal(stages[1].kept, 50);
  const parts = strips(stages[0], order, 12);
  assert.deepEqual(parts.map(item => item.to - item.from), [10, 2]);
  const empty = buildFunnel([]);
  assert.deepEqual(empty.stages.map(item => [item.count, item.kept]), [[0, null], [0, null], [0, null], [0, null]]);
});

test('the board is a funnel whatever the numbers, and more visits are always wider', () => {
  const widths = (...counts) => counts.map((count, index) => stageWidth(count, counts[0], WIDEST, LEAST[index]));
  assert.deepEqual(widths(2, 0, 0, 0), LEAST, 'ninguém passou da chegada');
  assert.deepEqual(widths(0, 0, 0, 0), LEAST, 'sem visitas');
  assert.deepEqual(widths(5, 5, 5, 5), [WIDEST, WIDEST, WIDEST, WIDEST], 'todos converteram');
  [[2, 0, 0, 0], [223, 45, 23, 0], [100, 1, 1, 1]].forEach(counts => widths(...counts).slice(1).forEach((width, index) => assert.ok(width < widths(...counts)[index])));
  assert.ok(stageWidth(1, 223, WIDEST, LEAST[1]) > stageWidth(0, 223, WIDEST, LEAST[1]));
});

test('the replay crosses the stages in order; who converted does not walk out', () => {
  const buyer = {reach: 3, active: false, start: 0, end: 1000}, passer = {reach: 0, active: false, start: 0, end: 0};
  assert.deepEqual([0, 250, 500, 999, 1000].map(at => placeAt(buyer, at, false).stage), [0, 1, 2, 3, 3]);
  assert.equal(placeAt(buyer, -1, false), null);
  assert.deepEqual(placeAt(passer, 100, false, 1000), {stage: 0, leaving: false});
  assert.deepEqual(placeAt(passer, 700, false, 1000), {stage: 0, leaving: true});
  assert.equal(placeAt(passer, 1100, false, 1000), null);
  assert.deepEqual(placeAt({...buyer, end: 1000}, 1100, false, 1000), {stage: 3, leaving: false});
  assert.deepEqual(placeAt({...passer, active: true}, 5, true), {stage: 0, leaving: false});
  assert.equal(placeAt(passer, 6 * 60000, true), null);
});

test('the funnel of the window follows the same rule as the visits of the list', () => {
  const window = {paths: ['/', '/planos', '/contato'], origins: {meta: 'Meta Ads'}, visits: [
    [3, 'meta', 0, [[0, 0]], []], [2, 'meta', 1, [[0, 1]], []], [1, 'meta', 0, [[0, 0], [1, 0], [0, 0]], []],
    [1, 'meta', 0, [[0, 0], [2, 0]], [['whatsapp_click', 2, 'whatsapp']]]]};
  const {stages, order} = buildFunnel(windowVisits(window, new Set(['/planos'])));
  assert.deepEqual(stages.map(stage => stage.count), [7, 4, 2, 1]);
  assert.deepEqual([stages[0].stopped, stages[1].here, stages[2].stops], [3, 2, [['/', 1]]]);
  assert.deepEqual(order, ['Meta Ads']);
});
