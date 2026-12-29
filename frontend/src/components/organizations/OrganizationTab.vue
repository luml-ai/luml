<template>
  <LuiTab :value="routeName">
    <component :is="icon" :size="14" />
    <span>{{ label }}</span>
  </LuiTab>
</template>

<script setup lang="ts">
import type { Component } from 'vue'
import { LuiTab } from '@luml/lui'

defineProps<{ label: string; routeName: string; icon: Component }>()
</script>
