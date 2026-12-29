<template>
  <LuiCopyableValue :value="id" :variant="variant" :truncate="8" />
</template>

<script setup lang="ts">
import { LuiCopyableValue } from '@luml/lui'

defineProps<{ id: string; variant?: 'text' | 'button' }>()
</script>
