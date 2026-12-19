<template>
  <ValuesCard label="Metric" :rows="metrics" />
</template>

<script setup lang="ts">
import ValuesCard from './ValuesCard.vue'

defineProps<{ metrics: { name: string; value: string | number }[] }>()
</script>
