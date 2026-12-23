import assert from 'node:assert/strict';
import test from 'node:test';
import {average, comparable} from '../../frontend/reports-v1/hubs/overview/weeks.js';

const weeks = (...sessions) => Object.fromEntries(sessions.map((count, index) => [`week${index + 1}`, {sessions: count, cost: count ? 2 * count : null}]));

test('the four weeks before the last one are the base', () => {
  const data = weeks(100, 80, 60, 40, 20, 10);
  const keys = comparable(data, 'sessions');
  assert.deepEqual(keys, ['week2', 'week3', 'week4', 'week5']);
  assert.deepEqual(average(data, keys), {sessions: 50, cost: 100});
});
test('the week the site started is partial and stays out', () => {
  assert.deepEqual(comparable(weeks(100, 80, 60, 5, 0, 0), 'sessions'), ['week2', 'week3']);
  assert.deepEqual(comparable(weeks(100, 5, 0, 0, 0, 0), 'sessions'), []);
  assert.deepEqual(comparable(weeks(100, 80, 60, 40, 20, 0), 'sessions'), ['week2', 'week3', 'week4']);
});
test('nothing to average, and a cost some week does not have', () => {
  assert.equal(average(weeks(1), []), null);
  assert.deepEqual(comparable(null, 'sessions'), []);
  assert.equal(average({week2: {cost: 4}, week3: {cost: null}}, ['week2', 'week3']).cost, null);
});
