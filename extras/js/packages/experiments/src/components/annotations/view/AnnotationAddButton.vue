<template>
  <LuiButton severity="secondary" variant="outlined" @click="$emit('add')">
    <Plus :size="14" />
    <span>Add annotation</span>
  </LuiButton>
</template>

<script setup lang="ts">
import { LuiButton } from '@luml/lui'
import { Plus } from '@lucide/vue'

interface Emits {
  (event: 'add'): void
}

defineEmits<Emits>()
</script>

<style scoped></style>
