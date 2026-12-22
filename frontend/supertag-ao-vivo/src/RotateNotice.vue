<script setup>
// On a phone held upright: the flow is wider than tall, so it asks to turn the phone. Where the browser allows it
// (Android), one tap opens it full screen and already turned.
import { ref } from "vue";
const KEY = "superTagUpright";
const closed = ref(sessionStorage.getItem(KEY) === "1");
const root = document.documentElement;
const canTurn = !!(root.requestFullscreen && screen.orientation?.lock);
async function turn() {
  try {
    await root.requestFullscreen();
    await screen.orientation.lock("landscape");
  } catch {
    // The browser refused: the text already says what to do by hand.
  }
}
function close() {
  sessionStorage.setItem(KEY, "1");
  closed.value = true;
}
</script>
<template>
  <aside v-if="!closed" class="rotateNotice" role="status">
    <svg viewBox="0 0 64 64" width="56" height="56" fill="none" stroke="currentColor" stroke-width="3" aria-hidden="true">
      <path d="M12 26a22 22 0 0 1 34-12M46 6v9h-9" stroke-linecap="round" stroke-linejoin="round" />
      <g class="turning"><rect x="22" y="18" width="20" height="36" rx="4" /><path d="M29 49h6" stroke-linecap="round" /></g>
    </svg>
    <div>
      <b>Vire o celular para ver o fluxo animado</b>
      <small>Deitado, ele ocupa a tela toda. Se não girar, desligue o bloqueio de rotação do aparelho.</small>
      <div class="rotateActions">
        <button v-if="canTurn" class="primary" @click="turn">Abrir deitado</button>
        <button @click="close">Ver em pé mesmo</button>
      </div>
    </div>
  </aside>
</template>
