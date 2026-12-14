<template>
  <ValuesCard label="Parameter" :rows="parameters" />
</template>

<script setup lang="ts">
import ValuesCard from './ValuesCard.vue'

defineProps<{ parameters: { name: string; value: string | number }[] }>()
</script>
