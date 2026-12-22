// The site's published flow (pages, goals and the paths between them) as the plan the funnel and the map follow.
// Pure functions: no fetch, no Vue.
const host = (value) => String(value || "").toLowerCase().replace(/^www\./, "");
const pathKey = (path) =>
  (String(path || "/").split("?")[0].replace(/\/+$/, "") || "/").toLowerCase();

const MAX_PATH_LENGTH = 7;

// The columns of a flow, in the order people move through them; a stage step of the funnel is reached by any node of
// that stage or of a later one (a visit can jump from an entry page straight to the form).
export const STAGES = [
  ["entry", "Entrada", "Página"],
  ["exploration", "Exploração", "Página"],
  ["intent", "Intenção", "Página"],
  ["conversion", "Conversão", "Conversão"],
];
export const STAGE_PREFIX = "stage:";
const RANK = Object.fromEntries(STAGES.map(([id], i) => [id, i]));

/** Whether an event's node counts for a step of the funnel: the same node, or a stage step it reaches. */
export function reaches(node, step) {
  if (!node) return false;
  if (!String(step).startsWith(STAGE_PREFIX)) return node.id === step;
  const rank = RANK[node.stage];
  return rank !== undefined && rank >= RANK[step.slice(STAGE_PREFIX.length)];
}

/** Whether a page is the funnel step itself, or belongs to that very stage (not to a later one, as in `reaches`). */
export function happenedOn(node, step) {
  return !!node && (node.id === step || (!!node.stage && STAGE_PREFIX + node.stage === step));
}

/** The stage steps of a plan: the stages its pages and goals use, each named with how many steps it holds. */
export function stageSteps(plan) {
  if (!plan) return [];
  const count = new Map();
  for (const node of plan.pageByKey.values()) count.set(node.stage, (count.get(node.stage) || 0) + 1);
  for (const goal of plan.goals.values()) count.set(goal.stage, (count.get(goal.stage) || 0) + 1);
  return STAGES.filter(([id]) => count.get(id)).map(([id, name, type]) => ({
    id: STAGE_PREFIX + id,
    stage: id,
    name: `${name} · ${count.get(id)} ${count.get(id) === 1 ? "etapa" : "etapas"}`,
    type,
  }));
}
const MAX_PATHS = 24;

/** Which result of the screen a flow goal stands for: the other side of the `signal` kinds the server names. */
function goalOf(node, own) {
  if (node.type === "whatsapp") return "chat";
  if (node.type === "form") return own(node) ? "submit" : "registration";
  if (node.type === "conversion") return "conversion";
  return null;
}

/**
 * `flow` is what /live/flow returns. Returns null when the site has no flow with pages of its own; the screen then
 * draws the pages people were seen on instead.
 */
export function flowPlan(flow, siteHost) {
  const nodes = flow?.nodes || [];
  const site = host(siteHost);
  const own = (node) => !node.host || host(node.host) === site;
  const pages = nodes
    .filter((node) => node.type === "page" && own(node) && node.path)
    .sort((a, b) => (a.y ?? 0) - (b.y ?? 0) || (a.x ?? 0) - (b.x ?? 0));
  if (!pages.length) return null;

  const byId = new Map(nodes.map((node) => [node.id, node]));
  const pageByKey = new Map();
  for (const node of pages) {
    const key = pathKey(node.path);
    if (!pageByKey.has(key))
      pageByKey.set(key, {
        id: node.id,
        name: node.title || node.path,
        path: node.path,
        type: "Página",
        stage: node.stage || "",
      });
  }
  const pageIds = new Set([...pageByKey.values()].map((node) => node.id));

  // Goals of the flow, by the result they stand for. The first one of each kind names it. Reaching any of them is a
  // conversion, so they all sit in that stage, wherever the flow drew them.
  const goals = new Map();
  const goalById = new Map();
  for (const node of nodes) {
    const outcome = goalOf(node, own);
    if (!outcome) continue;
    goalById.set(node.id, outcome);
    if (!goals.has(outcome)) goals.set(outcome, { name: node.title || outcome, stage: "conversion" });
  }

  const next = new Map();
  for (const edge of flow.edges || []) {
    const to = byId.get(edge.to);
    const walkable = pageIds.has(edge.from) || goalById.has(edge.from);
    if (!to || !walkable || !(pageIds.has(edge.to) || goalById.has(edge.to)))
      continue;
    if (!next.has(edge.from)) next.set(edge.from, []);
    next.get(edge.from).push(edge.to);
  }
  const incoming = new Set([...next.values()].flat());
  const sourceTargets = new Set(
    (flow.edges || [])
      .filter((edge) => byId.get(edge.from)?.type === "source")
      .map((edge) => edge.to),
  );
  const entry = pages
    .filter(
      (node) =>
        pageIds.has(node.id) &&
        (node.isEntry || node.stage === "entry" || sourceTargets.has(node.id)),
    )
    .map((node) => node.id);
  const starts = entry.length
    ? entry
    : [...pageIds].filter((id) => !incoming.has(id));

  // Walks from an entry page to its first goal (or to a page with nowhere to go), in flow order.
  const paths = [];
  const walk = (id, trail) => {
    const list = [...trail, id];
    const goal = goalById.get(id);
    const onward = (next.get(id) || []).filter((to) => !list.includes(to));
    if ((goal || !onward.length) && list.length > 1) paths.push(list);
    if (goal || list.length >= MAX_PATH_LENGTH || paths.length >= MAX_PATHS) return;
    for (const to of onward) walk(to, list);
  };
  for (const id of starts) walk(id, []);

  const outcomeIds = (list) => list.map((id) => goalById.get(id) || id);
  return {
    pageByKey,
    goals,
    entry,
    next: Object.fromEntries(
      [...next].map(([from, list]) => [
        from,
        list.filter((id) => pageIds.has(id)),
      ]),
    ),
    paths: paths.map((list) => ({
      steps: outcomeIds(list).filter((id, i, all) => id !== all[i - 1]),
    })),
    name: flow.name || flow.flow?.name || "",
  };
}

/** How many visits followed `steps` in order (not necessarily one right after the other). */
export function followed(visits, steps) {
  let reached = 0;
  for (const visit of visits) {
    let at = 0;
    for (const event of visit.events) {
      while (at < steps.length && reaches(event.node, steps[at])) at += 1;
      if (at === steps.length) break;
    }
    if (at === steps.length) reached += 1;
  }
  return reached;
}
