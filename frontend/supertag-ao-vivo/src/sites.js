// The live data of the screen: reads the site's Ao vivo every 10 s and today's totals every minute, and hands the
// Supervisão screens the same names the prototype had (sites, sources, snapshot, clock, dailyTotals).
import { reactive, shallowRef } from "vue";
import { at, buildModel, indexer } from "./model.js";

const boot = document.getElementById("app")?.dataset || {};
export const page = {
  siteId: boot.siteId,
  clientId: boot.clientId,
  sites: JSON.parse(boot.sites || "[]"),
  reportsUrl: boot.reportsUrl || "/connect/app",
  csrf: boot.csrf || "",
  canEdit: !!boot.canEdit,
  // Set on the public link: the readings come from the link's own address and nothing leads to the logged-in area.
  publicBase: boot.publicBase || "",
  expiresAt: boot.expiresAt || "",
};
const REFRESH_MS = 10000;
const DAY_REFRESH_MS = 60000;
// The screen's clock: second 12 is the moment the page opened, as in the prototype; real events sit around it.
// The board runs LAG seconds behind the site, so a step read up to 10 s late still walks on screen.
export const LAG = 15;
// Live binding: the first reading moves it by the difference between this computer's clock and the server's.
export let T0 = Date.now() / 1000 - 12 - LAG;
let synced = false;

const info = page.sites.find((s) => s.id === page.siteId) || { id: page.siteId };
const empty = {
  id: info.id,
  domain: info.domain || "",
  name: info.name || "",
  nodes: [],
  links: [],
  journeys: [],
  funnels: [],
  outcomes: {},
};
export const sites = reactive([empty]);
export const sources = reactive([]);
export const status = reactive({ loaded: false, error: "", updatedAt: null, day: null });
const visits = shallowRef([]);
const index = indexer();
// The site's published flows, read once. The one chosen draws the funnel and the map; the choice is kept per site.
export const flows = reactive({ list: [], id: "" });
const FLOW_KEY = `superTagFlow:${page.siteId}`;
const chosenFlow = () => flows.list.find((item) => item.id === flows.id) || null;
let liveData = null;
let replayData = null;

// Replay of a past period: its own visits and its own clock (second 0 is the start of the period).
export const PERIODS = [
  ["15", "15 min"],
  ["30", "30 min"],
  ["60", "1 hora"],
  ["6h", "6 horas"],
  ["today", "Hoje"],
  ["yesterday", "Ontem"],
  ["7d", "7 dias"],
  ["30d", "30 dias"],
];
const PAGE_SIZE = 300; // sessions per reading of the server
const MAX_READS = 10;
export const replay = reactive({
  active: false,
  loading: false,
  error: "",
  window: "60",
  label: "",
  duration: 0,
  count: 0,
  truncated: false,
  buckets: [],
});
const replayVisits = shallowRef([]);
let replayT0 = 0;
let ticket = 0; // each opening or closing of the replay takes one: a reading that finishes late is dropped

const api = (path) =>
  page.publicBase ? page.publicBase + path :
  `/connect/api/v2/reports/supertag/sites/${page.siteId}/${path}${path.includes("?") ? "&" : "?"}client_id=${encodeURIComponent(page.clientId)}`;

async function read(path) {
  const response = await fetch(api(path), { credentials: "same-origin", headers: { Accept: "application/json" } });
  if (page.publicBase && response.status === 404)
    throw new Error("Este link expirou ou foi desativado. Peça um novo a quem enviou.");
  if (response.status === 401 || response.status === 403) throw new Error("Sua sessão expirou. Entre de novo.");
  if (!response.ok) throw new Error("Não foi possível ler o Ao vivo agora.");
  return response.json();
}

/** Reads any endpoint of this site (robots, share link…). */
export const get = read;

/** Writes to this site's endpoints: the create and revoke calls of the public link. */
export async function send(method, path, body) {
  const response = await fetch(api(path), {
    method,
    credentials: "same-origin",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      "X-CSRF-Token": page.csrf,
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || data.description || data.message || "Não foi possível salvar.");
  return data;
}

async function loadFlow() {
  try {
    const body = await read("live/flow");
    flows.list = body.flows || [];
    const saved = localStorage.getItem(FLOW_KEY);
    flows.id = flows.list.some((item) => item.id === saved) ? saved : flows.list[0]?.id || "";
  } catch {
    flows.list = []; // without a flow the screen draws the pages people were seen on
    flows.id = "";
  }
}

/** Draws the board again from the last reading, with the flow chosen. */
function draw() {
  const data = replay.active ? replayData : liveData;
  if (!data) return null;
  const model = buildModel(data, {
    t0: replay.active ? replayT0 : T0,
    index,
    site: info,
    flow: chosenFlow(),
  });
  Object.assign(sites[0], model.site);
  sources.splice(0, sources.length, ...model.sources);
  if (replay.active) {
    replayVisits.value = model.sessions;
    replay.count = model.sessions.length;
    replay.buckets = activity(model.sessions, replay.duration);
  } else visits.value = model.sessions;
  return model;
}

/** Another flow of the site: the same visits, read against its pages and goals ("" = the pages people saw). */
export function selectFlow(id) {
  flows.id = id;
  if (id) localStorage.setItem(FLOW_KEY, id);
  else localStorage.removeItem(FLOW_KEY);
  draw();
}

async function refresh() {
  if (replay.active) return;
  try {
    const data = await read("live?window=60");
    if (!synced && data.generated_at) {
      // Steps are stamped by the server: a clock minutes off would hide the newest ones or show them late.
      T0 += Date.parse(data.generated_at) / 1000 - Date.now() / 1000;
      synced = true;
    }
    liveData = data;
    draw();
    status.loaded = true;
    status.error = "";
    status.updatedAt = Date.now();
  } catch (error) {
    status.error = error.message;
  }
}

async function refreshDay() {
  try {
    status.day = await read("live/day");
  } catch {
    // The header keeps the last totals; the board's own error already says what is wrong.
  }
}

let started = false;
export function start() {
  if (started || !page.siteId) return;
  started = true;
  loadFlow().then(refresh);
  refreshDay();
  setInterval(() => document.visibilityState === "visible" && refresh(), REFRESH_MS);
  setInterval(() => document.visibilityState === "visible" && refreshDay(), DAY_REFRESH_MS);
  document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && refresh());
}

const shown = () => (replay.active ? replayVisits.value : visits.value);

/** Visits online at second `t` (or, with `departed`, the ones that had left by then). */
export function snapshot(_site, t, departed = false) {
  return at(shown(), t, departed);
}

/** Every visit read, whatever its time: the history of results. */
export function allVisits() {
  return shown();
}

/** Time of day of screen second `t`; long periods also say the day. */
export const clock = (t) => {
  const date = new Date(((replay.active ? replayT0 : T0) + t) * 1000);
  const zone = { timeZone: "America/Sao_Paulo" };
  const time = date.toLocaleTimeString("pt-BR", { ...zone, hour12: false });
  return replay.active && replay.duration > 86400
    ? `${date.toLocaleDateString("pt-BR", { ...zone, day: "2-digit", month: "2-digit" })} ${time}`
    : time;
};

/** Visits started and results reached along the period: the shape of the day under the slider. */
export function activity(visitList, duration, size = 72) {
  const buckets = Array.from({ length: size }, () => ({ visits: 0, signals: 0, confirmed: 0 }));
  const place = (second) =>
    buckets[Math.max(0, Math.min(size - 1, Math.floor((second / Math.max(1, duration)) * size)))];
  for (const visit of visitList) {
    place(visit.start).visits += 1;
    for (const { node, at: second } of visit.outcomes)
      place(second)[node.type === "Conversão" ? "confirmed" : "signals"] += 1;
  }
  return buckets;
}

/** Reads every page of a period, newest first, up to MAX_READS pages. A page holds PAGE_SIZE rows of people and
 * robots together, so a page is full when the server says `truncated`, not when it has PAGE_SIZE people. */
async function readPeriod(window) {
  let first = null;
  const sessions = [];
  const seen = new Set();
  for (let reads = 0; reads < MAX_READS; reads += 1) {
    const data = await read(`live?window=${window}&offset=${reads * PAGE_SIZE}`);
    first ??= data;
    for (const session of data.sessions || [])
      if (!seen.has(session.session_id)) {
        seen.add(session.session_id);
        sessions.push(session);
      }
    if (!data.truncated) return { ...first, sessions, truncated: false };
  }
  return { ...first, sessions, truncated: true };
}

/** Opens the replay of a period (the minute windows and the long ones); the funnel and the map follow it. */
export async function openReplay(window = "60") {
  const mine = ++ticket;
  replay.loading = true;
  replay.error = "";
  replay.window = window;
  try {
    const data = await readPeriod(window);
    if (mine !== ticket) return null; // the person went back to live, or chose another period, meanwhile
    const start = Date.parse(data.window_start) / 1000;
    const finish = Date.parse(data.window_end) / 1000;
    // A period too busy to read whole shows its most recent visits: the slider starts where they do.
    const firstSeen = Math.min(...data.sessions.map((s) => Date.parse(s.started_at) / 1000));
    replayT0 = Math.floor(data.truncated && Number.isFinite(firstSeen) ? Math.max(start, firstSeen) : start);
    replayData = data;
    replay.label = data.window_label || "";
    replay.duration = Math.max(60, Math.floor(finish - replayT0));
    replay.truncated = data.truncated;
    replay.active = true;
    draw();
    return replay.duration;
  } catch (error) {
    replay.error = error.message;
    return null;
  } finally {
    if (mine === ticket) replay.loading = false;
  }
}

/** Back to the live board: the next reading redraws it. */
export function closeReplay() {
  ticket += 1;
  replay.loading = false;
  if (!replay.active) return;
  replay.active = false;
  replayVisits.value = [];
  replayData = null;
  refresh();
}

/** Today's totals (São Paulo day), from the server; zero until the first reading. */
export function dailyTotals() {
  const day = status.day;
  return {
    total: day?.sessions ?? 0,
    signals: day?.signals ?? 0,
    confirmed: day?.confirmed ?? 0,
  };
}
