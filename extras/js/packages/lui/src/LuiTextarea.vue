<script setup lang="ts">
import type { ControlProps } from './types'
defineProps<ControlProps>()
const model = defineModel<string | null>()
</script>
<template>
  <textarea
    v-model="model"
    class="lui-control"
    :class="[size, { fluid, invalid }]"
    :disabled="disabled"
    :aria-invalid="invalid || undefined"
  />
</template>
