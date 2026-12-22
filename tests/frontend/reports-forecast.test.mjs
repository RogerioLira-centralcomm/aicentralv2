import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {adsEstimate, conversionScore, mobileScore, originsScore, polygon, simulate, simulatedRadar} from '../../frontend/reports-v1/hubs/journey/forecastMath.js';

const shared = JSON.parse(readFileSync(new URL('../fixtures/forecast_simulation.json', import.meta.url)));
const near = (value, expected) => assert.ok(Math.abs(value - expected) < 0.011, `${value} ≠ ${expected}`);

test('simulates exactly like the server', () => {
  for (const {expected, ...options} of shared.cases) {
    const got = simulate(shared.origins, shared.gap, options);
    near(got.visits, expected.visits); near(got.conversions, expected.conversions);
  }
});

test('scores exactly like the server', () => {
  shared.scores.conversion.forEach(([rate, score]) => assert.equal(conversionScore(rate, shared.scale), score));
  assert.equal(mobileScore(shared.gap), shared.scores.mobile);
  assert.equal(originsScore({a: 64, b: 28, c: 8}), shared.scores.origins);
  assert.equal(originsScore({}), null);
});

test('closing the whole gap reaches 100 and an axis without data stays without data', () => {
  assert.equal(mobileScore(shared.gap, 1), 100);
  const result = {radar: [{key: 'conversion', score: 82}, {key: 'mobile', score: 56}, {key: 'speed', score: null}, {key: 'navigation', score: 30}, {key: 'origins', score: 34}],
    now: {rate: 10.97}, scale: shared.scale, gap: shared.gap, origins: [{key: 'google', conversions: 1000}, {key: 'meta', conversions: 400}]};
  const base = simulate(shared.origins, shared.gap);
  const same = simulatedRadar(result, base, base);
  assert.equal(same.conversion, 82); assert.equal(same.speed, null); assert.equal(same.navigation, 30);
  const better = simulatedRadar(result, base, simulate(shared.origins, shared.gap, {closed: .5}), {closed: .5});
  assert.ok(better.conversion > 82 && better.mobile > 56);
  assert.equal(polygon(same, ['conversion', 'mobile', 'speed', 'navigation', 'origins'], 100, 100).length, 4);
});

test('ads need a budget and a cost per click', () => {
  assert.equal(adsEstimate({daily: 40, cpc: 0, rate: 5}), null);
  assert.deepEqual(adsEstimate({daily: 40, cpc: 4, rate: 5}), {cost: 1200, clicks: 300, conversions: 15, costPerConversion: 80});
  assert.equal(adsEstimate({daily: 40, cpc: 4, rate: 0}).costPerConversion, null);
});
