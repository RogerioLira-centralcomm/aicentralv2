// Turns the Ao vivo API (/live) into the model the Supervisão screens draw: pages and results as nodes, origins as
// sources, each visit as events on a clock in seconds. Pure functions: no fetch, no Vue, so it runs in node tests.

import { flowPlan, followed, stageSteps } from "./flow.js";

export const ACTIVE_SECONDS = 90; // "on the site now", same as the server
export const MAX_PAGES = 8; // pages of their own on the map and the funnel; the rest are "Outras páginas"
export const OTHER = "other";

// One letter per origin: the Mark icons know G, M, B and D; the others show the letter.
const ORIGINS = {
  google: ["G", "#4086c9"],
  meta: ["M", "#234277"],
  organic: ["B", "#99703e"],
  direct: ["D", "#66738b"],
  tiktok: ["T", "#101828"],
  linkedin: ["L", "#0a66c2"],
  youtube: ["Y", "#d92d20"],
  social: ["S", "#dd2590"],
  referral: ["R", "#e04f16"],
  email: ["E", "#ca8504"],
  whatsapp: ["W", "#15803d"],
  sms: ["X", "#ca8504"],
  campaign: ["C", "#9e77ed"],
};
// Results: the conversion signals of the server, as Sinal (interest) or Conversão (confirmed).
export const OUTCOMES = {
  whatsapp: { id: "chat", name: "Clique no WhatsApp", type: "Sinal" },
  signup: { id: "registration", name: "Foi se inscrever", type: "Sinal" },
  contact: { id: "contact", name: "Clicou para contato", type: "Sinal" },
  form: { id: "submit", name: "Formulário enviado", type: "Conversão" },
  conversion: { id: "conversion", name: "Converteu", type: "Conversão" },
};

/** /cbm and /cbm/ are one page, as on the server. */
export const pageKey = (path) =>
  (String(path || "/").split("?")[0].replace(/\/+$/, "") || "/").toLowerCase();

/** The page's title without the brand after " | " or " - "; else the last part of the address as words. */
export function pageName(path, title) {
  const clean = String(title || "").trim();
  if (clean) {
    const parts = clean.split(/\s+[|–—-]\s+/).filter(Boolean);
    return parts.length > 1 && parts[0].length >= 3 ? parts[0] : clean;
  }
  const last = String(path || "/").split("/").filter(Boolean).pop();
  if (!last) return "Página inicial";
  try {
    return decodeURIComponent(last)
      .replace(/[-_]+/g, " ")
      .replace(/^./, (letter) => letter.toUpperCase());
  } catch {
    return last;
  }
}

export function originOf(session) {
  const known = ORIGINS[session.origin];
  const label = session.origin_label || "Outra origem";
  // `badge` names the origin (it keys map nodes and alerts): the icon letter for the known ones, the origin itself for
  // the others, so two unlisted origins never share a node. `letter` is what a circle shows.
  return {
    badge: known ? known[0] : `o:${session.origin || label}`,
    letter: known ? known[0] : label.slice(0, 2),
    color: known ? known[1] : "#7f56d9",
    name: label,
  };
}

/** Stable small number per visit: picks the avatar's look and keys it in the 3D scene. */
export function indexer() {
  const known = new Map();
  return (id) => {
    if (!known.has(id)) known.set(id, known.size);
    return known.get(id);
  };
}

/**
 * Build the site and its visits from one /live reading.
 * `t0` is the epoch second the screen clock counts from; `index` keeps each visit's avatar between readings.
 */
export function buildModel(data, { t0, index, site: info = {}, flow = null }) {
  // Whole seconds: the funnel lanes (`at % limit`) and "Atividade agora" compare seconds, not milliseconds.
  const seconds = (iso) => Math.floor(new Date(iso).getTime() / 1000 - t0);
  const people = data.sessions || [];
  const titles = Object.fromEntries(
    Object.entries(data.pages || {}).map(([path, card]) => [path, card?.title]),
  );

  // The pages of the site's flow when it has one; else the busiest pages seen, the others sharing one node.
  const plan = flowPlan(flow, info.domain || data.site?.host);
  const views = new Map();
  for (const s of people)
    for (const step of s.steps || [])
      if (step.kind === "page_view") {
        const key = pageKey(step.path);
        views.set(key, (views.get(key) || 0) + 1);
      }
  const top = [...views.keys()]
    .sort((a, b) => views.get(b) - views.get(a) || a.localeCompare(b))
    .slice(0, MAX_PAGES);
  const pages =
    plan?.pageByKey ??
    new Map(
      top.map((key) => [
        key,
        { id: key, name: pageName(key, titles[key]), path: key, type: "Página" },
      ]),
    );
  // Two pages with one title (a site that repeats its name in <title>) are told apart by their address.
  const named = new Map();
  for (const node of pages.values())
    named.set(node.name, (named.get(node.name) || 0) + 1);
  for (const node of pages.values())
    if (named.get(node.name) > 1) node.name = `${node.name} · ${pageName(node.path)}`;
  const other = {
    id: OTHER,
    name: "Outras páginas",
    path: "Demais endereços",
    type: "Página",
  };
  let usedOther = false;
  const pageNode = (path) => {
    const found = pages.get(pageKey(path));
    if (!found) usedOther = true;
    return found || other;
  };

  // Results seen in this reading, with the page where each happens most.
  const outcomeCounts = new Map();
  const sessions = people.map((s) => {
    const origin = originOf(s);
    const events = [];
    const outcomes = [];
    let page = other;
    for (const step of s.steps || []) {
      const at = seconds(step.at);
      if (step.kind === "page_view") {
        page = pageNode(step.path);
        events.push({
          node: page,
          at,
          scroll: step.scroll ?? null,
          clicks: step.clicks || [],
          seconds: step.seconds ?? null,
        });
      } else if (step.signal && OUTCOMES[step.signal]) {
        const base = { ...OUTCOMES[step.signal] };
        base.name = plan?.goals.get(base.id)?.name ?? base.name;
        if (plan?.goals.has(base.id)) base.stage = plan.goals.get(base.id).stage;
        const node = { ...base, page: page.id };
        const counts = outcomeCounts.get(base.id) || new Map();
        counts.set(page.id, (counts.get(page.id) || 0) + 1);
        outcomeCounts.set(base.id, counts);
        events.push({ node, at });
        outcomes.push({ node, at });
      }
    }
    if (!events.length) return null;
    const device = s.device || {};
    const width =
      device.width ||
      (/android|ios|iphone/i.test(device.os || "") ? 390 : 1440);
    return {
      ...origin,
      id: String(s.session_id).replace(/-/g, "").slice(0, 8).toUpperCase(),
      key: String(s.session_id),
      i: index(String(s.session_id)),
      device:
        [device.browser, device.os].filter(Boolean).join(" · ") ||
        "Dispositivo desconhecido",
      width,
      campaign: s.campaign || "Acesso sem campanha",
      returning: !!s.returning,
      remarketing: !!s.remarketing,
      start: seconds(s.started_at),
      seen: seconds(s.last_seen_at),
      events,
      outcomes,
    };
  });

  const outcomes = {};
  for (const base of Object.values(OUTCOMES)) {
    const counts = outcomeCounts.get(base.id);
    if (!counts) continue;
    const page = [...counts.keys()].sort((a, b) => counts.get(b) - counts.get(a))[0];
    outcomes[base.id] = { ...base, page };
  }
  // A goal of the flow is on the board even before anyone reaches it, under the name the flow gives it.
  for (const [id, goal] of plan?.goals ?? []) {
    const base = Object.values(OUTCOMES).find((item) => item.id === id);
    if (!base) continue;
    outcomes[id] = { ...base, ...outcomes[id], name: goal.name, stage: goal.stage };
  }
  const nodes = [
    ...pages.values(),
    ...((plan ? usedOther : people.length && views.size > top.length) ? [other] : []),
    ...Object.values(outcomes),
  ];
  const visits = sessions.filter(Boolean);

  // The most common walks (two steps or more) are the routes the funnel offers.
  const walks = new Map();
  for (const s of visits) {
    const ids = s.events
      .map((e) => e.node.id)
      .filter((id, i, all) => id !== all[i - 1]);
    if (ids.length < 2) continue;
    const key = ids.join("\n"); // page ids are paths: "/" cannot separate them
    walks.set(key, (walks.get(key) || 0) + 1);
  }
  const journeys = [...walks.keys()]
    .sort((a, b) => walks.get(b) - walks.get(a) || a.localeCompare(b))
    .slice(0, 5)
    .map((key) => key.split("\n"));
  // The main funnel: the busiest entry page to each result seen, through the most common walk that reaches one.
  const toResult = journeys.find((ids) => outcomes[ids.at(-1)]);
  const nameOf = (id) => nodes.find((node) => node.id === id)?.name || id;
  let funnels = toResult ? [{ name: "Até um resultado", steps: toResult }] : [];
  if (plan) {
    // The paths the flow draws, the most followed first; with nobody on them yet, the flow's own order.
    const ranked = plan.paths
      .filter((path) => path.steps.every((id) => nodes.some((node) => node.id === id)))
      .map((path) => ({
        steps: path.steps,
        reached: followed(visits, path.steps),
        entered: followed(visits, path.steps.slice(0, 1)),
      }))
      .sort((a, b) => b.reached - a.reached || b.entered - a.entered || a.steps.length - b.steps.length);
    funnels = ranked.slice(0, 12).map((path) => ({
      name: path.steps.map(nameOf).join(" → "),
      steps: path.steps,
    }));
    // First the whole flow, stage by stage; then each path of it, page by page.
    const stages = stageSteps(plan);
    if (stages.length > 1)
      funnels.unshift({ name: `${plan.name || "Fluxo"} · todas as etapas`, steps: stages.map((s) => s.id) });
  }
  if (!journeys.length && !funnels.length && nodes.length)
    funnels.push({ name: "Entrada", steps: [nodes[0].id] });

  return {
    site: {
      id: info.id || data.site?.id,
      domain: info.domain || data.site?.host || "",
      name: info.name || data.site?.host || "",
      nodes,
      links: [],
      journeys,
      funnels,
      outcomes,
      flow: plan ? { name: plan.name, entry: plan.entry, next: plan.next } : null,
      stages: stageSteps(plan),
    },
    sessions: visits,
    sources: dedupe(visits.map(({ badge, letter, name, color }) => ({ badge, letter, name, color }))),
  };
}

function dedupe(items) {
  const seen = new Map();
  for (const item of items) if (!seen.has(item.badge)) seen.set(item.badge, item);
  return [...seen.values()].sort((a, b) => a.name.localeCompare(b.name));
}

/**
 * The visits as they were at second `t`: what each had done by then. Online ones (activity within 90 s) or, with
 * `departed`, the ones that had already left. `end` is when a visit counts as gone.
 */
export function at(visits, t, departed = false) {
  const result = [];
  let rank = 0;
  for (const s of visits) {
    if (s.start > t) continue;
    const events = s.events.filter((e) => e.at <= t);
    if (!events.length) continue;
    const lastAt = events.at(-1).at;
    const gone = t - lastAt > ACTIVE_SECONDS;
    if (gone !== departed) continue;
    const outcomes = s.outcomes.filter((o) => o.at <= t);
    const pages = events.filter((e) => e.node.type === "Página");
    result.push({
      ...s,
      rank: rank++,
      events,
      outcomes,
      marker: outcomes.at(-1)?.node,
      last: events.at(-1),
      visits: pages.length,
      end: lastAt + ACTIVE_SECONDS,
    });
  }
  return result;
}
