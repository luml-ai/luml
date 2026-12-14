<template>
  <header class="header">
    <div class="label">
      Trace <span style="color: var(--p-text-muted-color)">({{ itemsCount }} items)</span>
    </div>
    <LuiButton
      severity="secondary"
      variant="outlined"
      :aria-label="open ? 'Collapse all spans' : 'Expand all spans'"
      @click="open = !open"
    >
      <template #icon>
        <component :is="open ? FoldVertical : UnfoldVertical" :size="14"></component>
      </template>
    </LuiButton>
  </header>
</template>

<script setup lang="ts">
import { LuiButton } from '@luml/lui'
import { FoldVertical, UnfoldVertical } from '@lucide/vue'

type Props = {
  itemsCount: number
}

defineProps<Props>()

const open = defineModel<boolean>('open')
</script>

<style scoped>
.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px;
  margin-bottom: 20px;
}
.label {
  font-size: 14px;
  font-weight: 500;
}
</style>
