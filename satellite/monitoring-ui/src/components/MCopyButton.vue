<template>
  <LuiCopyableValue
    variant="icon"
    :value="text"
    :label="`Copy ${label}`"
    :copied-label="`${label} copied`"
    :icon-size="iconSize"
    :write-text="copyToClipboard"
  />
</template>

<script setup lang="ts">
import { LuiCopyableValue } from '@luml/lui'
import { copyToClipboard } from '@/utils/clipboard'

withDefaults(defineProps<{ text: string; label?: string; iconSize?: number }>(), {
  label: 'value',
})
</script>
