<template>
  <LuiDrawer
    v-model:visible="visible"
    :title="title"
    :modal="modal"
    :max-width="maxWidth"
    flush
    style="
      top: 64px;
      right: 16px;
      width: 100vw;
      height: calc(100dvh - 120px);
      max-height: none;
      --p-dialog-header-padding: 16px 20px;
    "
  >
    <template #header>
      <span class="title">{{ title }}</span>
    </template>
    <div class="panes"><slot /></div>
  </LuiDrawer>
</template>

<script setup lang="ts">
import { LuiDrawer } from '@luml/lui'

defineProps<{ title: string; maxWidth: string; modal?: boolean }>()
const visible = defineModel<boolean>('visible', { default: false })
</script>

<style scoped>
.title {
  position: absolute;
  clip-path: inset(50%);
}

.panes {
  display: flex;
  height: 100%;
  overflow: hidden;
}
</style>
