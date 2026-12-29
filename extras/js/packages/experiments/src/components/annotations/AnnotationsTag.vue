<template>
  <LuiTag class="tag">
    {{ props.count }}
    <Pencil :size="12" />
  </LuiTag>
</template>

<script setup lang="ts">
import { LuiTag } from '@luml/lui'
import { Pencil } from '@lucide/vue'

interface Props {
  count: number
}

const props = defineProps<Props>()
</script>

<style scoped>
.tag {
  flex: 0 0 auto;
}
</style>
