<script setup>
import { computed, ref, onMounted, onUnmounted } from "vue";
import { startWorld } from "./world";
import { sources } from "./sites";
import Mark from "./Mark.vue";
import SessionPath from "./SessionPath.vue";
const replay = ref();
import HeadMark from "./HeadMark.vue";
import Shine from "./Shine.vue";
const props = defineProps([
  "site",
  "sessions",
  "focus",
  "time",
  "departed",
  "ended",
  "glowing",
  "compact",
]);
const glowOf = (id) => props.glowing?.find((mark) => mark.id === id)?.type;
const emit = defineEmits(["select", "flow", "close"]);
const host = ref(),
  small = ref(false),
  fallback = ref(false);
const headings = ["Origens", "1ª navegação", "2ª navegação", "Resultado"];
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
const catalogs = computed(() => {
  const pages = props.site.nodes.filter((n) => n.type === "Página");
  const columns = [sources.map((s) => ({ id: s.badge, name: s.name }))];
  for (const index of [0, 1]) {
    // Pages seen at this step of the visits on screen, so every visit has its column.
    const ids = new Set(
      props.sessions.map(
        (s) => s.events.filter((e) => e.node.type === "Página")[index]?.node.id,
      ),
    );
    columns.push(pages.filter((n) => ids.has(n.id)));
  }
  columns.push(
    Object.values(props.site.outcomes).sort(
      (a, b) => Number(a.type === "Conversão") - Number(b.type === "Conversão"),
    ),
  );
  return columns;
});
function location(col, row, length) {
  const rows = Math.max(...catalogs.value.map((items) => items.length));
  const slot =
    length === 1
      ? Math.floor((rows - 1) / 2)
      : Math.round((row * (rows - 1)) / (length - 1));
  const level = (slot + 0.5) / rows;
  return small.value
    ? { x: 61, y: col * 25 + 7 + slot * 5 }
    : { x: col === 0 ? 17 : 12.5 + 25 * col, y: 13 + 84 * level };
}
// Tall enough for every line of the fullest column; on a phone lying down it starts from what the screen has.
const frameHeight = computed(() => {
  if (small.value || props.focus) return undefined;
  const rows = Math.max(1, ...catalogs.value.map((items) => items.length));
  return (props.compact ? Math.max(innerHeight - 160, rows * 66) : Math.max(650, rows * 76)) + "px";
});
const nodes = computed(() =>
  catalogs.value.flatMap((items, col) =>
    items.map((n, row) => ({
      ...n,
      col,
      key: col + "-" + n.id,
      ...location(col, row, items.length),
    })),
  ),
);
function project(s) {
  const pages = s.events.filter((e) => e.node.type === "Página").slice(0, 2);
  const marks = [
    { id: s.badge, at: s.start },
    ...pages.map((e) => ({ id: e.node.id, at: e.at })),
  ];

  const result = marks.map((mark, col) => ({
    ...nodes.value.find((n) => n.col === col && n.id === mark.id),
    at: mark.at,
  }));
  for (const outcome of s.outcomes)
    result.push({
      ...nodes.value.find((n) => n.col === 3 && n.id === outcome.node.id),
      at: outcome.at,
    });
  return result.filter((node) => node.key);
}
const data = computed(() => {
  const routes = new Map(),
    counts = new Map();
  const paths = props.sessions.map((s) => {
    const path = project(s);
    path.forEach((node, i) => {
      counts.set(node.key, (counts.get(node.key) || 0) + 1);
      if (!i) return;
      const from = path[i - 1],
        key = from.key + "/" + node.key;
      if (!routes.has(key)) routes.set(key, { key, from, to: node, count: 0 });
      routes.get(key).count++;
    });
    return { s, path };
  });
  return {
    paths,
    counts,
    routes: [...routes.values()].sort((a, b) => a.count - b.count),
  };
});
// The path command and the avatar use the same cubic control points.
function controls(a, b) {
  if (small.value) {
    const rail = 71 + Math.min(36, Math.abs(b.y - a.y) * 0.73);
    return [a, { x: rail, y: a.y }, { x: rail, y: b.y }, b];
  }
  if (a.col === b.col) return [a, { x: 101, y: a.y }, { x: 101, y: b.y }, b];
  const mid = (a.x + b.x) / 2;
  if (b.col - a.col > 1) return [a, { x: mid, y: 27 }, { x: mid, y: 27 }, b];
  return [a, { x: mid + 6, y: a.y }, { x: mid - 6, y: b.y }, b];
}
function curve(a, b) {
  return controls(a, b)
    .map((n, i) => (i === 0 ? "M" : i === 1 ? "C" : " ") + n.x + "," + n.y)
    .join(" ");
}
function along(a, b, t) {
  const weights = [
    (1 - t) ** 3,
    3 * t * (1 - t) ** 2,
    3 * t * t * (1 - t),
    t ** 3,
  ];
  const points = controls(a, b);
  const value = (k) => points.reduce((sum, n, i) => sum + n[k] * weights[i], 0);
  return { x: value("x"), y: value("y") };
}
function pos(n) {
  return { left: n.x + "%", top: n.y + "%" };
}
function open(a, b) {
  emit("flow", a, b, (s) => {
    const path = project(s);
    return path.some(
      (n, i) => n.key === a.key && (!b || path[i + 1]?.key === b.key),
    );
  });
}
function pick(n) {
  open(n);
}
const hover = ref("");
/** The routes walked by whoever just reached a result: they light up to the card of that result. */
const goldRoutes = computed(() => {
  const keys = new Map();
  for (const { s, path } of data.value.paths) {
    const type = glowOf(s.id);
    if (!type) continue;
    path.forEach((node, i) => {
      const key = i && path[i - 1].key + "/" + node.key;
      if (key && keys.get(key) !== "Conversão") keys.set(key, type);   // a route both walked shows the conversion
    });
  }
  return keys;
});
const nodeGlow = (n) => n.col === 3 && props.glowing?.find((mark) => mark.node === n.id);
const activePath = computed(() => (props.focus ? project(props.focus) : []));
function lit(r) {
  if (!props.focus && hover.value)
    return (
      r.key === hover.value || [r.from.key, r.to.key].includes(hover.value)
    );
  return activePath.value.some(
    (n, i) => n.key === r.from.key && activePath.value[i + 1]?.key === r.to.key,
  );
}
const width = ref(1000);
const height = ref(690);
// Lane allocation depends on the session, never on the latest sort order.
// Who keeps a place when there is not room for all: the person followed, then whoever just converted.
const weight = (s) => (s === props.focus ? 2 : glowOf(s.id) ? 1 : 0);
const sample = computed(() => {
  const lanes = new Map();
  const limit = small.value ? 1 : 3;
  for (const item of data.value.paths) {
    const target = item.path.at(-1);
    const slot = item.s.i % limit;
    const key = target.key + "/" + slot;
    const current = lanes.get(key);
    if (
      !current ||
      weight(item.s) > weight(current.s) ||
      (weight(item.s) === weight(current.s) && item.s.i < current.s.i)
    )
      lanes.set(key, { ...item, slot: slot - (limit - 1) / 2 });
  }
  return [...lanes.values()];
});
const actors = computed(() => {
  const moving = [];
  const resting = [];
  const visible = [];
  for (const item of data.value.paths) {
    const { s, path } = item;
    const target = path.at(-1);
    const elapsed = props.time - target.at;
    if (
      !reduced &&
      !props.departed &&
      elapsed >= 0 &&
      elapsed < 2.8 &&
      (s.rank < 47 || s === props.focus || sample.value.some((a) => a.s === s))
    )
      moving.push({
        ...item,
        slot: sample.value.find((a) => a.s === s)?.slot ?? 0,
      });
  }
  for (const item of sample.value) {
    if (!moving.some((m) => m.s === item.s)) resting.push(item);
  }
  if (
    props.focus &&
    !data.value.paths.some((item) => item.s.id === props.focus.id)
  ) {
    resting.push({ s: props.focus, path: activePath.value, slot: 0 });
  }
  const used = new Set();
  for (const { s, path, slot } of [...moving, ...resting].sort(
    (a, b) => weight(b.s) - weight(a.s),
  )) {
    const target = path.at(-1);
    const from = path.at(-2) || target;
    const p =
      reduced || props.departed
        ? 1
        : Math.max(0, Math.min(1, (props.time - target.at) / 2.8));
    const selected = s === props.focus;
    const key = from.key + "/" + target.key + "/" + target.at;
    if (p < 1 && used.has(key)) continue;
    used.add(key);
    const pt = along(from, target, p);
    const after = along(from, target, Math.min(1, p + 0.01));
    const x =
      pt.x +
      p ** 6 * slot * (small.value ? 0 : Math.min(5, 3900 / width.value));
    const y = pt.y;
    if (
      visible.some(
        (a) =>
          Math.abs(a.x - x) * width.value < 3450 &&
          Math.abs(a.y - y) * height.value < 4600,
      )
    )
      continue;
    visible.push({
      ...s,
      x,
      y,
      walking: p < 1,
      progress: p,
      selected,
      muted: !!props.focus && !selected,
      marker: p === 1 ? s.marker : null,
      glow: glowOf(s.id),
      scale: small.value || props.compact ? 0.52 : 0.61,
      direction:
        p === 1
          ? 0.35
          : Math.atan2(
              (after.x - pt.x) * width.value,
              (after.y - pt.y) * height.value,
            ),
    });
  }
  return visible;
});
let dispose;
const observer = new ResizeObserver(([entry]) => {
  width.value = entry.contentRect.width;
  height.value = entry.contentRect.height;
  small.value = width.value < (props.compact ? 520 : 750);
});
onMounted(() => {
  observer.observe(host.value);
  dispose = startWorld(host.value, () =>
    props.focus ? replay.value?.actors || [] : actors.value,
  );
  fallback.value = !dispose;
});
onUnmounted(() => {
  observer.disconnect();
  dispose?.();
});
</script>
<template>
  <div class="mapFrame" :class="{ narrow: small, following: !!focus }" :style="{ height: frameHeight }">
    <SessionPath
      v-if="focus"
      :key="focus.id"
      ref="replay"
      :session="focus"
      :time="Math.floor(time)"
      :ended="ended"
      :fallback="fallback"
      @close="emit('close')"
    />
    <template v-if="!focus">
      <div
        v-for="(name, i) in compact ? headings.slice(0, 3) : headings"
        class="colTitle"
        :class="{ sourceHeading: i === 0 }"
        :style="
          small
            ? { top: i * 25 + '%', left: '3%' }
            : { left: i * 25 + '%', width: '25%' }
        "
      >
        {{ name }}
      </div>
    </template>
    <svg
      viewBox="0 0 100 100"
      preserveAspectRatio="none"
      class="wires"
      :class="{ tracing: hover || focus }"
    >
      <g
        v-for="r in data.routes"
        :key="r.key"
        :class="[r.to.type, { lit: lit(r) }, goldRoutes.has(r.key) && 'gold ' + goldRoutes.get(r.key) + 'Route']"
        @mouseenter="hover = r.key"
        @mouseleave="hover = ''"
        @click="open(r.from, r.to)"
      >
        <title>
          {{ r.from.name }} → {{ r.to.name }} · {{ r.count }} sessões
        </title>
        <path :d="curve(r.from, r.to)" stroke="transparent" stroke-width="19" />
        <path
          :d="curve(r.from, r.to)"
          stroke="currentColor"
          :stroke-width="1.5 + Math.sqrt(r.count) * 0.55"
        />
      </g>
    </svg>
    <template v-if="!focus">
      <button
        class="place"
        v-for="n in nodes"
        :key="n.key"
        :class="[
          n.type,
          {
            sourceLabel: n.col === 0,
            resultLabel: n.col === 3,
            onPath: activePath.some((k) => k.key === n.key),
            glowing: nodeGlow(n),
          },
        ]"
        :style="pos(n)"
        @mouseenter="hover = n.key"
        @mouseleave="hover = ''"
        @click="pick(n)"
      >
        <Shine v-if="nodeGlow(n)" :key="nodeGlow(n).id" :type="n.type" />
        <span><Mark :type="n.id" />{{ n.name }}</span>
        <b>{{ data.counts.get(n.key) || 0 }}</b>
      </button>
      <button
        v-for="r in data.routes"
        :key="r.key"
        class="routeHit"
        :class="{ mutedRoute: (hover || focus) && !lit(r) }"
        @mouseenter="hover = r.key"
        @mouseleave="hover = ''"
        :title="r.from.name + ' → ' + r.to.name"
        :style="pos(along(r.from, r.to, 0.5))"
        @click="open(r.from, r.to)"
        :aria-label="
          r.from.name +
          ' para ' +
          r.to.name +
          ' · ' +
          r.count +
          (r.count === 1 ? ' sessão' : ' sessões')
        "
      >
        {{ small ? "↓" : "›" }}
      </button>

      <button
        v-for="s in actors"
        class="person"
        :class="[{ faded: focus && !s.selected, glowing: s.glow }, s.glow]"
        :title="s.name + ' · ' + s.id + ' · ' + s.last.node.name"
        :key="s.id"
        :style="pos(s)"
        :aria-label="'Seguir ' + s.id"
        @click="emit('select', s.id)"
      >
        <Shine v-if="s.glow" :type="s.glow" /><HeadMark :actor="s" /><b v-if="fallback">{{ s.letter }}</b
        ><span v-if="s.selected">{{ s.id }}</span>
      </button>
    </template>
    <div class="world" ref="host"></div>
  </div>
  <small v-if="!focus"
    >{{ sessions.length }} sessões · Pessoas por amostra · Uma sessão pode ter
    sinal e conversão. Selecione uma rota para ver as páginas
    intermediárias.</small
  >
</template>
<style scoped>
.mapFrame {
  height: 650px;
  background: var(--ground);
  position: relative;
  border-radius: 8px;
}
.colTitle {
  position: absolute;
  top: 12px;
  text-align: center;
  font-size: 14px;
  font-weight: 600;
}
.wires {
  position: absolute;
  width: 100%;
  height: 100%;
  inset: 0;
  fill: none;
  overflow: visible;
}
.wires path {
  vector-effect: non-scaling-stroke;
  pointer-events: stroke;
  cursor: pointer;
}
.wires g {
  color: #6996c7;
  opacity: 0.65;
}
.wires .Conversão {
  color: var(--green);
}
.wires g.gold {
  color: #f0a800;
  opacity: 1;
}
.wires g.gold.SinalRoute {
  color: var(--accent);
}
.wires g.gold path:last-child {
  stroke-width: 5px;
}
@media (prefers-reduced-motion: no-preference) {
  .wires g.gold path:last-child {
    stroke-dasharray: 14 8;
    animation: runRoute 0.7s linear infinite;
  }
}
@keyframes runRoute {
  to {
    stroke-dashoffset: -22;
  }
}
.wires g:hover {
  opacity: 1;
  color: var(--accent);
}
.place {
  position: absolute;
  --gap: 34px;
  transform: translate(-50%, calc(-100% - var(--gap)));
  width: 21%;
  max-width: 200px;
  height: 32px;
  line-height: 1.15;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  text-align: left;
  padding: 0;
  font-size: 13px;
}
.place b {
  font-size: 18px;
}
.mapFrame button.place:not(.sourceLabel) {
  justify-content: center;
  gap: 9px;
  font-weight: 500;
}
.mapFrame .place b {
  font-variant-numeric: tabular-nums;
  font-weight: 650;
}
.mapFrame button.place.Conversão {
  color: var(--green);
}
.mapFrame button.place:hover span {
  text-decoration: underline;
  text-underline-offset: 3px;
}
.routeHit {
  z-index: 7;
  position: absolute;
  transform: translate(-50%, -50%);
  padding: 0;
  width: 20px;
  height: 20px;
  min-height: 0;
  border-radius: 50%;
  line-height: 16px;
  font-size: 18px;
}
.person {
  height: 36px;
}
.narrow {
  height: 1440px;
}
.narrow .place {
  font-size: 12px;
}
.narrow .colTitle {
  margin-top: 10px;
}
.wires.tracing g:not(.lit) {
  opacity: 0.12;
}
.wires g.lit {
  opacity: 1;
  color: var(--accent);
}
.wires g.lit.Conversão {
  color: var(--green);
}

.mapFrame .person {
  z-index: 8;
}
.mapFrame {
  isolation: isolate;
}
.routeHit.mutedRoute {
  opacity: 0.25;
}

.mapFrame:not(.narrow) .sourceHeading {
  text-align: left;
  padding-left: 2%;
}
.mapFrame button.place {
  background: transparent !important;
  border: 0;
  box-shadow: none;
  padding: 0;
}
.mapFrame:not(.narrow) .sourceLabel {
  width: 14%;
  max-width: none;
  transform: translate(calc(-100% - 14px), -50%);
}
.sourceLabel span {
  display: flex;
  align-items: center;
  gap: 5px;
}
.mapFrame .place:hover,
.mapFrame .place.onPath {
  color: var(--accent);
}
.place.resultLabel {
  --gap: 55px;
}
.place::after,
.place::before {
  content: "";
  position: absolute;
  pointer-events: none;
}
.place::before {
  left: 50%;
  top: 100%;
  height: var(--gap);
  border-left: 1px dotted #94a9be88;
}
.place::after {
  left: 50%;
  top: calc(100% + var(--gap));
  transform: translate(-50%, -50%);
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #749ac4;
  box-shadow: 0 0 0 2px var(--ground);
}
.place.Conversão::after {
  background: var(--green);
}
.mapFrame:not(.narrow) .sourceLabel::before {
  display: none;
}
.mapFrame:not(.narrow) .sourceLabel::after {
  left: calc(100% + 14px);
  top: 50%;
}
.place:hover::after,
.place.onPath::after {
  background: var(--accent);
}
.narrow .sourceLabel {
  --gap: 12px;
  height: 38px;
}
.narrow .resultLabel {
  height: 48px;
  --gap: 54px;
}
.mapFrame.narrow button.place:not(.person) {
  justify-content: space-between;
  width: 52%;
  max-width: none;
  height: 48px;
  transform: translate(calc(-100% - 22px), -50%);
}
.narrow .place::before {
  display: none;
}
.narrow .place::after {
  top: 50%;
  left: calc(100% + 22px);
}
.narrow .sourceLabel span {
  gap: 1px;
}
.narrow .place b {
  font-size: 15px;
}
.narrow .colTitle {
  margin-top: 14px;
}
.following .place:not(.onPath),
.following .person.faded {
  opacity: 0.22;
}
.following .place:hover,
.following .person.faded:hover {
  opacity: 1;
}
.following .wires g.lit path:last-child {
  stroke-width: 4px;
}
.following .wires g:not(.lit) {
  opacity: 0.08;
}
.following .wires {
  opacity: 0.055;
  pointer-events: none;
}
.following .wires path {
  pointer-events: none;
}
.following .world {
  z-index: 3;
}
.mapFrame.following {
  height: auto;
  scroll-margin-top: 12px;
}
</style>
