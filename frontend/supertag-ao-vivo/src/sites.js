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

const api = (path) =>
  `/connect/api/v2/reports/supertag/sites/${page.siteId}/${path}${path.includes("?") ? "&" : "?"}client_id=${encodeURIComponent(page.clientId)}`;

async function read(path) {
  const response = await fetch(api(path), { credentials: "same-origin", headers: { Accept: "application/json" } });
  if (response.status === 401 || response.status === 403) throw new Error("Sua sessão expirou. Entre de novo.");
  if (!response.ok) throw new Error("Não foi possível ler o Ao vivo agora.");
  return response.json();
}

async function refresh() {
  try {
    const data = await read("live?window=60");
    if (!synced && data.generated_at) {
      // Steps are stamped by the server: a clock minutes off would hide the newest ones or show them late.
      T0 += Date.parse(data.generated_at) / 1000 - Date.now() / 1000;
      synced = true;
    }
    const model = buildModel(data, { t0: T0, index, site: info });
    Object.assign(sites[0], model.site);
    sources.splice(0, sources.length, ...model.sources);
    visits.value = model.sessions;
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
  refresh();
  refreshDay();
  setInterval(() => document.visibilityState === "visible" && refresh(), REFRESH_MS);
  setInterval(() => document.visibilityState === "visible" && refreshDay(), DAY_REFRESH_MS);
  document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && refresh());
}

/** Visits online at second `t` (or, with `departed`, the ones that had left by then). */
export function snapshot(_site, t, departed = false) {
  return at(visits.value, t, departed);
}

/** Every visit read, whatever its time: the history of results. */
export function allVisits() {
  return visits.value;
}

export const clock = (t) =>
  new Date((T0 + t) * 1000).toLocaleTimeString("pt-BR", {
    timeZone: "America/Sao_Paulo",
    hour12: false,
  });

/** Today's totals (São Paulo day), from the server; zero until the first reading. */
export function dailyTotals() {
  const day = status.day;
  return {
    total: day?.sessions ?? 0,
    signals: day?.signals ?? 0,
    confirmed: day?.confirmed ?? 0,
  };
}
