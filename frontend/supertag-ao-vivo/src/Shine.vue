<script setup>
// The glow of a card, a funnel step or a person when a result arrives. It plays once per mount: give it a new `key` for
// each result. With reduced motion only the still highlight of the card stays.
defineProps({ type: String });
const SPARKS = [
  [6, 18, 0],
  [22, 82, 0.35],
  [41, 8, 0.15],
  [58, 90, 0.5],
  [74, 14, 0.25],
  [90, 70, 0.05],
  [97, 26, 0.6],
];
</script>
<template>
  <em class="shine" :class="type" aria-hidden="true">
    <em class="sweep"></em>
    <i
      v-for="([x, y, delay], n) in SPARKS"
      :key="n"
      :style="{ left: x + '%', top: y + '%', animationDelay: delay + 's' }"
    ></i>
  </em>
</template>
