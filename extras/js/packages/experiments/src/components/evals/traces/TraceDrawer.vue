<template>
  <LuiDrawer
    v-model:visible="open"
    @after-hide="visible = false"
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
import { ref, watch } from 'vue'

defineProps<{ title: string; maxWidth: string; modal?: boolean }>()
const visible = defineModel<boolean>('visible', { default: false })
const open = ref(visible.value)
watch(visible, (value) => {
  open.value = value
})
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
