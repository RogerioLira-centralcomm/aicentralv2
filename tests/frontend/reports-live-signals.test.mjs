import assert from 'node:assert/strict';
import test from 'node:test';
import {firstPageOutcome, signalSteps, visitSummary} from '../../frontend/reports-v1/hubs/journey/liveSignals.js';

const view = path => ({kind: 'page_view', path});
const visit = (steps, extra = {}) => ({session_id: 's', active: false, pages: steps.filter(step => step.kind === 'page_view').length, steps, ...extra});
const key = path => path.replace(/\/$/, '');

test('a visit that left through a link or a contact did not stop on the first page', () => {
  const people = [
    visit([view('/cbm')]), visit([view('/cbm/')]),
    visit([view('/cbm'), {kind: 'outbound_click', signal: 'signup'}]), visit([view('/cbm'), {kind: 'outbound_click'}]),
    visit([view('/cbm'), {kind: 'whatsapp_click', signal: 'whatsapp'}]), visit([view('/cbm'), view('/cbm/ensino')]),
  ];
  assert.deepEqual(firstPageOutcome(people, key), {path: '/cbm', total: 6, stopped: 2, inside: 1, outside: 3});
});

test('people still online and small bases are left out', () => {
  const online = Array.from({length: 9}, () => visit([view('/cbm')], {active: true}));
  assert.equal(firstPageOutcome(online, key), null);
  assert.equal(firstPageOutcome([...online, visit([view('/cbm')])], key), null);
  assert.equal(firstPageOutcome([], key), null);
});

test('a result keeps its key when older steps are dropped from the visit', () => {
  const step = {signal: 'form', at: '2026-12-21T10:00:00Z'};
  assert.equal(signalSteps({session_id: 'a', steps: [view('/'), step]})[0].key, signalSteps({session_id: 'a', steps: [step]})[0].key);
});

test('results of the same instant have different keys', () => {
  const at = '2026-12-21T10:00:00Z', step = {signal: 'conversion', event_name: 'lead', at};
  const keys = signalSteps({session_id: 'a', steps: [step, {...step, event_name: 'matricula'}, {...step}]}).map(item => item.key);
  assert.equal(new Set(keys).size, 3);
});

test('the same page loaded again is not another page', () => {
  const back = () => visit([view('/cbm'), {kind: 'whatsapp_click', signal: 'whatsapp'}, view('/cbm/')]);
  const outcome = firstPageOutcome([back(), back(), back(), back(), visit([view('/cbm')])], key);
  assert.deepEqual([outcome.inside, outcome.outside, outcome.stopped], [0, 4, 1]);
});

test('the summary skips what was not measured', () => {
  assert.equal(visitSummary({pages: 1, engaged_seconds: 0, max_scroll: null}, String), '1 página');
  assert.equal(visitSummary({pages: 2, engaged_seconds: 40, max_scroll: 50}, value => `${value} s`), '2 páginas · 40 s · rolou 50%');
});
