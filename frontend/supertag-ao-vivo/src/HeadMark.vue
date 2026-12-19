<script setup>
import Mark from "./Mark.vue";
defineProps({ actor: Object });
</script>
<template>
  <b
    v-if="actor.marker"
    class="headMark"
    :class="actor.marker.type"
    :title="actor.marker.type + ' · ' + actor.marker.name"
  >
    <Mark :type="actor.marker.id" />
    <small>{{ actor.marker.name }}</small>
  </b>
</template>
