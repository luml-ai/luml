<template>
  <LuiButton variant="outlined">
    {{ props.count }}
    <Pencil :size="14" />
  </LuiButton>
</template>

<script setup lang="ts">
import { LuiButton } from '@luml/lui'
import { Pencil } from '@lucide/vue'

interface Props {
  count: number
}

const props = defineProps<Props>()
</script>

<style scoped></style>
