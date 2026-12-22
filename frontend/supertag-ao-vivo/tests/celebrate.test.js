import { test } from "node:test";
import assert from "node:assert/strict";
import { crossed, latestResult, resultsOf } from "../src/celebrate.js";

const visit = (id, ...outcomes) => ({ id, outcomes: outcomes.map(([type, at]) => ({ at, node: { type, name: type } })) });
const results = resultsOf([
  visit("a", ["Sinal", 10], ["Conversão", 40]),
  visit("b", ["Sinal", 25]),
  visit("c", ["Sinal", 60]),
]);

test("results come oldest first, whatever the visit", () => {
  assert.deepEqual(results.map((item) => [item.session.id, item.at]), [["a", 10], ["b", 25], ["a", 40], ["c", 60]]);
});

test("each result is celebrated once, when the clock goes over it", () => {
  assert.deepEqual(crossed(results, 39, 40, 5).map((item) => item.at), [40]);
  assert.deepEqual(crossed(results, 40, 41, 5), []);
  assert.deepEqual(crossed(results, 9, 26, 20).map((item) => item.at), [10, 25]);
});

test("going back or jumping far celebrates nothing", () => {
  assert.deepEqual(crossed(results, 45, 30, 5), []);
  assert.deepEqual(crossed(results, 0, 50, 5), []);
});

test("the last result is the newest conversion; before any, the newest signal", () => {
  assert.equal(latestResult(results, 5), null);
  assert.equal(latestResult(results, 30).session.id, "b");
  assert.equal(latestResult(results, 70).node.type, "Conversão");
});
