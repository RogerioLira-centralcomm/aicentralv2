import { test } from "node:test";
import assert from "node:assert/strict";
import { flowPlan, followed, happenedOn, reaches } from "../src/flow.js";
import { at, buildModel, indexer } from "../src/model.js";

const T0 = Date.parse("2026-12-19T14:00:00Z") / 1000;
const iso = (s) => new Date((T0 + s) * 1000).toISOString();

// The shape of the Rede Batista flow: sources, entry pages, a page of exploration, an external form and its goal.
const flow = {
  flow: { id: "f1", name: "Matrículas 2027", revision: 26 },
  nodes: [
    { id: "src", type: "source", title: "Meta Ads" },
    { id: "cbm", type: "page", stage: "entry", isEntry: true, title: "Colégio Batista Mineiro", path: "/cbm/", host: "redebatista.com", x: 60, y: -660 },
    { id: "home", type: "page", stage: "entry", isEntry: true, title: "Página inicial", path: "/", host: "redebatista.com", x: 60, y: -100 },
    { id: "inf", type: "page", stage: "exploration", title: "CBM · Ensino Infantil", path: "/cbm/ensino-infantil/", host: "redebatista.com", x: 440, y: -860 },
    { id: "form", type: "form", stage: "intent", title: "Processo seletivo", path: "/", host: "processoseletivo.colegio.redebatista.edu.br" },
    { id: "done", type: "conversion", stage: "conversion", title: "Inscrição no processo seletivo", path: "/", host: "processoseletivo.colegio.redebatista.edu.br" },
  ],
  edges: [
    { from: "src", to: "cbm" },
    { from: "src", to: "home" },
    { from: "cbm", to: "inf" },
    { from: "inf", to: "form" },
    { from: "cbm", to: "form" },
    { from: "form", to: "done" },
  ],
};

test("the plan takes the pages, the entry points and the paths to a goal from the flow", () => {
  const plan = flowPlan(flow, "www.redebatista.com");
  assert.deepEqual([...plan.pageByKey.keys()].sort(), ["/", "/cbm", "/cbm/ensino-infantil"]);
  assert.deepEqual(plan.entry.sort(), ["cbm", "home"]);
  assert.deepEqual(plan.next, { cbm: ["inf"], inf: [], form: [] });
  assert.deepEqual(plan.paths.map((p) => p.steps), [
    ["cbm", "inf", "registration"],
    ["cbm", "registration"],
  ]);
  assert.equal(plan.goals.get("registration").name, "Processo seletivo");
});

test("a site without a flow of its own pages has no plan", () => {
  assert.equal(flowPlan({ nodes: [], edges: [] }, "x.com"), null);
  assert.equal(flowPlan(null, "x.com"), null);
});

const visit = (id, steps) => ({
  session_id: id, origin: "meta", origin_label: "Meta Ads", started_at: iso(steps[0][1]), last_seen_at: iso(steps.at(-1)[1]),
  steps: steps.map(([path, s, signal]) =>
    signal ? { kind: "outbound_click", path, at: iso(s), signal } : { kind: "page_view", path, at: iso(s) }),
});

test("the model draws the flow's pages, even unvisited ones, and ranks its paths by who followed them", () => {
  const data = {
    site: { host: "redebatista.com" },
    sessions: [
      visit("a", [["/cbm/", 0], ["/cbm/ensino-infantil/", 10], ["/cbm/ensino-infantil/", 20, "signup"]]),
      visit("b", [["/cbm/", 2], ["/cbm/", 12, "signup"]]),
      visit("c", [["/cbm/", 3], ["/ajuda", 9]]),
    ],
  };
  const { site, sessions } = buildModel(data, { t0: T0, index: indexer(), flow, site: { domain: "redebatista.com" } });
  assert.deepEqual(site.nodes.filter((n) => n.type === "Página").map((n) => n.name),
    ["CBM · Ensino Infantil", "Colégio Batista Mineiro", "Página inicial", "Outras páginas"]);
  assert.equal(site.outcomes.registration.name, "Processo seletivo");
  assert.equal(site.outcomes.conversion.name, "Inscrição no processo seletivo");
  // Two visits reached "Processo seletivo" from the entry page, one of them through Ensino Infantil.
  // First the whole flow by stage, then its paths page by page.
  assert.deepEqual(site.funnels.map((f) => f.steps), [
    ["stage:entry", "stage:exploration", "stage:conversion"],
    ["cbm", "registration"],
    ["cbm", "inf", "registration"],
  ]);
  assert.equal(site.funnels[0].name, "Matrículas 2027 · todas as etapas");
  assert.equal(site.funnels[2].name, "Colégio Batista Mineiro → CBM · Ensino Infantil → Processo seletivo");
  assert.deepEqual(site.stages.map((s) => s.name), ["Entrada · 2 etapas", "Exploração · 1 etapa", "Conversão · 2 etapas"]);
  assert.deepEqual(site.flow.entry.sort(), ["cbm", "home"]);
  // Going to the sign-up is a conversion, although the flow draws it in "Intenção".
  assert.equal(followed(at(sessions, 30), site.funnels[0].steps), 2);
  // A visit's events point at the flow's pages and carry the flow's name for the goal.
  assert.deepEqual(at(sessions, 30)[0].events.map((e) => e.node.id), ["cbm", "inf", "registration"]);
  assert.equal(at(sessions, 30)[0].outcomes[0].node.name, "Processo seletivo");
});

test("without a flow the pages seen are still drawn", () => {
  const data = { site: { host: "redebatista.com" }, sessions: [visit("a", [["/cbm/", 0], ["/unidades", 5]])] };
  const { site } = buildModel(data, { t0: T0, index: indexer(), flow: { flow: null, nodes: [], edges: [] }, site: { domain: "redebatista.com" } });
  assert.deepEqual(site.nodes.map((n) => n.id), ["/cbm", "/unidades"]);
  assert.equal(site.flow, null);
});

test("a stage step is reached by its stage or a later one, so a visit can jump straight to the form", () => {
  const entry = { id: "cbm", stage: "entry" };
  const form = { id: "registration", stage: "intent" };
  assert.equal(reaches(entry, "stage:entry"), true);
  assert.equal(reaches(entry, "stage:exploration"), false);
  assert.equal(reaches(form, "stage:exploration"), true);
  assert.equal(reaches({ id: "other" }, "stage:entry"), false);
  assert.equal(reaches(entry, "cbm"), true);
  const visit = { events: [{ node: entry }, { node: form }] };
  assert.equal(followed([visit], ["stage:entry", "stage:exploration", "stage:intent"]), 1);
  assert.equal(followed([visit], ["stage:entry", "stage:intent", "stage:conversion"]), 0);
});

test("a conversion belongs to the stage of its page, not to the ones before it", () => {
  const page = { id: "matricula", stage: "intent" };
  assert.equal(happenedOn(page, "stage:intent"), true);
  assert.equal(happenedOn(page, "stage:entry"), false);
  assert.equal(happenedOn(page, "matricula"), true);
  assert.equal(happenedOn({ id: "other" }, "stage:entry"), false);
  assert.equal(happenedOn(undefined, "stage:entry"), false);
});
