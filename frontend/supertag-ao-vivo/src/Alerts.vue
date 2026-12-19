<script setup>
import { ref, watch, onUnmounted } from "vue";
import { clock } from "./sites";
import Mark from "./Mark.vue";
const props = defineProps(["sessions", "second", "enabled", "domain"]);
defineEmits(["follow"]);
const pending = new Map();
const notices = ref([]);
let batchTimer, hideTimer;
function reset() {
  clearTimeout(batchTimer);
  clearTimeout(hideTimer);
  pending.clear();
  notices.value = [];
}
watch([() => props.enabled, () => props.domain], reset, { flush: "sync" });
onUnmounted(reset);
function flush() {
  batchTimer = null;
  notices.value = Array.from(pending.values());
  pending.clear();
  clearTimeout(hideTimer);
  hideTimer = setTimeout(() => (notices.value = []), 3600);
}
watch(
  () => props.second,
  (now, previous) => {
    if (!props.enabled || now <= previous || now - previous > 5) return;
    for (const s of props.sessions) {
      for (const { node, at } of s.outcomes) {
        if (at <= previous || !["Conversão", "Sinal"].includes(node.type))
          continue;
        if (!pending.has(node.id))
          pending.set(node.id, {
            node,
            at,
            session: s,
            sources: new Map(),
            count: 0,
          });
        const item = pending.get(node.id);
        item.count++;
        item.at = at;
        item.session = s;
        item.sources.set(s.badge, {
          name: s.name,
          count: (item.sources.get(s.badge)?.count || 0) + 1,
        });
      }
    }
    if (pending.size && !batchTimer)
      batchTimer = setTimeout(flush, notices.value.length ? 4900 : 800);
  },
);
</script>
<template>
  <aside class="alerts" role="status" aria-live="polite">
    <TransitionGroup name="rise">
      <div
        class="notice"
        v-for="item in notices"
        :key="item.node.id + item.at"
        :class="item.node.type"
      >
        <button
          class="inspectEvent"
          @click="
            $emit('follow', item.session.id);
            reset();
          "
        >
          <Mark :type="item.node.id" />
          <div>
            <small
              >{{
                item.node.type === "Conversão"
                  ? "Conversão confirmada"
                  : "Sinal de interesse"
              }}
              · {{ clock(item.at) }}</small
            >
            <b>{{ item.node.name }} × {{ item.count }}</b>
            <div class="attribution">
              <span v-for="[badge, src] in item.sources"
                ><Mark :type="badge" />{{ src.name }} · {{ src.count }}</span
              >
            </div>
            <small>Ver sessão {{ item.session.id }}</small>
          </div>
        </button>
        <button
          class="dismiss"
          aria-label="Dispensar aviso"
          @click="notices = notices.filter((n) => n !== item)"
        >
          ×
        </button>
      </div>
    </TransitionGroup>
  </aside>
</template>
