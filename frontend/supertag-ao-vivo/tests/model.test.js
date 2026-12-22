import { test } from "node:test";
import assert from "node:assert/strict";
import { ACTIVE_SECONDS, at, buildModel, indexer, pageKey, pageName } from "../src/model.js";

const T0 = Date.parse("2026-12-19T14:00:00Z") / 1000;
const iso = (s) => new Date((T0 + s) * 1000).toISOString();
const visit = (id, origin, steps, extra = {}) => ({
  session_id: id, origin, origin_label: { google: "Google Ads", meta: "Meta Ads", direct: "Direto" }[origin],
  started_at: iso(steps[0][1]), last_seen_at: iso(steps.at(-1)[1]), device: { os: "iOS", browser: "Safari" },
  steps: steps.map(([path, s, signal]) =>
    signal ? { kind: "whatsapp_click", path, at: iso(s), signal } : { kind: "page_view", path, at: iso(s) }),
  ...extra,
});
const data = {
  site: { id: "s1", host: "rede.com" },
  pages: { "/cbm": { title: "Matrículas Abertas | Rede" } },
  sessions: [
    visit("aaaa-1", "google", [["/cbm", 0], ["/unidades/", 10], ["/unidades", 20, "whatsapp"]]),
    visit("bbbb-2", "meta", [["/cbm", 5], ["/unidades", 15]], { returning: { visits: 1 } }),
    visit("cccc-3", "direct", [["/cbm", 100]]),
  ],
};

test("pages, results and origins come from the reading", () => {
  const { site, sessions, sources } = buildModel(data, { t0: T0, index: indexer() });
  assert.deepEqual(site.nodes.map((n) => n.id), ["/cbm", "/unidades", "chat"]);
  assert.equal(site.nodes[0].name, "Matrículas Abertas");
  assert.equal(site.outcomes.chat.type, "Conversão");
  assert.equal(site.outcomes.chat.page, "/unidades");
  assert.deepEqual(sources.map((s) => s.badge), ["D", "G", "M"]);
  assert.equal(sessions[1].returning, true);
  assert.equal(sessions[0].events.at(-1).node.id, "chat");
  assert.deepEqual(site.journeys, [["/cbm", "/unidades"], ["/cbm", "/unidades", "chat"]]);
  assert.deepEqual(site.funnels[0].steps, ["/cbm", "/unidades", "chat"]);
});

test("a visit is online until 90 s after its last step, then it has left", () => {
  const { sessions } = buildModel(data, { t0: T0, index: indexer() });
  assert.deepEqual(at(sessions, 12).map((s) => s.key), ["aaaa-1", "bbbb-2"]);
  const first = at(sessions, 12)[0];
  assert.equal(first.visits, 2);
  assert.equal(first.outcomes.length, 0);       // the WhatsApp click comes at second 20
  assert.equal(at(sessions, 25)[0].marker.id, "chat");
  assert.deepEqual(at(sessions, 20 + ACTIVE_SECONDS + 1, true).map((s) => s.key), ["aaaa-1", "bbbb-2"]);
  assert.equal(at(sessions, 20 + ACTIVE_SECONDS + 1, true)[0].end, 20 + ACTIVE_SECONDS);
});

test("avatars keep their number between readings", () => {
  const index = indexer();
  const one = buildModel(data, { t0: T0, index }).sessions.map((s) => s.i);
  const two = buildModel({ ...data, sessions: [...data.sessions].reverse() }, { t0: T0, index }).sessions.map((s) => s.i);
  assert.deepEqual(two, [...one].reverse());
});

test("beyond the busiest pages, visits share Outras páginas", () => {
  const many = Array.from({ length: 10 }, (_, i) => visit(`p${i}`, "direct", [[`/pagina-${i}`, i]]));
  const { site, sessions } = buildModel({ sessions: many }, { t0: T0, index: indexer() });
  assert.equal(site.nodes.filter((n) => n.type === "Página").length, 9);
  assert.equal(sessions.filter((s) => s.events[0].node.id === "other").length, 2);
});

test("two origins outside the list keep separate nodes", () => {
  const a = visit("u1", "chatgpt", [["/cbm", 0]], { origin_label: "ChatGPT" });
  const b = visit("u2", "bing", [["/cbm", 1]], { origin_label: "Bing" });
  const { sessions, sources } = buildModel({ sessions: [a, b] }, { t0: T0, index: indexer() });
  assert.notEqual(sessions[0].badge, sessions[1].badge);
  assert.equal(sources.length, 2);
  assert.equal(sessions[0].letter, "Ch");
});

test("an empty reading draws nothing", () => {
  const { site, sessions } = buildModel({ sessions: [] }, { t0: T0, index: indexer() });
  assert.deepEqual([site.nodes, sessions, site.funnels], [[], [], []]);
});

test("pages that share a title are named by their address", () => {
  const twin = { "/a/sobre": { title: "Rede | Rede" }, "/b/contato": { title: "Rede | Rede" } };
  const { site } = buildModel(
    { pages: twin, sessions: [visit("t1", "direct", [["/a/sobre", 0], ["/b/contato", 5]])] },
    { t0: T0, index: indexer() },
  );
  assert.deepEqual(site.nodes.map((n) => n.name), ["Rede · Sobre", "Rede · Contato"]);
});

test("steps are whole seconds, so lanes and 'agora' compare the same numbers", () => {
  const odd = visit("w1", "direct", [["/cbm", 1.4], ["/unidades", 2.6]]);
  const { sessions } = buildModel({ sessions: [odd] }, { t0: T0 + 0.25, index: indexer() });
  assert.ok(sessions[0].events.every((e) => Number.isInteger(e.at)));
});

test("page names", () => {
  assert.equal(pageKey("/CBM/?x=1"), "/cbm");
  assert.equal(pageName("/processo-seletivo"), "Processo seletivo");
  assert.equal(pageName("/"), "Página inicial");
});
