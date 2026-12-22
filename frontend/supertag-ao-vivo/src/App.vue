<script setup>
import SessionTrace from "./SessionTrace.vue";
const trace = ref();
const sessionDrawer = ref(),
  sessionList = ref();
import JourneyMap from "./JourneyMap.vue";
import FunnelPeople from "./FunnelPeople.vue";
const subset = ref("cohort");

import Mark from "./Mark.vue";
import Alerts from "./Alerts.vue";
import RobotsPanel from "./RobotsPanel.vue";
import { NAV, navHref } from "./nav.js";
// Served by Flask, not bundled: the same mark as the Reports sidebar.
const LOGO = "/static/images/cadu/products/connect-icon.png";
import ShareLink from "./ShareLink.vue";
const alertsEnabled = ref(localStorage.getItem("supertag-alerts") !== "off");
watch(alertsEnabled, (value) =>
  localStorage.setItem("supertag-alerts", value ? "on" : "off"),
);
import Shine from "./Shine.vue";
import RotateNotice from "./RotateNotice.vue";
import { crossed, latestResult, resultsOf } from "./celebrate.js";
import { ref, shallowRef, reactive, computed, onMounted, onUnmounted, watch } from "vue";
import {
  sites,
  sources,
  snapshot,
  clock,
  dailyTotals,
  allVisits,
  status as feed,
  page as screen,
  start,
  LAG,
  PERIODS,
  replay,
  openReplay,
  closeReplay,
  flows,
  selectFlow,
} from "./sites";
import { ACTIVE_SECONDS } from "./model.js";
import { reaches } from "./flow.js";
const REPLAY_SECONDS = 3600;
const STALE_SECONDS = 30;
const wall = ref(Date.now());
const stale = computed(() =>
  !replay.active &&
  feed.loaded &&
  feed.updatedAt &&
  wall.value - feed.updatedAt > STALE_SECONDS * 1000
    ? Math.round((wall.value - feed.updatedAt) / 1000)
    : 0,
);
start();
function openSite(event) {
  location.href = "/connect/ao-vivo/" + event.target.value;
}
const confirmedNames = computed(
  () =>
    Object.values(site.value.outcomes)
      .filter((n) => n.type === "Conversão")
      .map((n) => n.name)
      .join(" · ") || "Formulário enviado · Converteu",
);

function loadPreferences() {
  try {
    const value = document.cookie
      .split("; ")
      .find((item) => item.startsWith("superTagView="))
      ?.split("=")[1];
    return value ? JSON.parse(decodeURIComponent(value)) : {};
  } catch {
    return {};
  }
}
const saved = loadPreferences() || {};
const dark = ref(
  saved.dark ?? matchMedia("(prefers-color-scheme: dark)").matches,
);
watch(dark, (on) => document.documentElement.classList.toggle("dark", on), {
  immediate: true,
});
/** A media query as a ref that follows the window. */
function useMedia(query) {
  const media = matchMedia(query);
  const matches = ref(media.matches);
  const update = () => (matches.value = media.matches);
  onMounted(() => media.addEventListener("change", update));
  onUnmounted(() => media.removeEventListener("change", update));
  return matches;
}
// Room for the flow drawn from left to right: a computer, a tablet or a phone lying down.
const wide = useMedia("(min-width: 1200px), (orientation: landscape) and (min-width: 560px)");
const phoneFlat = useMedia("(pointer: coarse) and (orientation: landscape) and (max-height: 500px)");
const phoneUpright = useMedia("(pointer: coarse) and (orientation: portrait) and (max-width: 600px)");
const preferWide = ref(saved.wide ?? true);
const index = ref(0),
  site = computed(() => sites[index.value]);
const live = ref(true),
  playing = ref(true),
  speed = ref(1),
  time = ref(12),
  end = ref(12);
const query = ref(""),
  origin = ref(
    sources.some((s) => s.name === saved.origin) ? saved.origin : "",
  ),
  stage = ref(""),
  selected = ref(""),
  page = ref(0);
// A phone lying down opens straight on the flow, filling the screen; upright again, the page comes back.
const full = ref(phoneFlat.value);
watch(phoneFlat, (on) => (full.value = on));
const flat = computed(() => phoneFlat.value && full.value);
const showFunnel = ref(saved.funnel ?? true);

const second = computed(() => Math.floor(time.value));
const totals = computed(() => dailyTotals(site.value, second.value));
const indicators = computed(() => {
  const { total, signals, confirmed } = totals.value;
  const number = (n) => n.toLocaleString("pt-BR");
  return [
    [
      live.value ? "Online agora" : "Ativas no instante",
      number(sessions.value.length),
    ],
    ["Acessos hoje", number(total)],
    ["Sinais de interesse hoje", number(signals), "Sinal"],
    ["Conversões hoje", number(confirmed), "Conversão"],
    [
      "Taxa de conversão hoje",
      total
        ? (confirmed / total).toLocaleString("pt-BR", {
            style: "percent",
            minimumFractionDigits: 2,
          })
        : "—",
    ],
  ];
});
const sessions = computed(() => snapshot(site.value, second.value));
const status = ref(
  ["Sinal", "Conversão"].includes(saved.status) ? saved.status : "",
);
const collapsed = ref(window.innerWidth < 700);
const departed = ref(false);
const pool = computed(() => snapshot(site.value, second.value, departed.value));
function hasSignal(s) {
  return s.outcomes.some((e) => e.node.type === "Sinal");
}
function confirmed(s) {
  return s.outcomes.some((e) => e.node.type === "Conversão");
}
function filtered(records, result = status.value) {
  return records.filter(
    (s) =>
      (!result || (result === "Sinal" ? hasSignal(s) : confirmed(s))) &&
      (!origin.value || origin.value === s.name) &&
      (s.id + " " + s.name + " " + s.device + " " + s.campaign + (s.remarketing ? " remarketing" : ""))
        .toLowerCase()
        .includes(query.value.trim().toLowerCase()),
  );
}
const baseSessions = computed(() => filtered(pool.value, ""));
const signaled = computed(() => baseSessions.value.filter(hasSignal));
const conversions = computed(() => baseSessions.value.filter(confirmed));
const matches = computed(() => filtered(pool.value));

const goal = ref(saved.goal || 0);
watch(
  [dark, preferWide, index, origin, showFunnel, goal, status],
  () => {
    const prefs = {
      dark: dark.value,
      status: status.value,
      wide: preferWide.value,
      domain: site.value.domain,
      origin: origin.value,
      funnel: showFunnel.value,
      goal: goal.value,
    };
    document.cookie =
      "superTagView=" +
      encodeURIComponent(JSON.stringify(prefs)) +
      "; Max-Age=2592000; Path=/; SameSite=Lax";
  },
  { flush: "post" },
);
const navigation = ref(null);
// A funnel step is a node of the board or a stage of the chosen flow ("stage:entry"…).
const nodeOf = (id) =>
  site.value.nodes.find((n) => n.id === id) ||
  site.value.stages?.find((n) => n.id === id);
// Whether a page (where a signal happened) belongs to a funnel step.
const onStep = (pageId, stepId) =>
  pageId === stepId ||
  reaches(site.value.nodes.find((n) => n.id === pageId), stepId);
const options = computed(() => [
  ...site.value.funnels,
  ...site.value.journeys
    .filter(
      (steps) =>
        !site.value.funnels.some((f) => f.steps.join("/") === steps.join("/")),
    )
    .map((steps) => ({
      name: steps
        .map((id) => {
          const node = site.value.nodes.find((n) => n.id === id);
          return node?.name ?? id;
        })
        .join(" → "),
      steps,
    })),
]);
function inspectRoute(nodes) {
  reached.value = null;
  stage.value = "";
  navigation.value = nodes.map((n) => n.id);
  showFunnel.value = true;
  flowDialog.value.close();
}
function selectGoal(event) {
  navigation.value = null;
  reached.value = null;
  goal.value = Number(event.target.value);
}

const reached = ref(null);
const stepFilter = computed({
  get: () => (reached.value === null ? "" : reached.value + "-" + subset.value),
  set(value) {
    if (!value) {
      reached.value = null;
      return;
    }
    const [index, kind] = value.split("-");
    if (kind === "exited") departed.value = true;
    reached.value = Number(index);
    subset.value = kind;
    page.value = 0;
  },
});
const segmentNames = {
  cohort: "Todas",
  advanced: "Avançaram",
  waiting: "Nesta etapa",
  away: "Outra rota",
  signals: "Com sinal",
  exited: "Saídas",
  finished: "Chegaram ao fim",
};

function buildFunnel(records, closed) {
  const steps = navigation.value?.every((id) => nodeOf(id))
    ? navigation.value
    : (options.value[goal.value] ?? options.value[0])?.steps;
  if (!steps) return [];
  let cohort = records;
  const levels = steps.map((id, i) => {
    const previous = cohort.length;
    const node = nodeOf(id);
    cohort = cohort.filter((s) => {
      let next = 0;
      for (const e of s.events) {
        while (next < steps.length && reaches(e.node, steps[next])) next++;
        if (next > i) return true;
      }
      return false;
    });
    return {
      node,
      cohort,
      count: cohort.length,
      previous,
      signals: cohort.filter((s) =>
        s.outcomes.some((e) => e.node.type === "Sinal" && onStep(e.node.page, id)),
      ),
      waiting: [],
      away: [],
      exited: [],
      finished: [],
      advanced: [],
    };
  });
  levels.forEach((step, i) => {
    const next = new Set(levels[i + 1]?.cohort);
    for (const s of step.cohort) {
      if (!levels[i + 1]) step.finished.push(s);
      else if (next.has(s)) step.advanced.push(s);
      else if (!reaches(s.last.node, step.node.id)) step.away.push(s);
      else if (closed || s.end <= second.value) step.exited.push(s);
      else step.waiting.push(s);
    }
  });
  return levels;
}
// In the replay of a period the funnel adds up every visit seen so far, so it grows as the period plays; live, it
// shows the people on the site now.
const seenSoFar = computed(() =>
  replay.active && !departed.value
    ? filtered(
        [
          ...snapshot(site.value, second.value, false),
          ...snapshot(site.value, second.value, true),
        ],
        "",
      )
    : null,
);
const funnel = computed(() =>
  buildFunnel(seenSoFar.value ?? baseSessions.value, departed.value),
);
const exits = computed(() =>
  departed.value
    ? funnel.value
    : buildFunnel(filtered(snapshot(site.value, second.value, true), ""), true),
);
function inspectExit(id) {
  departed.value = true;
  choose(id);
  collapsed.value = false;
}

function duration(value) {
  const seconds = Math.max(0, Math.round(value));
  if (seconds < 60) return seconds + " s";
  const minutes = Math.floor(seconds / 60);
  return minutes < 60
    ? minutes + " min " + (seconds % 60) + " s"
    : Math.floor(minutes / 60) + " h " + (minutes % 60) + " min";
}
function percent(value, total) {
  return total
    ? (value / total).toLocaleString("pt-BR", {
        style: "percent",
        maximumFractionDigits: 1,
      })
    : "—";
}
const horizontal = computed(
  () =>
    wide.value &&
    (preferWide.value || flat.value) &&
    showFunnel.value &&
    funnel.value.length > 1,
);
function shape(i) {
  const row = funnel.value[i];
  const next = funnel.value[i + 1] || row;
  const total = funnel.value[0].count || 1;
  const a = 50 * (1 - row.count / total),
    b = 50 * (1 - next.count / total);
  if (horizontal.value)
    return {
      clipPath: `polygon(0 ${a}%,100% ${b}%,100% ${100 - b}%,0 ${100 - a}%)`,
    };
  return {
    clipPath:
      "polygon(" +
      a +
      "% 0," +
      (100 - a) +
      "% 0," +
      (100 - b) +
      "% 100%," +
      b +
      "% 100%)",
  };
}
watch(
  [goal, showFunnel],
  () => {
    reached.value = null;
    stage.value = "";
    page.value = 0;
  },
  { flush: "sync" },
);
const rows = computed(() =>
  reached.value !== null
    ? filtered(funnel.value[reached.value]?.[subset.value] ?? [])
    : matches.value.filter(
        (s) => !stage.value || s.last.node.id === stage.value,
      ),
);

const pinned = ref(null);
const focus = computed(() => {
  if (!selected.value) return null;
  const match = rows.value.find((s) => s.id === selected.value);
  if (match) return match;
  const last = pinned.value;
  if (
    !showFunnel.value &&
    last?.id === selected.value &&
    second.value >= last.end
  )
    return last;
  return null;
});
const ended = computed(
  () =>
    departed.value || (focus.value && second.value >= focus.value.end),
);
watch(focus, (s) => {
  if (!s) {
    selected.value = "";
    pinned.value = null;
    return;
  }
  if (!showFunnel.value && pinned.value?.id !== s.id) {
    pinned.value = snapshot(site.value, s.end - ACTIVE_SECONDS).find(
      (row) => row.id === s.id,
    );
  }
});
function followAvatar(id) {
  choose(id);
  collapsed.value = true;
}
const latest = computed(() => {
  const s = focus.value;
  const outcome = s?.outcomes.at(-1);
  return outcome && outcome.at >= s.last.at ? outcome : s?.last;
});
const pages = computed(() => Math.ceil(rows.value.length / 8));
watch(
  [departed, navigation],
  () => {
    reached.value = null;
  },
  { flush: "sync" },
);
watch([origin, query, stage, status, departed], () => (page.value = 0), {
  flush: "sync",
});
watch(page, () => sessionList.value?.scrollTo(0, 0));
watch(pages, (n) => (page.value = Math.max(0, Math.min(page.value, n - 1))));
function clear() {
  navigation.value = null;
  reached.value = null;
  status.value = "";
  departed.value = false;
  origin.value = "";
  stage.value = "";
  query.value = "";
  page.value = 0;
}
function choose(id) {
  if (status.value && !matches.value.some((s) => s.id === id))
    status.value = "";
  reached.value = null;
  stage.value = "";
  selected.value = id;
  page.value = Math.max(
    0,
    Math.floor(rows.value.findIndex((s) => s.id === id) / 8),
  );
}
const now = performance.now();
// Replay speeds: seconds of the site per second of screen. Long periods need bigger steps to be watchable.
const activityPeak = computed(() =>
  Math.max(1, ...replay.buckets.map((b) => b.visits)),
);
const speeds = computed(() =>
  !replay.active
    ? [1, 2, 4, 8]
    : replay.duration > 7200
      ? [60, 300, 900, 3600, 14400]
      : [1, 4, 15, 60, 300],
);
// Where the slider starts: the period chosen, or the hour before the moment a live board was paused.
const rangeStart = computed(() =>
  replay.active ? 0 : end.value - REPLAY_SECONDS,
);
const span = computed(() =>
  replay.active ? replay.duration : REPLAY_SECONDS,
);
async function chooseReplay(window) {
  const duration = await openReplay(window);
  if (duration == null) return;
  clear();
  selected.value = "";
  live.value = false;
  end.value = duration;
  time.value = 0;
  speed.value =
    speeds.value.find((v) => duration / v <= 120) ?? speeds.value.at(-1);
  playing.value = true;
}
function switchMode(isLive) {
  if (!isLive) return chooseReplay(replay.window);
  closeReplay();
  live.value = true;
  playing.value = true;
  speed.value = 1;
  end.value = 12 + Math.floor((performance.now() - now) / 1000);
  time.value = end.value;
}
watch(index, () => {
  navigation.value = null;
  goal.value = 0;
  clear();
  selected.value = "";
  switchMode(true);
});
// Each result that happens on screen, live or in the replay, makes its card, its funnel step and its person glow.
const GLOW_MS = 7000;
const results = computed(() => resultsOf(allVisits()));
const lastResult = computed(() => latestResult(results.value, second.value));
const glowing = shallowRef([]); // newest first: { id, type, node }
const pulse = reactive({ Conversão: 0, Sinal: 0 }); // a new number replays the glow; 0 is off
const pulsedAt = {},
  pulseTimers = {};
let glowTimers = [];
function celebrate(found) {
  for (const { session, node } of found.slice(-6)) {
    const mark = { id: session.id, type: node.type, node: node.id };
    glowing.value = [mark, ...glowing.value.filter((item) => item.id !== mark.id)].slice(0, 6);
    glowTimers.push(
      setTimeout(() => (glowing.value = glowing.value.filter((item) => item !== mark)), GLOW_MS),
    );
  }
  for (const type of new Set(found.map((item) => item.node.type))) {
    clearTimeout(pulseTimers[type]);
    pulseTimers[type] = setTimeout(() => (pulse[type] = 0), GLOW_MS);
    // A fast replay brings several per second: the glow restarts at most every second and a half.
    if (pulse[type] && Date.now() - pulsedAt[type] < 1500) continue;
    pulsedAt[type] = Date.now();
    pulse[type] = pulsedAt[type];
  }
}
function calm() {
  glowTimers.forEach(clearTimeout);
  glowTimers = [];
  Object.values(pulseTimers).forEach(clearTimeout);
  glowing.value = [];
  pulse.Conversão = pulse.Sinal = 0;
}
watch(second, (now, before) => {
  if (!live.value && !playing.value) return;
  const found = crossed(results.value, before, now, live.value ? 5 : Math.max(5, speed.value * 2));
  if (found.length) celebrate(found);
});
watch([live, () => replay.window], calm);
onUnmounted(calm);
/** The glow of a funnel step: the newest result of someone whose visit is at that step. */
function stepGlow(step) {
  return glowing.value.find(
    (mark) => step.cohort.some((s) => s.id === mark.id) && !step.advanced.some((s) => s.id === mark.id),
  );
}
function followResult({ session }) {
  clear();
  departed.value = !snapshot(site.value, second.value).some((s) => s.id === session.id);
  choose(session.id);
  collapsed.value = false;
  showFunnel.value = false;
}

const historyDialog = ref();
const historyAt = ref(0);
const historyType = ref("");
function openHistory() {
  historyAt.value = second.value;
  historyType.value = "";
  historyDialog.value.showModal();
  historyDialog.value.scrollTop = 0;
}
const historyEvents = computed(() => {
  const records = [];
  // Every result of the last hour read from the site, newest first.
  for (const s of allVisits()) {
    for (const { node, at } of s.outcomes) {
      if (at <= historyAt.value && at > historyAt.value - span.value)
        records.push({ s, at, node, type: node.type, name: node.name });
    }
  }
  return records.sort((a, b) => b.at - a.at);
});
const visibleEvents = computed(() =>
  historyEvents.value.filter(
    (e) => !historyType.value || e.type === historyType.value,
  ),
);
function replayEvent(event) {
  historyDialog.value.close();
  clear();
  live.value = false;
  playing.value = false;
  end.value = historyAt.value;
  time.value = event.at;
  choose(event.s.id);
  collapsed.value = false;
  showFunnel.value = false;
}
const detail = computed(() =>
  site.value.nodes.find((n) => n.id === stage.value),
);
const detailPath = computed(() => {
  const path = site.value.journeys.find((steps) => steps.includes(stage.value));
  return path
    ? path
        .slice(0, path.indexOf(stage.value) + 1)
        .map((id) => site.value.nodes.find((n) => n.id === id))
    : [];
});
const visited = computed(() =>
  matches.value.filter((s) => s.events.some((e) => e.node === detail.value)),
);
const nextSteps = computed(() =>
  site.value.nodes
    .map((node) => ({
      node,
      count: visited.value.filter((s) =>
        s.events.some(
          (e, i) => e.node === detail.value && s.events[i + 1]?.node === node,
        ),
      ).length,
    }))
    .filter((step) => step.count),
);
const panel = ref("");
// One menu of the top bar open at a time; a click anywhere else closes it.
const openMenu = ref("");
function closeMenu(event) {
  if (!event.target.closest?.(".topnav")) openMenu.value = "";
}
onMounted(() => document.addEventListener("click", closeMenu));
onUnmounted(() => document.removeEventListener("click", closeMenu));
const panelDialog = ref();
function openPanel(name) {
  panel.value = name;
  panelDialog.value.showModal();
}
const flowDialog = ref();
const edge = ref(null);
const sourceFilter = ref("");
const mapFilter = ref(null);
function openFlow(a, b, test) {
  edge.value = a ? [a, b] : null;
  mapFilter.value = test;
  sourceFilter.value = "";
  flowDialog.value.showModal();
}
const crossing = computed(() =>
  baseSessions.value.filter((s) =>
    mapFilter.value ? mapFilter.value(s) : s.events.length > 1,
  ),
);
function groupRoutes(records, source) {
  const groups = new Map();
  for (const s of records) {
    if (source && source !== s.name) continue;
    const nodes = s.events.map((e) => e.node);
    const key = [s.name, ...nodes.map((n) => n.id)].join("/");
    if (!groups.has(key)) groups.set(key, { key, nodes, first: s, count: 0 });
    groups.get(key).count++;
  }
  return [...groups.values()].sort(
    (a, b) => b.count - a.count || a.key.localeCompare(b.key),
  );
}
const paths = computed(() => groupRoutes(crossing.value, sourceFilter.value));
function openRoute(group) {
  inspectRoute(group.nodes);
}
function followPath(group) {
  choose(group.first.id);
  showFunnel.value = false;
  collapsed.value = false;
  flowDialog.value.close();
}
let timer;
function escape(e) {
  if (
    e.key === "Escape" &&
    !sessionDrawer.value?.open &&
    !historyDialog.value?.open &&
    !flowDialog.value?.open
  ) {
    if (selected.value && !showFunnel.value) selected.value = "";
    else full.value = false;
  }
}
onMounted(() => {
  let prev = performance.now();
  timer = setInterval(() => {
    const stamp = performance.now(),
      delta = (stamp - prev) / 1000;
    prev = stamp;
    wall.value = Date.now();
    if (live.value) time.value = 12 + (stamp - now) / 1000;
    else if (playing.value) {
      time.value = Math.min(end.value, time.value + speed.value * delta);
      if (time.value >= end.value) playing.value = false;
    }
  }, 40);
  window.addEventListener("keydown", escape);
});
onUnmounted(() => {
  clearInterval(timer);

  window.removeEventListener("keydown", escape);
});
function pause() {
  if (live.value) {
    end.value = time.value;
    live.value = false;
    playing.value = false;
    return;
  }
  if (time.value >= end.value)
    time.value = replay.active ? 0 : end.value - 600;
  playing.value = !playing.value;
}
</script>
<template>
  <header>
    <span v-if="screen.publicBase" class="brand"
      ><img :src="LOGO" alt="" />Super Tag</span
    >
    <a v-else class="brand" :href="navHref('overview', screen.siteId)"
      ><img :src="LOGO" alt="" />Super
      Tag</a
    >
    <nav v-if="!screen.publicBase" class="topnav" aria-label="Seções do Super Tag">
      <template v-for="[group, items] in NAV" :key="group + items[0][0]">
        <a
          v-if="!group"
          :href="navHref(items[0][1], screen.siteId)"
          >{{ items[0][0] }}</a
        >
        <details
          v-else
          :open="openMenu === group"
          :class="{ current: items.some((item) => item[1] === null) }"
          @toggle="
            $event.target.open
              ? (openMenu = group)
              : openMenu === group && (openMenu = '')
          "
        >
          <summary>{{ group }}</summary>
          <div class="menu">
            <a
              v-for="[label, path] in items"
              :key="label"
              :href="navHref(path, screen.siteId)"
              :aria-current="path === null ? 'page' : undefined"
              >{{ label }}</a
            >
          </div>
        </details>
      </template>
    </nav>
    <div class="spacer"></div>
    <button
      class="alertToggle"
      :aria-pressed="alertsEnabled"
      @click="alertsEnabled = !alertsEnabled"
    >
      {{ alertsEnabled ? "Silenciar avisos" : "Ativar avisos" }}
    </button>
    <select
      v-if="screen.sites.length > 1"
      aria-label="Site"
      :value="screen.siteId"
      @change="openSite"
    >
      <option v-for="s in screen.sites" :value="s.id">{{ s.domain }}</option>
    </select>
    <span v-else class="siteName">{{ site.domain }}</span>
    <small v-if="screen.publicBase && screen.expiresAt" class="muted"
      >Link válido até
      {{ new Date(screen.expiresAt).toLocaleDateString("pt-BR") }}</small
    >
  </header>
  <main>
    <RotateNotice v-if="phoneUpright" />
    <div class="bar">
      <h1>Supervisão de acessos</h1>
      <span class="demo" :class="{ failed: feed.error || stale, loading: !feed.loaded && !feed.error }">{{
        feed.error ||
        (stale
          ? "Sem atualizar há " + duration(stale) + " · os dados podem estar velhos"
          : feed.loaded
            ? "Ao vivo · " + LAG + " s de atraso"
            : "Carregando acessos…")
      }}</span>
      <div class="tools">
        <button @click="openPanel('robots')">Robôs</button>
        <button v-if="!screen.publicBase" @click="openPanel('share')">Compartilhar</button>
      </div>
      <div class="tabs">
        <button :class="{ active: live }" @click="switchMode(true)">
          Ao vivo</button
        ><button :class="{ active: !live }" @click="switchMode(false)">
          Replay
        </button>
        <button class="themeSwitch" @click="dark = !dark" :aria-pressed="dark">
          {{ dark ? "Tema claro" : "Tema escuro" }}
        </button>
      </div>
    </div>
    <section
      class="metrics"
      :class="{ updating: live || playing }"
      aria-label="Indicadores do dia"
    >
      <div
        v-for="([label, value, type], i) in indicators"
        :key="i"
        :class="{ glowing: type && pulse[type], [type]: type && pulse[type] }"
      >
        <Shine v-if="type && pulse[type]" :key="pulse[type]" :type="type" />
        <small>{{ label }}</small>
        <strong :key="value">{{ value }}</strong>
      </div>
    </section>
    <dialog
      id="sessions"
      class="list sessionDrawer"
      ref="sessionDrawer"
      aria-labelledby="sessionsTitle"
      @click.self="
        $event.clientX > sessionDrawer.getBoundingClientRect().right &&
        sessionDrawer.close()
      "
    >
      <div class="bar">
        <h2 id="sessionsTitle">
          Sessões <em>{{ rows.length }}</em>
        </h2>
        <button aria-label="Fechar sessões" @click="sessionDrawer.close()">
          Fechar
        </button>
      </div>
      <button
        v-if="query || origin || status || stage || reached !== null"
        @click="
          query = '';
          origin = '';
          status = '';
          stage = '';
          reached = null;
        "
      >
        Limpar filtros
      </button>
      <label
        ><input
          v-model="query"
          placeholder="Buscar sessão"
          aria-label="Buscar sessão"
      /></label>
      <select v-model="origin" aria-label="Origem">
        <option value="">Todas as origens</option>
        <option v-for="s in sources">{{ s.name }}</option>
      </select>
      <div class="tabs presence">
        <button :class="{ active: !departed }" @click="departed = false">
          Ativas</button
        ><button :class="{ active: departed }" @click="departed = true">
          Já saíram
        </button>
      </div>
      <select v-model="status" aria-label="Resultado da sessão">
        <option value="">Todos os resultados</option>
        <option>Conversão</option>
        <option value="Sinal">Com sinal de conversão</option>
      </select>
      <select
        v-if="showFunnel"
        v-model="stepFilter"
        aria-label="Etapa do funil"
      >
        <option value="">Todas as etapas</option>
        <optgroup v-for="(step, i) in funnel" :label="step.node.name">
          <option
            v-for="kind in Object.keys(segmentNames).filter(
              (k) =>
                k === 'cohort' ||
                (k === 'exited' ? exits[i].exited.length : step[k].length),
            )"
            :value="i + '-' + kind"
          >
            {{ step.node.name }} · {{ segmentNames[kind] }}
          </option>
        </optgroup>
      </select>
      <button v-if="stage" @click="stage = ''" class="active">
        Limpar etapa ×
      </button>
      <div class="sessionRows" ref="sessionList">
        <p v-if="!rows.length">Nenhuma sessão encontrada.</p>
        <button
          class="row"
          v-for="s in rows.slice(page * 8, page * 8 + 8)"
          :class="{ chosen: focus === s }"
          @click="
            selected = s.id;
            sessionDrawer.close();
          "
        >
          <Mark :type="s.badge" />
          <div>
            {{ s.name }} · {{ s.id }}
            <span v-if="s.remarketing" class="remarketing">Remarketing</span>
            <small>{{ s.device }} · {{ s.visits }} pág.</small>
            <small class="result" :class="s.last.node.type">{{
              s.last.node.name
            }}</small>
          </div>
        </button>
      </div>
      <div class="bar">
        <button aria-label="Anterior" :disabled="!page" @click="page--">
          Anterior</button
        >{{ page + 1 }} / {{ pages || 1
        }}<button
          aria-label="Próxima"
          :disabled="page + 1 >= pages"
          @click="page++"
        >
          Próxima
        </button>
      </div>
    </dialog>
    <div class="layout wideFlow">
      <section class="center" :class="{ full, flat }">
        <div class="bar">
          <button
            class="openSessions"
            aria-haspopup="dialog"
            aria-controls="sessions"
            @click="sessionDrawer.showModal()"
          >
            <svg
              width="17"
              height="17"
              viewBox="0 0 20 20"
              fill="none"
              stroke="currentColor"
              aria-hidden="true"
            >
              <rect x="2" y="3" width="16" height="14" rx="2" />
              <path d="M8 3v14" /></svg
            >{{ status || reached !== null ? "Lista filtrada" : "Sessões" }} ·
            {{ rows.length }}
          </button>
          <h3>
            {{
              showFunnel
                ? "Funil de conversão"
                : departed
                  ? "Última etapa das sessões encerradas"
                  : live
                    ? "Agora no site"
                    : "Replay de acessos"
            }}
          </h3>
          <span class="clock">{{ clock(time) }}</span>
          <label v-if="flows.list.length" class="flowPicker"
            >Fluxo
            <select
              aria-label="Fluxo monitorado"
              :value="flows.id"
              @change="
                navigation = null;
                goal = 0;
                clear();
                selectFlow($event.target.value);
              "
            >
              <option v-for="f in flows.list" :key="f.id" :value="f.id">
                {{ f.observed ? "Jornada observada (automática)" : f.name }}
              </option>
              <option value="">Páginas mais vistas (sem fluxo)</option>
            </select></label
          >
          <div class="spacer"></div>
          <button class="flowAction" @click="openFlow()">
            Principais trajetos</button
          ><button @click="showFunnel = !showFunnel">
            {{ showFunnel ? "Mapa 3D" : "Funil" }}</button
          ><button aria-label="Expandir ou reduzir" @click="full = !full">
            {{ full ? "Reduzir" : "Ampliar" }}
          </button>
        </div>
        <div class="liveResults">
          <div>
            <small>{{
              departed
                ? "Sessões encerradas"
                : live
                  ? "Sessões ativas"
                  : "Sessões no instante"
            }}</small><strong>{{ baseSessions.length }}</strong>
          </div>
          <div class="signals" :class="{ glowing: pulse.Sinal, Sinal: pulse.Sinal }">
            <Shine v-if="pulse.Sinal" :key="pulse.Sinal" type="Sinal" />
            <small>Com sinal de conversão</small>
            <strong>{{ signaled.length }}</strong> ·
            {{ percent(signaled.length, baseSessions.length) }}
            <small>{{
              Object.values(site.outcomes)
                .filter((n) => n.type === "Sinal")
                .map((n) => n.name)
                .join(" · ")
            }}</small>
          </div>
          <div class="confirmed" :class="{ glowing: pulse.Conversão }">
            <Shine v-if="pulse.Conversão" :key="pulse.Conversão" type="Conversão" />
            <small>Conversões confirmadas</small>
            <strong>{{ conversions.length }}</strong> ·
            {{ percent(conversions.length, baseSessions.length) }}
            <small>{{ confirmedNames }}</small>
          </div>
          <button
            v-if="lastResult"
            class="lastResult"
            :class="lastResult.node.type"
            title="Ver a sessão"
            @click="followResult(lastResult)"
          >
            <small>{{
              lastResult.node.type === "Conversão" ? "Última conversão" : "Último sinal"
            }} · {{ clock(lastResult.at) }}</small>
            <b><Mark :type="lastResult.node.id" />{{ lastResult.node.name }}</b>
            <small><Mark :type="lastResult.session.badge" />{{ lastResult.session.name }}</small>
          </button>
        </div>
        <button class="mobileHistory" @click="openHistory">
          Conversões e sinais
        </button>
        <article v-if="focus" class="session" aria-label="Sessão selecionada">
          <div class="sessionTop">
            <div class="who">
              <Mark :type="focus.badge" />
              <div>
                <strong>{{ focus.name }}</strong>
                <span v-if="focus.remarketing" class="remarketing">Remarketing</span>
                <small
                  >{{ focus.id }} ·
                  {{
                    ended ? "Encerrada" : live ? "Online" : "Em replay"
                  }}</small
                >
              </div>
            </div>
            <div class="lastAction" :class="latest.node.type">
              <small>{{
                latest.node.type === "Conversão"
                  ? "Conversão confirmada"
                  : latest.node.type === "Sinal"
                    ? "Sinal de interesse"
                    : ended
                      ? "Última página"
                      : "Página atual"
              }}</small>
              <strong
                ><Mark :type="latest.node.id" />{{ latest.node.name }}</strong
              >
            </div>
            <div class="duration">
              <small
                >{{ focus.visits }}
                {{ focus.visits === 1 ? "página" : "páginas" }} ·
                {{ duration((ended ? focus.end : second) - focus.start) }} de
                sessão</small
              >
              {{
                ended
                  ? "Saiu às " + clock(focus.end)
                  : second === latest.at
                    ? "Atividade agora"
                    : "Atividade há " + duration(second - latest.at)
              }}
            </div>
            <div class="traceActions">
              <button
                class="traceOpen"
                @click="
                  trace.open(focus, ended ? focus.end : second, ended)
                "
              >
                Ver navegação
              </button>
              <button
                :aria-expanded="!collapsed"
                @click="collapsed = !collapsed"
              >
                {{ collapsed ? "Detalhes" : "Recolher" }}
              </button>
              <button
                aria-label="Parar de acompanhar sessão"
                title="Parar de acompanhar sessão"
                @click="selected = ''"
              >
                Fechar
              </button>
            </div>
          </div>

          <dl v-if="!collapsed" class="sessionFacts">
            <div>
              <dt>Campanha</dt>
              <dd>{{ focus.campaign }}</dd>
            </div>
            <div>
              <dt>Dispositivo</dt>
              <dd>
                <Mark v-if="focus.badge === 'M'" type="instagram" />{{
                  focus.device
                }}
                · {{ focus.width }} px ·
                {{ focus.width < 800 ? "Celular" : "Computador" }}
              </dd>
            </div>
            <div>
              <dt>Entrada às {{ clock(focus.start) }}</dt>
              <dd>
                {{ focus.returning ? "Visita recorrente" : "Primeira visita" }}
              </dd>
            </div>
            <div>
              <dt>Última página visitada</dt>
              <dd>
                {{
                  focus.events.filter((e) => e.node.type === "Página").at(-1)
                    ?.node.path || "—"
                }}
              </dd>
            </div>
          </dl>
        </article>
        <p v-else-if="!rows.length">
          Nenhuma sessão encontrada com os filtros atuais.
        </p>
        <Alerts
          :enabled="alertsEnabled && live && !departed"
          :second="second"
          :sessions="baseSessions"
          :class="{ inlineAlerts: !showFunnel }"
          :domain="site.domain"
          @follow="
            (id) => {
              clear();
              choose(id);
              collapsed = false;
              showFunnel = false;
            }
          "
        />
        <JourneyMap
          v-if="!showFunnel"
          :key="site.domain"
          :site="site"
          :sessions="baseSessions"
          :time="time"
          :departed="departed"
          :focus="focus"
          :glowing="glowing"
          :compact="flat"
          @flow="openFlow"
          :ended="ended"
          @close="selected = ''"
          @select="followAvatar"
        />
        <p v-if="showFunnel && !funnel.length" class="emptyBoard">
          {{
            feed.loaded
              ? "Ninguém navegou no site na última hora."
              : "Carregando acessos…"
          }}
        </p>
        <div v-if="showFunnel && funnel.length" class="funnel">
          <div class="bar">
            <label for="routeSelect">Percurso</label>
            <select
              aria-label="Percurso do funil"
              id="routeSelect"
              class="routePicker"
              :value="navigation ? -1 : goal"
              @change="selectGoal"
            >
              <option v-if="navigation" :value="-1" disabled>
                {{
                  navigation
                    .map((id) => site.nodes.find((n) => n.id === id)?.name)
                    .join(" → ")
                }}
              </option>
              <option v-for="(option, i) in options" :value="i">
                {{ option.name }}
              </option>
            </select>
          </div>
          <div class="exitKey">
            <span v-for="item in site.outcomes" :class="item.type"
              ><Mark :type="item.id" />{{ item.name }}</span
            >
            <button
              v-if="wide && !flat && funnel.length > 1"
              @click="preferWide = !preferWide"
            >
              {{ horizontal ? "Ver na vertical" : "Ver na horizontal" }}
            </button>
            <span>{{
              replay.active
                ? "Saídas do site · no período até " + clock(time)
                : "Saídas do site · última hora"
            }}</span>
          </div>
          <div
            class="liveFunnel"
            :class="{ horizontal }"
            :style="{ '--levels': funnel.length }"
          >
            <div
              class="level"
              v-for="(step, i) in funnel"
              :key="step.node.id + i"
              :class="stepGlow(step) && ['glowing', stepGlow(step).type]"
            >
              <div class="stageData">
                <Shine
                  v-if="stepGlow(step)"
                  :key="stepGlow(step).id"
                  :type="stepGlow(step).type"
                />
                <b><Mark :type="step.node.id" />{{ step.node.name }}</b>
                <strong>{{ step.count }}</strong>
                <small
                  >{{ percent(step.count, funnel[0].count) }} da entrada</small
                >
              </div>
              <div class="band" :class="step.node.type" :style="shape(i)"></div>

              <div
                class="decisions"
                :class="{
                  hasSignal: Object.values(site.outcomes).some(
                    (n) => n.type === 'Sinal' && onStep(n.page, step.node.id),
                  ),
                }"
              >
                <div
                  v-if="
                    Object.values(site.outcomes).some(
                      (n) => n.type === 'Sinal' && onStep(n.page, step.node.id),
                    )
                  "
                  class="signalCount"
                  :title="
                    step.signals.length +
                    ' de ' +
                    step.count +
                    ' sessões nesta etapa com sinal'
                  "
                >
                  <span>Com sinal</span
                  ><b>{{ percent(step.signals.length, step.count) }}</b>
                </div>
                <template v-if="i < funnel.length - 1">
                  <div
                    v-for="kind in ['advanced', 'waiting', 'away'].filter(
                      (k) => step[k].length || k === 'advanced',
                    )"
                    :class="kind"
                  >
                    <span>{{
                      {
                        advanced: "Avançaram",
                        waiting: "Nesta etapa",
                        away: "Outra rota",
                        exited: "Saíram do site",
                      }[kind]
                    }}</span><b>{{ step[kind].length }}</b>
                  </div>
                  <div
                    class="exitCount"
                    :title="
                      exits[i].exited.length +
                      ' saídas de ' +
                      exits[i].count +
                      ' sessões encerradas que passaram pela etapa'
                    "
                  >
                    <span>Saídas</span
                    ><b>{{
                      percent(exits[i].exited.length, exits[i].count)
                    }}</b>
                  </div>
                  <small
                    >{{ percent(step.advanced.length, step.count) }} de
                    avanço</small
                  >
                </template>
                <div v-else :class="step.node.type">
                  {{
                    step.node.type === "Conversão"
                      ? "Conversões"
                      : step.node.type === "Sinal"
                        ? "Cliques"
                        : "Chegaram"
                  }}
                  <b>{{ step.count }}</b>
                </div>
              </div>
            </div>
            <FunnelPeople
              :horizontal="horizontal"
              :glowing="glowing"
              :compact="flat"
              :steps="funnel"
              :exits="exits"
              @inspect-exit="inspectExit"
              :time="time"
              :focus="focus"
              :departed="departed"
              @select="choose"
            />
          </div>
          <div class="bar summary">
            <span
              >{{
                funnel.at(-1).node.type === "Sinal"
                  ? "Taxa de clique"
                  : funnel.at(-1).node.type === "Conversão"
                    ? "Conversão do funil"
                    : "Chegaram à última etapa"
              }}
              <b>{{ percent(funnel.at(-1).count, funnel[0].count) }}</b></span
            >
          </div>
          <small>{{
            reached === null
              ? "Avatares por amostra. Selecione uma pessoa para acompanhar a sessão."
              : "Sessões filtradas em " + funnel[reached]?.node.name + "."
          }}</small>
        </div>
        <div class="legend">
          <span v-for="s in sources">
            <Mark :type="s.badge" />{{ s.name }} ·
            {{ baseSessions.filter((p) => p.name === s.name).length }}
          </span>
        </div>

        <div class="detail" v-if="detail">
          <div class="bar">
            <b>Detalhes da etapa</b
            ><button aria-label="Fechar detalhes" @click="stage = ''">×</button>
          </div>
          <h3>{{ detail.name }}</h3>
          <small>{{ detail.path }}</small>
          <button
            v-if="detailPath.length > 1"
            @click="inspectRoute(detailPath)"
          >
            Funil até esta etapa
          </button>
          <p>{{ visited.length }} passaram · {{ rows.length }} aqui</p>
          <b>Origens nesta etapa</b>
          <div class="bar" v-for="source in sources">
            <small><Mark :type="source.badge" />{{ source.name }}</small
            >{{ rows.filter((s) => s.name === source.name).length }}
          </div>
          <p><b>Próximos passos observados</b></p>
          <button
            class="row"
            v-for="step in nextSteps"
            @click="stage = step.node.id"
          >
            {{ step.node.name }} · {{ step.count }}
          </button>
          <small v-if="!nextSteps.length">Sem transição posterior</small>
        </div>
        <div class="player">
          <button
            @click="pause"
            :aria-label="playing ? 'Pausar' : 'Reproduzir'"
          >
            {{ playing ? "Pausar" : "Reproduzir" }}</button><template
            v-if="!live"
            ><select
              aria-label="Período do replay"
              :value="replay.window"
              :disabled="replay.loading"
              @change="chooseReplay($event.target.value)"
            >
              <option v-for="[value, label] in PERIODS" :value="value">
                {{ label }}
              </option></select
            ><div class="timeline">
              <div v-if="replay.active" class="activity" aria-hidden="true">
                <i
                  v-for="(bucket, n) in replay.buckets"
                  :key="n"
                  :class="{
                    confirmed: bucket.confirmed,
                    signal: !bucket.confirmed && bucket.signals,
                  }"
                  :style="{
                    height:
                      Math.max(
                        bucket.visits ? 8 : 0,
                        (bucket.visits / activityPeak) * 100,
                      ) + '%',
                  }"
                ></i>
              </div>
              <input
                aria-label="Linha do tempo"
                type="range"
                :min="rangeStart"
                :max="end"
                :step="replay.active ? 1 : 0.05"
                v-model.number="time"
                @input="playing = false"
              />
            </div>
            <small class="when">{{ clock(time) }}</small>
            <small v-if="replay.loading">Lendo o período…</small>
            <small v-else-if="replay.error" class="bad">{{ replay.error }}</small>
            <small v-else-if="replay.active"
              >{{ replay.count.toLocaleString("pt-BR") }} visitas<template
                v-if="replay.truncated"
              >
                (as mais recentes)</template
              ></small
            ><select aria-label="Velocidade" v-model="speed">
              <option v-for="v in speeds" :value="v">
                {{ v }}×
              </option></select
            ><button @click="switchMode(true)">Voltar ao vivo</button></template
          ><small v-else
            >Atualiza a cada 10 s · mostra o site {{ LAG }} s atrás</small
          >
        </div>
      </section>
    </div>
    <button class="historyTrigger" @click="openHistory">
      Conversões e sinais
    </button>
    <dialog
      class="eventDrawer"
      ref="historyDialog"
      aria-labelledby="history-title"
      @click.self="historyDialog.close()"
    >
      <div class="drawerTop">
        <div class="bar">
          <h2 id="history-title">Conversões e sinais</h2>
          <button @click="historyDialog.close()">Fechar</button>
        </div>
        <small
          >{{ site.domain }} · {{ clock(historyAt - span) }} –
          {{ clock(historyAt) }}</small
        >
        <div class="bar">
          <select aria-label="Tipo de evento" v-model="historyType">
            <option value="">Todos os eventos</option>
            <option value="Conversão">Conversões</option>
            <option value="Sinal">Sinais</option>
          </select>
          <button
            @click="
              historyAt = second;
              historyDialog.scrollTop = 0;
            "
          >
            Atualizar
          </button>
        </div>
        <small
          >{{ visibleEvents.length }} eventos · Selecione para abrir o
          replay</small
        >
      </div>
      <div class="eventRows">
        <button
          v-for="e in visibleEvents"
          :key="e.s.id + e.node.id"
          class="eventLine"
          @click="replayEvent(e)"
        >
          <span
            ><b :class="e.type"><Mark :type="e.node.id" />{{ e.name }}</b
            ><small
              ><Mark :type="e.s.badge" />{{ e.s.name }} · {{ e.s.id }}</small
            ><span v-if="e.s.remarketing" class="remarketing">Remarketing</span></span
          >
          <span
            >{{ clock(e.at) }}<small>{{ e.type }}</small></span
          >
        </button>
        <p v-if="!visibleEvents.length">Nenhum evento nesse intervalo.</p>
      </div>
    </dialog>
    <SessionTrace ref="trace" />
    <dialog
      class="eventDrawer"
      ref="panelDialog"
      aria-labelledby="panel-title"
      @click.self="panelDialog.close()"
      @close="panel = ''"
    >
      <div class="drawerTop">
        <div class="bar">
          <h2 id="panel-title">
            {{ panel === "robots" ? "Robôs e vindos de IA" : "Link público" }}
          </h2>
          <button @click="panelDialog.close()">Fechar</button>
        </div>
      </div>
      <RobotsPanel v-if="panel === 'robots'" :open="panel === 'robots'" />
      <ShareLink v-else-if="panel === 'share'" :open="panel === 'share'" />
    </dialog>
    <dialog ref="flowDialog" aria-labelledby="flows-title">
      <div class="bar">
        <h2 id="flows-title">
          {{
            edge
              ? edge
                  .filter(Boolean)
                  .map((n) => n.name)
                  .join(" → ")
              : "Principais trajetos"
          }}
        </h2>
        <button @click="flowDialog.close()">Fechar</button>
      </div>
      <small
        >{{ site.domain }} ·
        {{ departed ? "Sessões encerradas" : live ? "Ao vivo" : "Replay" }} ·
        {{ clock(time) }} · {{ crossing.length }} sessões no fluxo</small
      >
      <div class="sourceList">
        <button @click="sourceFilter = ''" :aria-pressed="!sourceFilter">
          Todas as origens
        </button>
        <button
          v-for="source in sources"
          :aria-pressed="sourceFilter === source.name"
          @click="sourceFilter = source.name"
        >
          <Mark :type="source.badge" />{{ source.name }} ·
          {{ crossing.filter((s) => s.name === source.name).length }}
        </button>
      </div>
      <button
        v-if="edge && edge[1] && edge[0].col === 1 && edge[1].col === 2"
        class="showRoute"
        @click="inspectRoute(edge)"
      >
        Abrir funil deste trecho
      </button>
      <div class="journey headerRow">
        <span>Origem</span><span>Etapas percorridas</span><span>Sessões</span
        ><span>Detalhe</span>
      </div>
      <div class="journey" v-for="group in paths" :key="group.key">
        <b><Mark :type="group.first.badge" />{{ group.first.name }}</b>
        <span class="steps"
          ><span v-for="(node, i) in group.nodes" :class="node.type"
            >{{ i ? "→ " : "" }}{{ node.name }}</span
          ></span
        >
        <strong>{{ group.count }}</strong><span class="journeyActions"
          ><button v-if="group.nodes.length > 1" @click="openRoute(group)">
            Funil</button
          ><button @click="followPath(group)">
            Seguir {{ group.first.id }}
          </button></span
        >
      </div>
      <p v-if="!paths.length">
        Nenhuma sessão nessa rota com os filtros atuais.
      </p>
    </dialog>
  </main>
</template>
