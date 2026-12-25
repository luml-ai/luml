<template>
  <Tab :value="routeName" class="tab" @click="$router.push({ name: routeName })">
    <component :is="icon" :size="14" />
    <span>{{ label }}</span>
  </Tab>
</template>

<script setup lang="ts">
import type { Component } from 'vue'
import { Tab } from 'primevue'

defineProps<{ label: string; routeName: string; icon: Component }>()
</script>

<style scoped>
.tab {
  border: none;
  display: flex;
  align-items: center;
  gap: 7px;
}
</style>
