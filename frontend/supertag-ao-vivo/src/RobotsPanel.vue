<script setup>
// Robots and AI on the site, from /robots: people who arrived through an AI answer, robots that ran the page, and
// robots seen only by the server. Same data as the classic screen.
import { ref, watch, onMounted } from "vue";
import { get, page } from "./sites";

const props = defineProps({ open: Boolean });
const days = ref(7);
const body = ref(null);
const error = ref("");
const loading = ref(false);
const number = (n) => Number(n || 0).toLocaleString("pt-BR");
const percent = (n) =>
  `${Number(n || 0).toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%`;
const when = (iso) =>
  iso
    ? new Date(iso).toLocaleString("pt-BR", {
        day: "2-digit",
        month: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "—";

async function load() {
  loading.value = true;
  error.value = "";
  try {
    body.value = await get(`robots?days=${days.value}`);
  } catch (failure) {
    error.value = failure.message;
  } finally {
    loading.value = false;
  }
}
watch(() => props.open, (open) => open && load());
watch(days, load);
onMounted(() => props.open && load());
</script>

<template>
  <div class="panelBody">
    <label class="panelRow"
      >Período
      <select v-model.number="days" aria-label="Período dos robôs">
        <option :value="1">24 horas</option>
        <option :value="7">7 dias</option>
        <option :value="30">30 dias</option>
      </select></label
    >
    <p v-if="loading && !body" class="muted loading">Juntando robôs e visitas de IA…</p>
    <p v-if="error" class="bad" role="alert">{{ error }}</p>
    <template v-if="body">
      <h3>Vindos de IA</h3>
      <p v-if="!body.ai.totals.sessions" class="muted">
        Nenhuma visita vinda de ChatGPT, Gemini, Claude, Perplexity, Copilot,
        DeepSeek, Grok ou Meta AI no período.
      </p>
      <template v-else>
        <div class="figures">
          <div>
            <small>Visitas</small><b>{{ number(body.ai.totals.sessions) }}</b>
          </div>
          <div>
            <small>Converteram</small><b>{{ number(body.ai.totals.converted) }}</b>
          </div>
          <div>
            <small>Taxa</small><b>{{ percent(body.ai.totals.rate) }}</b>
          </div>
        </div>
        <ul class="rows">
          <li v-for="agent in body.ai.agents" :key="agent.agent">
            <span
              ><i class="dot" :style="{ background: agent.color }"></i
              ><b>{{ agent.name }}</b
              ><small
                >{{ number(agent.sessions) }} visitas ·
                {{ number(agent.converted) }} converteram ·
                {{ percent(agent.rate) }}</small
              ></span
            >
            <small v-if="agent.landings?.length"
              >Páginas citadas:
              {{
                agent.landings
                  .slice(0, 3)
                  .map((l) => `${l.value} (${l.count})`)
                  .join(", ")
              }}</small
            >
          </li>
        </ul>
      </template>

      <h3>Robôs que abriram a página</h3>
      <div class="figures">
        <div>
          <small>Sessões de robôs</small
          ><b>{{ number(body.totals.robot_sessions) }}</b>
        </div>
        <div>
          <small>Do total</small><b>{{ percent(body.totals.share) }}</b>
        </div>
        <div>
          <small>Robôs diferentes</small><b>{{ number(body.totals.robots) }}</b>
        </div>
      </div>
      <p v-if="!body.robots.length" class="muted">Nenhum robô no período.</p>
      <ul v-else class="rows">
        <li v-for="robot in body.robots" :key="robot.name">
          <span
            ><b>{{ robot.name }}</b
            ><small
              >{{ robot.group_label }} · {{ number(robot.sessions) }} sessões ·
              última {{ when(robot.last_seen) }}</small
            ></span
          >
          <small v-if="robot.landings?.length"
            >Entrou por:
            {{
              robot.landings
                .slice(0, 3)
                .map((l) => `${l.value} (${l.count})`)
                .join(", ")
            }}</small
          >
        </li>
      </ul>

      <h3>Robôs vistos pelo servidor</h3>
      <p v-if="!body.server?.installed" class="muted">
        A maioria dos robôs de IA não executa a página e só aparece nos
        registros do servidor.
        <template v-if="!page.publicBase"
          >Para vê-los, instale o Worker do Cloudflare (o passo a passo está no
          Ao vivo clássico, aba Robôs).</template
        >
      </p>
      <template v-else>
        <div class="figures">
          <div>
            <small>Acessos</small><b>{{ number(body.server.totals.hits) }}</b>
          </div>
          <div>
            <small>De IA</small><b>{{ number(body.server.totals.ai_hits) }}</b>
          </div>
          <div>
            <small>Com erro</small><b>{{ number(body.server.totals.errors) }}</b>
          </div>
        </div>
        <p v-if="!body.server.robots.length" class="muted">
          Nenhum robô no período. Último acesso {{ when(body.server.last_hit_at) }}.
        </p>
        <ul v-else class="rows">
          <li v-for="robot in body.server.robots" :key="robot.name">
            <span
              ><b>{{ robot.name }}</b
              ><small
                >{{ robot.group_label }} · {{ number(robot.hits) }} acessos ·
                {{ number(robot.page_count) }} páginas ·
                {{ number(robot.errors) }} erros</small
              ></span
            >
            <small v-if="robot.pages?.length"
              >Mais lidas:
              {{
                robot.pages
                  .slice(0, 3)
                  .map((p) => `${p.value} (${p.count})`)
                  .join(", ")
              }}</small
            >
          </li>
        </ul>
      </template>
      <p class="muted">{{ body.note }}</p>
    </template>
  </div>
</template>
