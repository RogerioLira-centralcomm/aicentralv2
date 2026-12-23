// How the 3D scene of Ao vivo adapts to the computer. Run with: node --test tests/frontend/reports-live-quality.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import {LEVELS, Pace, firstLevel} from '../../frontend/reports-v1/hubs/journey/liveQuality.js';

const run = (pace, ms, times) => { const seen = []; for (let index = 0; index < times; index += 1) if (pace.tick(ms)) seen.push(pace.level); return seen; };

test('starts by what the computer says about itself', () => {
  assert.equal(firstLevel({sharp: 2}), 0);
  assert.equal(firstLevel({sharp: 1}), 2);
  assert.equal(firstLevel({sharp: 2, cores: 4}), 2);
  assert.equal(firstLevel({sharp: 1, cores: 2}), 3);
  assert.equal(firstLevel({sharp: 1, software: true}), 4);
  assert.equal(firstLevel({sharp: 2, learned: 5}), 5, 'o que esta aba já aprendeu');
});

test('a slow computer goes lighter, even when every refresh takes most of a second', () => {
  assert.deepEqual(run(new Pace(2), 40, 45), [3]);
  assert.deepEqual(run(new Pace(2), 700, 5), [4], 'muito lento: dois níveis de uma vez');
  const last = new Pace(LEVELS.length - 1);
  assert.deepEqual(run(last, 700, 50), [], 'não passa do último nível');
});

test('a screen that refreshes 30 times a second is not a slow computer', () => {
  const pace = new Pace(0);
  assert.deepEqual(run(pace, 33.3, 3000), [1, 2, 0], 'desenhar menos não ajudou: volta à nitidez de antes e fica');
  assert.deepEqual(run(pace, 80, 20), [1], 'mas uma lentidão de verdade ainda conta');
  assert.equal(run(new Pace(0), 120, 200).at(-1), LEVELS.length - 1, 'lento de verdade continua descendo');
});

test('one long pause is not a slow computer', () => {
  const pace = new Pace(0);
  assert.deepEqual([...run(pace, 16, 10), ...run(pace, 900, 1), ...run(pace, 16, 200)], []);
});

test('on time for a while it tries a sharper level, only once', () => {
  const pace = new Pace(4, 2);
  assert.deepEqual(run(pace, 16, 1400), [3]);
  assert.deepEqual(run(pace, 40, 45), [4]);
  assert.deepEqual(run(pace, 16, 5000), [], 'não fica indo e voltando');
  assert.deepEqual(run(new Pace(2, 2), 16, 3000), [], 'nem passa da nitidez da tela');
});
