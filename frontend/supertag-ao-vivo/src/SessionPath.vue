<script setup>
import { computed, ref, onMounted, onUnmounted, watch, nextTick } from "vue";
import HeadMark from "./HeadMark.vue";
import { sessionSteps } from "./sessionSteps";
import Mark from "./Mark.vue";
import { clock } from "./sites";
const props = defineProps(["session", "ended", "fallback", "time"]);
const steps = computed(() => {
  const s = props.session;
  const entries = sessionSteps(s, props.ended ? s.end : props.time).map(
    (e) => ({
      ...e,
      id: e.node.id,
      name: e.node.name,
      type: e.outcome?.type || e.node.type,
      detail: e.page ? e.node.path : e.node.type,
    }),
  );
  if (props.ended && !entries.some((e) => e.type === "Conversão"))
    entries.push({
      at: s.end,
      name: "Saiu do site",
      type: "Saída",
      detail: "Sessão encerrada",
    });
  return [
    { id: s.badge, at: s.start, name: s.name, detail: "Origem" },
    ...entries,
  ];
});
defineEmits(["close"]);
const root = ref(),
  width = ref(1000),
  phase = ref(0),
  paused = ref(false),
  speed = ref(1);
const compact = computed(() => width.value < 670);
const columns = computed(() => (compact.value ? 2 : width.value < 970 ? 3 : 4));
const stride = computed(() => (compact.value ? 194 : 182));
const top = computed(() => (compact.value ? 155 : 100));
const height = computed(
  () =>
    top.value +
    Math.max(1, Math.ceil(steps.value.length / columns.value)) * stride.value +
    16,
);
const points = computed(() =>
  steps.value.map((step, i) => {
    const row = Math.floor(i / columns.value),
      index = i % columns.value;
    const x =
      ((row % 2 ? columns.value - index - 0.5 : index + 0.5) * width.value) /
      columns.value;
    return {
      ...step,
      x,
      y: top.value + row * stride.value + stride.value * 0.44,
    };
  }),
);
const current = computed(() =>
  Math.min(steps.value.length - 1, Math.floor(phase.value)),
);
const finished = computed(() => current.value === steps.value.length - 1);
const terminal = computed(
  () => props.ended || steps.value.at(-1).type === "Conversão",
);
const stop = computed(() => points.value[current.value]);
const hold = computed(() => (stop.value.page ? 0.7 : 0.3));
const fraction = computed(() =>
  Math.min(
    1,
    Math.max(0, (phase.value - current.value - hold.value) / (1 - hold.value)),
  ),
);
function segment(a, b, t) {
  const bend =
    a.y !== b.y
      ? (((a.x > width.value / 2 ? 1 : -1) * width.value) / columns.value) *
        0.43
      : 0;
  const x = a.x + (b.x - a.x) * t + 3 * t * (1 - t) * bend;
  const y = a.y + (b.y - a.y) * t * t * (3 - 2 * t);
  return { x, y };
}
function line(a, b, t = 1) {
  const pt = segment(a, b, t);
  const start = "M" + a.x + " " + a.y;
  if (a.y === b.y) return start + " L" + pt.x + " " + pt.y;
  // Subdivide the cubic at the avatar position for the completed section.
  const bend =
    (((a.x > width.value / 2 ? 1 : -1) * width.value) / columns.value) * 0.43;
  return (
    start +
    " C" +
    [
      a.x + t * bend,
      a.y,
      a.x + (2 * t - t * t) * bend,
      a.y + t * t * (b.y - a.y),
      pt.x,
      pt.y,
    ].join(" ")
  );
}
const actors = computed(() => {
  const i = current.value,
    a = points.value[i],
    b = points.value[i + 1] || a,
    t = fraction.value;
  const pt = segment(a, b, t),
    next = segment(a, b, t + 0.001);
  return [
    {
      ...props.session,
      x: (100 * pt.x) / width.value,
      y: (100 * pt.y) / height.value,
      walking: t > 0,
      phase: (current.value + t) * 11,
      selected: true,
      scale: compact.value ? 0.7 : 0.86,
      direction: t > 0 ? Math.atan2(next.x - pt.x, next.y - pt.y) : 0.25,
    },
  ];
});
defineExpose({ actors });
const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
let frame, last;
function tick(now) {
  const dt = Math.min(100, now - (last || now));
  last = now;
  if (!paused.value && !finished.value)
    phase.value = Math.min(
      steps.value.length - 1,
      phase.value + (dt * speed.value) / (stop.value.page ? 3400 : 1400),
    );
  frame = requestAnimationFrame(tick);
}
function restart() {
  phase.value = 0;
  paused.value = false;
}
function jump(i) {
  phase.value = i;
  paused.value = true;
}
watch(
  () => steps.value.length,
  (n) => (phase.value = Math.min(phase.value, n - 1)),
);
const observer = new ResizeObserver(
  ([entry]) => (width.value = entry.contentRect.width),
);
onMounted(() => {
  width.value = root.value.clientWidth;
  observer.observe(root.value);
  if (reduce) {
    phase.value = steps.value.length - 1;
    paused.value = true;
  }
  nextTick(() =>
    root.value?.scrollIntoView({ block: "start", behavior: "instant" }),
  );
  frame = requestAnimationFrame(tick);
});
onUnmounted(() => {
  observer.disconnect();
  cancelAnimationFrame(frame);
});
</script>
<template>
  <div
    class="walk"
    ref="root"
    :style="{ height: height + 'px' }"
    :class="{ compact }"
  >
    <div class="tools">
      <div>
        <strong>Trajeto de {{ session.id }}</strong
        ><small
          >{{ current + 1 }} de {{ steps.length }} ·
          {{
            finished
              ? terminal
                ? "Trajeto concluído"
                : "Aguardando atividade"
              : paused
                ? "Pausado"
                : "Reproduzindo"
          }}</small
        >
      </div>
      <div class="controls">
        <button v-if="!finished" @click="paused = !paused">
          {{ paused ? "Continuar" : "Pausar trajeto" }}
        </button>
        <button @click="restart">Reiniciar</button>
        <select v-model.number="speed" aria-label="Velocidade do trajeto">
          <option v-for="n in [1, 2, 4]" :value="n">{{ n }}×</option>
        </select>
        <button @click="$emit('close')">Voltar ao mapa</button>
      </div>
    </div>
    <svg class="track" width="100%" height="100%" aria-hidden="true">
      <g v-for="(b, i) in points.slice(1)" :key="i">
        <path :d="line(points[i], b)" stroke="var(--line)" stroke-width="5" />
        <path
          v-if="i < current || (i === current && fraction > 0)"
          :d="line(points[i], b, i < current ? 1 : fraction)"
          :stroke="b.type === 'Conversão' ? 'var(--green)' : 'var(--accent)'"
          stroke-width="4"
        />
      </g>
    </svg>
    <button
      v-for="(p, i) in points"
      class="stop"
      :class="[p.type, { passed: i <= current }]"
      :key="i"
      :aria-current="i === current ? 'step' : undefined"
      :style="{
        left: p.x + 'px',
        top: p.y + 'px',
        width: (width / columns) * 0.85 + 'px',
      }"
      @click="jump(i)"
    >
      <b>{{ i + 1 }}</b>
      <strong><Mark v-if="p.id" :type="p.id" />{{ p.name }}</strong>
      <small>{{ clock(p.at) }} · {{ p.detail }}</small>
    </button>
    <div
      class="walkerNote"
      :style="{ left: actors[0].x + '%', top: actors[0].y + '%' }"
    >
      <HeadMark v-if="stop.outcome" :actor="{ marker: stop.outcome }" />
      <div
        v-if="!fraction && (stop.page || stop.outcome)"
        :key="current"
        class="speech"
        :class="{ reverse: stop.x > width / 2 }"
      >
        <template v-if="stop.page">
          <div v-if="stop.click">
            Clicou em <strong>{{ stop.click }}</strong>
          </div>
          <div v-else>
            {{
              finished && !ended ? "Ainda na página" : "Sem clique registrado"
            }}
          </div>
          <small
            >{{ stop.duration }} s na página · Rolou até
            {{ stop.depth }}%</small
          >
        </template>
        <strong v-else>{{ stop.outcome.name }}</strong>
        <div v-if="stop.outcome" class="eventName" :class="stop.outcome.type">
          {{
            stop.outcome.type === "Conversão"
              ? "Conversão confirmada"
              : stop.page
                ? stop.outcome.name
                : "Sinal de interesse"
          }}
        </div>
      </div>
    </div>
    <span
      v-if="fallback"
      class="backup"
      :style="{ left: actors[0].x + '%', top: actors[0].y + '%' }"
      >{{ session.letter }}</span
    >
  </div>
</template>
<style scoped>
.walk {
  position: relative;
  z-index: 2;
  scroll-margin-top: 10px;
  font-variant-numeric: tabular-nums;
}
.track {
  position: absolute;
  inset: 0;
  fill: none;
  stroke-linecap: round;
  pointer-events: none;
}
.tools,
.controls {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.tools {
  justify-content: space-between;
  padding: 16px 20px;
}
.tools strong {
  font-size: 16px;
}
.tools small,
.stop small {
  display: block;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.5;
}
.walk .stop,
.walk .stop:hover,
.walk .stop:active {
  position: absolute;
  transform: translate(-50%, -12px);
  text-align: center;
  background: transparent !important;
  border: none;
  padding: 0;
  color: var(--ink);
  line-height: 1.35;
}
.stop b,
.backup {
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: var(--line);
  margin: 0 auto 9px;
  font-size: 12px;
}
.stop.passed b,
.backup {
  background: var(--accent);
  color: var(--ground);
}
.stop[aria-current] strong {
  color: var(--accent);
}
.stop.Conversão strong {
  color: var(--green);
}
.stop.Conversão.passed b {
  background: var(--green);
}
.stop strong {
  font-size: 14px;
}
.stop:hover strong {
  text-decoration: underline;
}
.backup {
  position: absolute;
  transform: translate(-50%, -160%);
}
.compact .tools {
  padding: 10px;
  gap: 10px;
}
.compact .controls {
  gap: 3px;
}
.compact .controls > * {
  padding: 5px;
  font-size: 12px;
}
.compact .stop strong {
  font-size: 12px;
}
.compact .stop small {
  font-size: 11px;
  overflow-wrap: anywhere;
}

.walkerNote {
  position: absolute;
  z-index: 3;
  pointer-events: none;
  width: 0;
  height: 0;
}
.walkerNote .headMark {
  bottom: 50px;
}
.compact .walkerNote .headMark {
  bottom: 42px;
}
.speech {
  position: absolute;
  left: 24px;
  bottom: 14px;
  width: max-content;
  max-width: min(248px, 44vw);
  border-radius: 10px;
  padding: 10px 13px;
  background: white;
  color: var(--ink);
  box-shadow: 0 3px 16px #10274421;
  line-height: 1.45;
  font-size: 13px;
  overflow-wrap: anywhere;
}
:global(.dark .walkerNote .speech) {
  background: #30343a;
}
.speech.reverse {
  right: 24px;
  left: auto;
}
.speech:before {
  content: "";
  position: absolute;
  left: -5px;
  bottom: 15px;
  width: 11px;
  height: 11px;
  background: inherit;
  transform: rotate(45deg);
}
.speech.reverse:before {
  left: auto;
  right: -5px;
}
.speech small {
  font-size: 12px;
  color: var(--muted);
  margin-top: 2px;
  display: block;
}
.eventName {
  color: var(--accent);
  font-size: 12px;
  font-weight: 600;
}
.eventName.Conversão {
  color: var(--green);
}
.compact .speech {
  max-width: min(49vw, 220px);
  padding: 7px 9px;
  font-size: 12px;
}
@media (prefers-reduced-motion: no-preference) {
  .speech {
    animation: appear 0.18s ease-out;
  }
}
@keyframes appear {
  from {
    opacity: 0;
    transform: translateY(4px);
  }
}
</style>
