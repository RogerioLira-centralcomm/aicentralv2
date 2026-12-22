import assert from 'node:assert/strict';
import test from 'node:test';
import {countdown, siteStart} from '../../frontend/reports-v1/siteStart.js';

const GROUPS = [['', [['overview'], ['alerts']]], ['Jornadas', [['flows'], ['live']]], ['Site', [['sites'], ['events']]], ['Mídia', [['media'], ['data-sources']]], ['Configurações', [['accounts'], ['account']]]];
const ids = start => start.groups(GROUPS).flatMap(([, items]) => items.map(([id]) => id));
const collecting = {stage: 'collecting'}, open = {stage: 'first'};
const overview = {page: 'overview'}, live = {page: 'live', scope: 'site'}, media = {page: 'media'}, supertag = {page: 'supertag', scope: 'site'};

test('a new site waits: short menu, no screen about it', () => {
  const start = siteStart({sites: [collecting], listed: true, site: collecting, hasMedia: false});
  assert.deepEqual(ids(start), ['overview', 'sites', 'account']);
  assert.deepEqual([overview, live, media, supertag, {page: 'account'}].map(start.blocks), [true, true, true, false, false]);
});
test('one open site, or media data, keeps the rest of the app', () => {
  const other = siteStart({sites: [collecting, open], listed: true, site: collecting, hasMedia: false});
  assert.equal(ids(other).length, 10); assert.equal(other.blocks(overview), false);
  const paid = siteStart({sites: [collecting], listed: true, site: collecting, hasMedia: true});
  assert.deepEqual(ids(paid), ['overview', 'alerts', 'sites', 'media', 'data-sources', 'accounts', 'account']);
  assert.deepEqual([overview, live, media].map(paid.blocks), [true, true, false]);
  const waiting = {stage: 'installing'};
  assert.equal(siteStart({sites: [waiting], listed: true, site: waiting, hasMedia: true}).blocks(overview), false, 'sem a tag, quem tem mídia segue vendo a mídia');
});
test('without any site the only step is to connect one; an unread list blocks nothing', () => {
  const none = siteStart({sites: [], listed: true, hasMedia: false, manyClients: true});
  assert.deepEqual(ids(none), ['overview', 'sites', 'accounts', 'account']); assert.equal(none.blocks(overview), true);
  assert.equal(siteStart({sites: [], listed: true, hasMedia: true}).blocks(overview), false, 'quem já tem mídia segue vendo a mídia');
  const early = siteStart({sites: [], listed: false, hasMedia: false});
  assert.deepEqual(ids(early), ['overview', 'sites', 'account']); assert.equal(early.blocks(overview), false);
  const failed = siteStart({sites: [], listed: false, failed: true, hasMedia: false});
  assert.equal(ids(failed).length, 10); assert.equal(failed.blocks(overview), false);
});
test('countdown', () => {
  const now = Date.parse('2026-12-22T12:00:00Z');
  assert.equal(countdown('2026-12-23T11:59:58Z', now), '23:59:58');
  assert.equal(countdown('2026-12-22T11:00:00Z', now), '00:00:00');
});
