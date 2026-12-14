<template>
  <LuiCopyableValue :value="text" variant="icon" :icon-size="iconSize" />
</template>

<script setup lang="ts">
import { LuiCopyableValue } from '@luml/lui'

defineProps<{ text: string; iconSize?: number }>()
</script>
