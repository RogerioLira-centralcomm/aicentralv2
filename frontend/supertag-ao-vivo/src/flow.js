// The site's published flow (pages, goals and the paths between them) as the plan the funnel and the map follow.
// Pure functions: no fetch, no Vue.
const host = (value) => String(value || "").toLowerCase().replace(/^www\./, "");
const pathKey = (path) =>
  (String(path || "/").split("?")[0].replace(/\/+$/, "") || "/").toLowerCase();

const MAX_PATH_LENGTH = 7;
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

  // Goals of the flow, by the result they stand for. The first one of each kind names it.
  const goals = new Map();
  const goalById = new Map();
  for (const node of nodes) {
    const outcome = goalOf(node, own);
    if (!outcome) continue;
    goalById.set(node.id, outcome);
    if (!goals.has(outcome)) goals.set(outcome, { name: node.title || outcome });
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
    name: flow.flow?.name || "",
  };
}

/** How many visits followed `steps` in order (not necessarily one right after the other). */
export function followed(visits, steps) {
  let reached = 0;
  for (const visit of visits) {
    let at = 0;
    for (const event of visit.events) {
      if (event.node.id === steps[at]) at += 1;
      if (at === steps.length) break;
    }
    if (at === steps.length) reached += 1;
  }
  return reached;
}
