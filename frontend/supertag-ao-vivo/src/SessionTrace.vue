<script setup>
import { ref, computed, onUnmounted, nextTick } from "vue";
import { clock } from "./sites";
import Mark from "./Mark.vue";
const modal = ref(),
  list = ref(),
  session = ref(),
  position = ref(0),
  end = ref(0),
  playing = ref(false),
  closed = ref(false);
let timer;
function stop() {
  clearInterval(timer);
  playing.value = false;
}
function open(s, to, ended) {
  stop();
  session.value = s;
  closed.value = ended;
  position.value = end.value = to;
  modal.value.showModal();
  nextTick(() => (list.value.scrollTop = 0));
}
defineExpose({ open });
onUnmounted(stop);
function play() {
  stop();
  if (position.value >= end.value) position.value = session.value.start;
  playing.value = true;
  timer = setInterval(() => {
    position.value = Math.min(end.value, position.value + 1);
    nextTick(() => (list.value.scrollTop = list.value.scrollHeight));
    if (position.value >= end.value) stop();
  }, 500);
}
import { sessionSteps } from "./sessionSteps";
const steps = computed(() => sessionSteps(session.value, position.value));
</script>
<template>
  <dialog ref="modal" @close="stop" aria-labelledby="traceTitle">
    <template v-if="session">
      <div class="line">
        <h2 id="traceTitle">Navegação da sessão</h2>
        <button @click="modal.close()">Fechar</button>
      </div>
      <div class="identity">
        <Mark :type="session.badge" /><b>{{ session.name }}</b> ·
        {{ session.campaign }}
        <span v-if="session.remarketing" class="remarketing">Remarketing</span>
      </div>
      <small
        >{{ session.device }} · {{ session.width }} px ·
        {{ session.width < 800 ? "Celular" : "Computador" }} ·
        {{ session.returning ? "Visita recorrente" : "Primeira visita" }} ·
        Chegou às {{ clock(session.start) }}</small
      >
      <div class="controls">
        <button
          :disabled="end === session.start"
          @click="playing ? stop() : play()"
        >
          {{
            playing
              ? "Pausar"
              : position === end
                ? "Rever caminho"
                : "Continuar"
          }}
        </button>
        <input
          type="range"
          aria-label="Tempo da sessão"
          :min="session.start"
          :max="end"
          v-model.number="position"
          @input="stop"
        />
        <span
          >{{ position - session.start }} / {{ end - session.start }} s</span
        >
      </div>
      <div class="log" ref="list">
        <div class="step" v-for="(e, i) in steps" :key="i">
          <time>{{ clock(e.at) }}</time><b class="num">{{ i + 1 }}</b>
          <div>
            <strong>{{ e.node.name }}</strong>
            <small v-if="e.page"
              >{{ e.node.path }} · {{ e.duration }} s · Rolou até
              {{ e.depth }}%</small
            >
            <div v-if="e.click" class="click">
              Clicou em <b>{{ e.click }}</b>
            </div>
            <div v-if="e.outcome" :class="e.outcome.type">
              <Mark :type="e.outcome.id" />{{ e.outcome.type
              }}<template v-if="e.outcome.name !== e.node.name">
                · {{ e.outcome.name }}</template
              >
            </div>
          </div>
        </div>
        <small v-if="closed && position === end"
          >Sessão encerrada às {{ clock(end) }}</small
        >
      </div>
      <small
        >Sessão {{ session.id }} · {{ steps.filter((e) => e.page).length }} pág.
        · Histórico até {{ clock(end) }} · Dados simulados</small
      >
    </template>
  </dialog>
</template>
<style scoped>
dialog {
  width: min(780px, 94vw);
  border: 0;
  font-size: 14px;
}
.line,
.controls,
.identity {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.line {
  justify-content: space-between;
}
.identity {
  margin: 18px 0 5px;
}
.controls {
  margin: 14px 0;
  background: var(--ground);
  padding: 10px;
  border-radius: 6px;
  font-variant-numeric: tabular-nums;
}
.controls input {
  flex: 1;
  min-width: 75px;
  width: 100px;
  accent-color: var(--accent);
}
.log {
  max-height: 43dvh;
  overflow: auto;
  scrollbar-width: thin;
  margin-bottom: 15px;
}
.step {
  display: grid;
  grid-template-columns: 65px 22px 1fr;
  gap: 9px;
  padding: 10px 0;
  line-height: 1.6;
  overflow-wrap: anywhere;
}
time,
.click {
  font-size: 13px;
  color: var(--muted);
}
.num {
  background: var(--ground);
  border-radius: 50%;
  text-align: center;
  height: 22px;
  font-size: 13px;
}
.click b,
.Sinal {
  color: var(--accent);
}
.Conversão {
  color: var(--green);
  font-weight: 600;
}
small {
  display: block;
  line-height: 1.6;
}
</style>
