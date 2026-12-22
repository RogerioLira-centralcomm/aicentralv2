<script setup>
import HeadMark from "./HeadMark.vue";
import Shine from "./Shine.vue";
import { computed, ref, onMounted, onUnmounted } from "vue";
import { startWorld, departingActors } from "./world";
const props = defineProps([
  "steps",
  "time",
  "focus",
  "departed",
  "horizontal",
  "exits",
  "glowing",
  "compact",
]);
const glowOf = (id) => props.glowing?.find((mark) => mark.id === id)?.type;
defineEmits(["select", "inspect-exit"]);
const host = ref(),
  fallback = ref(false);
const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
const actors = computed(() => {
  const result = [];
  const levels = props.steps.length;
  props.steps.forEach((step, i) => {
    if (!props.departed) {
      for (const s of departingActors(props.exits[i].exited, props.time)) {
        const along =
          (100 * (i + 0.52 + 0.07 * Math.sin(Math.PI * s.progress))) / levels;
        const outward = 50 + 48 * s.progress;
        result.push({
          ...s,
          x: props.horizontal ? along : outward,
          y: props.horizontal ? outward : along,
          direction: props.horizontal ? 0.15 : 1.5,
        });
      }
    }
    const ratio = step.count / Math.max(1, props.steps[0].count);
    for (const kind of ["waiting", "away", "finished", "exited"]) {
      const group = step[kind];
      const movingOut = kind === "away" || kind === "exited";
      // Keep each lane occupied until the next event assigned to it.
      const limit = movingOut
        ? props.horizontal
          ? 1
          : 2
        : Math.max(2, Math.ceil(ratio * (props.horizontal ? 3 : 5)));
      const lanes = new Map();
      for (const session of group) {
        const lane = ((session.last.at % limit) + limit) % limit;
        const current = lanes.get(lane);
        if (!current || session.last.at > current.last.at)
          lanes.set(lane, session);
      }
      if (
        group.includes(props.focus) &&
        ![...lanes.values()].includes(props.focus)
      ) {
        lanes.set(limit, props.focus);
      }
      // Whoever just converted is always drawn, even when the sample of the step would leave them out.
      const winner = props.glowing?.map((mark) => group.find((s) => s.id === mark.id)).find(Boolean);
      if (winner && ![...lanes.values()].includes(winner)) lanes.set(lanes.has(limit) ? 0 : limit, winner);
      lanes.forEach((s, j) => {
        const elapsed = props.time - s.last.at;
        const staticView = reduce || props.departed;
        const duration = movingOut ? 1.85 : Math.min(4.5, limit - 0.12);
        const p = staticView ? 1 : Math.min(1, elapsed / duration);
        const lane = j === limit ? 0 : j - (limit - 1) / 2;
        const startWidth = i
          ? Math.min(15, (60 * props.steps[i - 1].count) / props.steps[0].count)
          : 14;
        const endWidth = Math.min(13, Math.max(6, 48 * ratio));
        const x = movingOut
          ? 50 + lane * 10 + 40 * p
          : 50 + lane * (startWidth + (endWidth - startWidth) * p);
        const y =
          (100 *
            (i +
              0.66 -
              (movingOut ? lane * 0.22 : (i === 0 ? 0.36 : 1) * (1 - p)))) /
          levels;
        result.push({
          ...s,
          x: props.horizontal ? y : x,
          y: props.horizontal ? x : y,
          selected: s === props.focus,
          progress: p,
          phase: elapsed * 9 + s.i,
          walking: p < 1,
          direction: props.horizontal
            ? movingOut
              ? 0
              : 1.4
            : movingOut
              ? 1.45
              : -lane * 0.18,
          glow: glowOf(s.id),
          scale: props.compact ? 0.6 : props.horizontal ? 0.72 : 0.82,
        });
      });
    }
  });
  return result;
});
let dispose;
onMounted(() => {
  dispose = startWorld(host.value, () => actors.value);
  fallback.value = !dispose;
});
onUnmounted(() => dispose?.());
</script>
<template>
  <div class="peopleLayer">
    <div class="world" ref="host"></div>
    <button
      v-for="s in actors"
      :key="s.id"
      class="person"
      :class="[{ leaving: s.leaving, glowing: s.glow }, s.glow]"
      :style="{ left: s.x + '%', top: s.y + '%' }"
      :aria-label="'Seguir ' + s.id"
      :title="s.name + ' · ' + s.id"
      @click="$emit(s.leaving ? 'inspect-exit' : 'select', s.id)"
    >
      <Shine v-if="s.glow" :type="s.glow" /><HeadMark :actor="s" /><b v-if="fallback">{{ s.letter }}</b
      ><span v-if="s.selected && !s.leaving">{{ s.id }}</span>
    </button>
  </div>
</template>
