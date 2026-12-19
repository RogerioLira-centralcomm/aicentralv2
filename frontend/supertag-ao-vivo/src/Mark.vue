<script setup>
import {
  Search,
  ExternalLink,
  FileText,
  ShoppingCart,
  CornerDownRight,
  FileCheck2,
  ShoppingBag,
  Phone,
  BadgeCheck,
  Layers,
} from "lucide-vue-next";
import meta from "./brands/meta-icon.svg";
import ads from "./brands/google-ads.svg";
import whatsapp from "./brands/whatsapp-icon.svg";
import instagram from "./brands/instagram-icon.svg";
defineProps({ type: String });
const brands = { M: meta, G: ads, chat: whatsapp, instagram };
const symbols = {
  B: Search,
  D: CornerDownRight,
  registration: ExternalLink,
  form: FileText,
  checkout: ShoppingCart,
  submit: FileCheck2,
  purchase: ShoppingBag,
  contact: Phone,
  conversion: BadgeCheck,
  other: Layers,
};
</script>
<template>
  <img v-if="brands[type]" class="mark" :src="brands[type]" alt="" />
  <component
    v-else-if="symbols[type]"
    class="mark"
    :is="symbols[type]"
    aria-hidden="true"
  />
</template>
