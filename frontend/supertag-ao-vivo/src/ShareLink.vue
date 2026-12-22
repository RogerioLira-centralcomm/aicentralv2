<script setup>
// The site's public link of Ao vivo: one at a time, valid for 7, 30 or 90 days, replaced or turned off here.
import { ref, watch, onMounted } from "vue";
import { get, send, page } from "./sites";

const props = defineProps({ open: Boolean });
const state = ref({ loading: true, ready: true, share: null });
const days = ref(30);
const error = ref("");
const copied = ref(false);

async function run(call) {
  state.value = { ...state.value, loading: true };
  error.value = "";
  copied.value = false;
  try {
    const body = await call();
    state.value = { loading: false, ready: body.ready, share: body.share };
  } catch (failure) {
    error.value = failure.message;
    state.value = { ...state.value, loading: false };
  }
}
const load = () => run(() => get("live/share"));
const create = () => run(() => send("POST", "live/share", { days: days.value }));
const revoke = () => run(() => send("DELETE", "live/share"));
async function copy() {
  await navigator.clipboard?.writeText(state.value.share.url);
  copied.value = true;
}
watch(() => props.open, (open) => open && load());
onMounted(() => props.open && load());
</script>

<template>
  <div class="panelBody">
    <p class="muted">
      Quem tiver o link vê esta mesma tela, só deste site e sem poder mudar
      nada: visitas, caminhos, replay e robôs. Não precisa de login. Só existe
      um por vez: gerar outro desativa o anterior.
    </p>
    <p v-if="state.loading" class="muted loading">Carregando…</p>
    <p v-else-if="!state.ready" class="muted">
      O link público fica disponível depois da próxima atualização do servidor.
    </p>
    <template v-else-if="state.share">
      <div class="shareUrl">
        <input
          readonly
          :value="state.share.url"
          aria-label="Endereço do link"
          @focus="$event.target.select()"
        /><button @click="copy">{{ copied ? "Copiado" : "Copiar" }}</button>
      </div>
      <small
        >Válido até
        {{ new Date(state.share.expires_at).toLocaleDateString("pt-BR") }}</small
      >
      <div v-if="page.canEdit" class="panelRow">
        <button @click="create">Gerar outro (desativa este)</button>
        <button class="danger" @click="revoke">Desativar link</button>
      </div>
    </template>
    <div v-else-if="page.canEdit" class="panelRow">
      <label
        >Válido por
        <select v-model.number="days" aria-label="Validade do link">
          <option v-for="n in [7, 30, 90]" :key="n" :value="n">{{ n }} dias</option>
        </select></label
      ><button @click="create">Criar link</button>
    </div>
    <p v-else class="muted">
      Ainda não há link público. Peça a quem administra o site.
    </p>
    <p v-if="error" class="bad" role="alert">{{ error }}</p>
  </div>
</template>
