import assert from 'node:assert/strict';
import test from 'node:test';
import {effectiveSite, narrowData} from '../../frontend/reports-v1/shell/siteScope.js';

const sites = [{id: 'a', customer_id: 1}, {id: 'b', customer_id: 1}, {id: 'c', customer_id: 2}];
const data = {
  accounts: [{id: 9, customer_id: null, account_kind: 'manager', site_ids: []}, {id: 10, customer_id: 1, parent_account_id: 9, site_ids: ['a']}, {id: 11, customer_id: 1, site_ids: []}, {id: 20, customer_id: 2, site_ids: ['c']}],
  campaigns: [{id: 1, customer_id: 1, site_ids: ['a']}, {id: 2, customer_id: 1, site_ids: ['b']}, {id: 3, customer_id: 1, site_ids: []}, {id: 4, customer_id: 2, site_ids: []}],
  reports: [{id: 1, customer_id: 1, site_ids: ['a']}, {id: 2, customer_id: 1, site_ids: ['b']}, {id: 3, customer_id: 1, site_ids: []}, {id: 4, customer_id: 2, site_ids: ['c']}, {id: 5, customer_id: null, site_ids: []},
    {id: 6, customer_id: null, flow_id: 'f', site_ids: ['x']}, {id: 7, customer_id: null, media_campaign_id: 9, site_ids: []}],   // no client, but about a flow or campaign
};
const ids = list => list.map(item => item.id);

test('a site only counts with its own client', () => {
  assert.equal(effectiveSite({customer: '1', site: 'a', sites}), 'a');
  assert.equal(effectiveSite({customer: '2', site: 'a', sites}), '');
  assert.equal(effectiveSite({customer: '', site: 'a', sites}), '');
});

test('the site cuts campaigns and lists the ones without a site apart', () => {
  const cut = narrowData(data, {customer: '1', site: 'a'});
  assert.deepEqual(ids(cut.campaigns), [1]);
  assert.deepEqual(ids(cut.unlinkedCampaigns), [3]);
  assert.deepEqual(ids(cut.accounts), [9, 10, 11]);
  assert.deepEqual(ids(cut.reports), [1, 3, 5]);
});

test("another client's unlinked campaign never shows", () => {
  const cut = narrowData(data, {customer: '2', site: 'c'});
  assert.deepEqual([ids(cut.campaigns), ids(cut.unlinkedCampaigns), ids(cut.accounts), ids(cut.reports)], [[], [4], [20], [4, 5]]);
});

test('a client with no site keeps everything of its own; no client keeps everything', () => {
  assert.deepEqual(ids(narrowData(data, {customer: '1', site: ''}).campaigns), [1, 2, 3]);
  assert.equal(narrowData(data, {customer: '', site: ''}).campaigns.length, 4);
});
