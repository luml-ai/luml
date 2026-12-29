<script setup lang="ts">
import { Toggle } from 'reka-ui'
defineProps<{ size?: 'small'; disabled?: boolean; readonly?: boolean }>()
const model = defineModel<boolean>({ default: false })
</script>
<template>
  <Toggle
    :model-value="model"
    :disabled="disabled"
    class="lui-toggle"
    :class="size"
    @update:model-value="!readonly && (model = $event)"
  >
    <span><slot :pressed="!!model" /></span>
  </Toggle>
</template>
